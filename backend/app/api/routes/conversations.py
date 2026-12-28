"""Conversations (spec 004, T051; FR-49, FR-63; plan « Contrat API », « Ouvrir une citation »).

GET /conversations/{conversation_id}/messages/{message_id}/citations/{n} -> `CitationView`

Needs `configured_agents:use` in the active organization, which every role has (spec 009, ADR-0012):
a Guest checks the answers of the agents shared with them, and reads nothing else of a base;
the conversation must be the current user's (`conversation_not_found` otherwise, the same answer
as one that does not exist), the message one of its answers and `n` one of that answer's citations
(`citation_not_found` otherwise). The rights are checked again at EVERY opening
(`conversations.open_citation`): `available` with the passage's text, its document's name and its
address read now (spec 006: of a Drive document, its file is checked with Google, with the
reader's own token, FR-48); `document_deleted` or `access_removed`, without anything of the
passage; for an
Owner or Admin of the organization who is not a member of the base, 403
`not_a_knowledge_base_member`, audited (FR-13, decision (a) of 2026-12-09). Only a
passage given to the user, and cited by that answer, can be opened: no id of a passage is ever
taken from the request.
"""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path

from app.api.dependencies import ClockDep, FileAccessDep, SettingsDep
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.search import CitationView
from app.services import conversations

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get(
    "/{conversation_id}/messages/{message_id}/citations/{n}",
    name="open_citation",
    response_model=CitationView,
)
async def open_citation(
    conversation_id: UUID,
    message_id: UUID,
    n: Annotated[int, Path(ge=1, description="The number of the citation in the answer, from 1.")],
    ctx: Annotated[OrgContext, require("configured_agents:use")],
    db: RequestDbDep,
    clock: ClockDep,
    files: FileAccessDep,
    settings: SettingsDep,
) -> CitationView:
    async def drive_check(file_id: str, acl_emails: Sequence[str], acl_uncertain: bool) -> bool:
        # Spec 006 (FR-48): the reader's own access to the file, checked now (cache permitted).
        return await files.may_read(
            ctx.principal,
            ctx.organization_id,
            file_id,
            acl_emails,
            acl_uncertain,
            permitted="drive:connect" in ctx.permissions,
        )

    return await conversations.open_citation(
        db,
        ctx,
        conversation_id,
        message_id,
        n,
        now=clock.now(),
        retention_days=settings.conversation_retention_days,
        drive_check=drive_check,
    )
