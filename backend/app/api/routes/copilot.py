"""The browser copilot (spec 042, ADR-0027).

From Forge, with a session (FR-16, FR-18):
POST   /copilot/links          -> a code for the extension of this browser (`copilot:use` somewhere)
GET    /copilot/links          -> the browsers linked to the person (`copilot:manage_own`)
DELETE /copilot/links/{id}     -> cut one

From the extension:
POST   /copilot/claim          -> its token, for the code and its secret (public, once)
and, with its link only (`Authorization: Bearer`; the cookie is ignored):
DELETE /copilot/link           -> cut itself
GET    /copilot/organizations  -> where the person may use it
GET    /copilot/setup          -> the setting, the forbidden sites, the bases they can read
POST   /copilot/models         -> the models usable for a page and bases (the strictest level)
POST   /copilot/choice         -> whether what is asked is done in Forge rather than here
POST   /copilot/ask            -> an answer, as Server-Sent Events (those of the RAG agent; `final`
                                  has the extracts of the page it cites)
POST   /copilot/citation       -> a passage of a base cited by an answer of the copilot

A page comes in the body of a question and is never kept (FR-23).
"""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request, Response
from sse_starlette.sse import EventSourceResponse

from app.agents.choice.rules import RULES_VERSION, action_of, choose
from app.api.dependencies import ClockDep, FileAccessDep, SettingsDep
from app.api.routes import agents
from app.api.routes.choices import read_facts
from app.auth import copilot_links
from app.auth.dependencies import CurrentLinkDep, LinkedBrowser, SessionPrincipal
from app.core.authz import (
    OrgContext,
    permissions_for,
    require_authenticated,
    require_copilot,
    require_linked,
    require_somewhere,
)
from app.core.clock import Clock
from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db.context import RequestDbDep, organization_transaction
from app.schemas.audit import AuditDetailValue
from app.schemas.choices import Mode
from app.schemas.copilot import (
    CopilotAsk,
    CopilotBase,
    CopilotChoice,
    CopilotCitation,
    CopilotClaim,
    CopilotDirection,
    CopilotLink,
    CopilotLinkCode,
    CopilotLinkCreate,
    CopilotOrganization,
    CopilotScope,
    CopilotSetup,
    CopilotToken,
)
from app.schemas.models import UsableModels
from app.schemas.search import CitationView
from app.services import (
    audit,
    conversations,
    copilot_sites,
    knowledge_bases,
    organizations,
)

router = APIRouter(prefix="/copilot", tags=["copilot"])

CopilotUse = Annotated[OrgContext, require_copilot("copilot:use")]
Linked = Annotated[LinkedBrowser, require_linked()]
OwnLinks = Annotated[SessionPrincipal, require_authenticated("copilot:manage_own")]


def _require_open(ctx: OrgContext) -> None:
    refusal = agents.copilot_refusal(ctx.copilot_access, confidential_page=False)
    if refusal is not None:
        raise refusal


def copilot_link_not_found() -> ApiError:
    return ApiError(404, "copilot_link_not_found", "Linked browser not found.")


@router.post("/links", name="create_copilot_link", response_model=CopilotLinkCode, status_code=201)
async def create_copilot_link(
    body: CopilotLinkCreate,
    principal: Annotated[SessionPrincipal, require_somewhere("copilot:use")],
    db: RequestDbDep,
    clock: ClockDep,
) -> CopilotLinkCode:
    try:
        link = await copilot_links.create(
            db,
            principal.user_id,
            name=body.name,
            challenge=copilot_links.challenge_bytes(body.challenge),
            now=clock.now(),
            may_act=body.may_act,
        )
    except copilot_links.TooManyLinks:
        raise ApiError(
            409, "copilot_links_limit", "You already have the most linked browsers allowed."
        ) from None
    security_event("copilot_link_created", user_id=principal.user_id)
    return CopilotLinkCode(id=link.id, code=link.code, expires_at=link.expires_at)


@router.get("/links", name="list_copilot_links", response_model=list[CopilotLink])
async def list_copilot_links(
    principal: OwnLinks, db: RequestDbDep, clock: ClockDep
) -> list[CopilotLink]:
    links = await copilot_links.list_mine(db, principal.user_id, now=clock.now())
    return [
        CopilotLink(
            id=link.id,
            name=link.name,
            created_at=link.created_at,
            last_used_at=link.last_used_at,
            may_act=link.may_act,
        )
        for link in links
    ]


@router.delete(
    "/links/{link_id}", name="revoke_copilot_link", status_code=204, response_class=Response
)
async def revoke_copilot_link(
    link_id: UUID, principal: OwnLinks, db: RequestDbDep, clock: ClockDep
) -> Response:
    if not await copilot_links.revoke(db, principal.user_id, link_id, now=clock.now()):
        raise copilot_link_not_found()
    security_event("copilot_link_revoked", user_id=principal.user_id)
    return Response(status_code=204)


@router.post("/claim", name="copilot_claim", response_model=CopilotToken)
async def copilot_claim(body: CopilotClaim, db: RequestDbDep, clock: ClockDep) -> CopilotToken:
    """Public (`authz.PUBLIC_ROUTES`): the code and the secret are the proof. The same answer
    whatever is wrong."""
    claimed = await copilot_links.claim(db, code=body.code, verifier=body.verifier, now=clock.now())
    if claimed is None:
        security_event("copilot_claim_rejected")
        raise ApiError(404, "copilot_link_invalid", "This link is no longer valid.")
    user_id, token = claimed
    security_event("copilot_link_claimed", user_id=user_id)
    return CopilotToken(token=token)


@router.delete("/link", name="cut_copilot_link", status_code=204, response_class=Response)
async def cut_copilot_link(link: Linked, db: RequestDbDep, clock: ClockDep) -> Response:
    await copilot_links.revoke(db, link.principal.user_id, link.link_id, now=clock.now())
    security_event("copilot_link_revoked", user_id=link.principal.user_id)
    return Response(status_code=204)


@router.get(
    "/organizations", name="list_copilot_organizations", response_model=list[CopilotOrganization]
)
async def list_copilot_organizations(_: Linked, db: RequestDbDep) -> list[CopilotOrganization]:
    return [
        CopilotOrganization(id=organization.id, name=organization.name)
        for organization in await organizations.list_mine(db)
        if organization.deletion_due_at is None  # spec 030
        and "copilot:use" in permissions_for(organization.role)
    ]


@router.get("/setup", name="get_copilot_setup", response_model=CopilotSetup)
async def get_copilot_setup(
    ctx: CopilotUse, link: CurrentLinkDep, db: RequestDbDep
) -> CopilotSetup:
    actions = await copilot_sites.actions_setting(db)
    allowed = actions.enabled and ctx.copilot_access != "off" and "copilot:act" in ctx.permissions
    return CopilotSetup(
        may_act=allowed and link.may_act,
        needs_new_link=allowed and not link.may_act,
        action_sites=actions.sites if allowed else [],
        access=ctx.copilot_access,
        forbidden_sites=await copilot_sites.all_forbidden(db),
        knowledge_bases=[
            CopilotBase(id=base.id, name=base.name, confidential=base.level == "confidential")
            for base in await knowledge_bases.list_mine(db, ctx)
        ],
    )


@router.post("/models", name="list_copilot_models", response_model=UsableModels)
async def list_copilot_models(
    body: CopilotScope, ctx: CopilotUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> UsableModels:
    _require_open(ctx)
    return await agents.copilot_models(db, ctx, clock, request, body)


@router.post("/choice", name="choose_copilot", response_model=CopilotDirection)
async def choose_copilot(
    body: CopilotChoice, ctx: CopilotUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> CopilotDirection:
    """By the rule of « Forge » (spec 040, FR-20), before anything of the page leaves the browser.
    An action or a Mission is not done from a page, and is neither looked for nor prepared; with a
    page, a question of several steps is still answered here. Without facts, it is answered."""
    _require_open(ctx)
    now = clock.now()
    ids = body.knowledge_base_ids
    if body.thread_id is not None:
        await conversations.find(
            db,
            body.thread_id,
            agents.RAG_NAME,
            from_copilot=True,
            ctx=ctx,
            now=now,
            retention_days=request.app.state.settings.conversation_retention_days,
        )
        kept = await conversations.knowledge_bases_of(db, body.thread_id)
        bases = await knowledge_bases.readable_now(db, ctx, kept)
    else:
        bases = await knowledge_bases.require_readable(db, ctx, ids, now=now)
    confidential = body.confidential_page or knowledge_bases.confidential_scope(bases)
    facts, details = await read_facts(db, ctx, request, body.question, confidential=confidential)
    offered: set[Mode] = {"direct", "question", "analysis"}
    if request.app.state.registry.spec("mission") is not None and not body.with_page:
        offered.add("mission")
    chosen, action = choose(facts, offered), action_of(facts)
    forge = "mission" if chosen.mode == "mission" else None if action is None else action.kind
    if facts is not None:
        details |= {
            "mode": chosen.mode if forge == "mission" else "question",
            "rule": chosen.rule,
            "rules_version": RULES_VERSION,
            "mode_by": "automatic",
            "copilot": True,
        }
        if action is not None and forge != "mission":
            details["asked_action"] = action.kind
        await _record_choice(ctx, clock, request, details)
    return CopilotDirection(forge=forge)


async def _record_choice(
    ctx: OrgContext, clock: Clock, request: Request, details: dict[str, AuditDetailValue]
) -> None:
    async with organization_transaction(
        request.app.state.engine, ctx.principal, ctx.organization_id
    ) as tx:
        await audit.record(
            tx,
            action="agent.mode_chosen",
            outcome="success",
            now=clock.now(),
            target_type="agent",
            target_id=agents.RAG_NAME,
            details=details,
        )


@router.post("/ask", name="ask_copilot")
async def ask_copilot(
    body: CopilotAsk, ctx: CopilotUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> EventSourceResponse:
    """Every refusal is a JSON error before any event, with nothing created and no model called."""
    run = await agents.prepare_copilot(db, ctx, clock, request, body)
    return agents.stream_copilot(ctx, clock, request, run)


@router.post("/citation", name="open_copilot_citation", response_model=CitationView)
async def open_copilot_citation(
    body: CopilotCitation,
    ctx: CopilotUse,
    db: RequestDbDep,
    clock: ClockDep,
    files: FileAccessDep,
    settings: SettingsDep,
) -> CitationView:
    """A passage of a base, its rights checked now, as in Forge; without the image of its page. A
    source of a page came with the answer and is not kept: `citation_not_found`."""
    _require_open(ctx)
    now, retention_days = clock.now(), settings.conversation_retention_days
    await conversations.find(
        db,
        body.thread_id,
        agents.RAG_NAME,
        from_copilot=True,
        ctx=ctx,
        now=now,
        retention_days=retention_days,
    )

    async def drive_check(file_id: str, acl_emails: Sequence[str], acl_uncertain: bool) -> bool:
        return await files.may_read(
            ctx.principal,
            ctx.organization_id,
            file_id,
            acl_emails,
            acl_uncertain,
            permitted="drive:connect" in ctx.permissions,
        )

    view = await conversations.open_citation(
        db,
        ctx,
        body.thread_id,
        body.message_id,
        body.n,
        now=now,
        retention_days=retention_days,
        drive_check=drive_check,
    )
    return view.model_copy(update={"preview": None})
