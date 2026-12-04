"""`require_kb` and `require_readable`: the single gate of the knowledge base routes (spec 004,
T021; plan « Autorisation », « Réponses de refus », R19).

FR-4 (a base one is not a member of behaves as a base that does not exist, for a Member of the
organization), FR-8 (the base role is read again at each request), FR-13 and AC-15 (an
organization Owner or Admin who is not a member gets an explicit, audited refusal), AC-47 (a request
on several bases is refused whole by its first unreadable base).

The routes below are synthetic, mounted on a test application (the base routes arrive in T022 and
after): each one answers with what the gate let through.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from typing import Annotated, Any

import httpx
import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.auth.sessions import SESSION_COOKIE
from app.core import authz
from app.core.authz import KbContext, OrgContext
from app.core.clock import Clock
from app.db.context import RequestDbDep
from app.services import knowledge_bases
from tests.conftest import RequestDbFactory, client_for, create_test_app
from tests.factories import CSRF_HEADER, ORG_HEADER, KnowledgeBase, Person, World

KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
NOT_A_MEMBER = {
    "code": "not_a_knowledge_base_member",
    "message": "You are not a member of this knowledge base.",
}
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}


class Ids(BaseModel):
    ids: list[uuid.UUID]


def _granted(ctx: KbContext) -> dict[str, Any]:
    return {
        "knowledge_base_id": str(ctx.knowledge_base_id),
        "name": ctx.name,
        "level": ctx.level,
        "access": ctx.access,
        "role": ctx.role,
        "permissions": sorted(ctx.permissions),
    }


def gate_router() -> APIRouter:
    """Synthetic routes, one per kind of gate."""
    router = APIRouter(prefix="/test-kb")

    @router.get("/{kb_id}/read")
    async def read(ctx: Annotated[KbContext, authz.require_kb("kb:read")]) -> dict[str, Any]:
        return _granted(ctx)

    @router.post("/{kb_id}/write")
    async def write(ctx: Annotated[KbContext, authz.require_kb("kb:write")]) -> dict[str, Any]:
        return _granted(ctx)

    @router.put("/{kb_id}/manage")
    async def manage(
        ctx: Annotated[KbContext, authz.require_kb("kb:manage", administer=True)],
    ) -> dict[str, Any]:
        return _granted(ctx)

    @router.post("/readable")
    async def readable(
        request: Request,
        body: Ids,
        ctx: Annotated[OrgContext, authz.require("knowledge_bases:use")],
        db: RequestDbDep,
    ) -> dict[str, Any]:
        clock: Clock = request.app.state.clock
        granted = await knowledge_bases.require_readable(db, ctx, body.ids, now=clock.now())
        return {"readable": [_granted(kb) for kb in granted]}

    return router


@pytest.fixture
def gate(kb_world: World) -> Iterator[Callable[[Person, uuid.UUID], TestClient]]:
    """`gate(person, org)`: `person`'s browser in `org`, on an application with the synthetic
    routes (one application per call, like `world.client_as`)."""
    clients: list[TestClient] = []

    def _make(person: Person, org: uuid.UUID) -> TestClient:
        app: FastAPI = create_test_app(kb_world.clock, kb_world.fake_google)
        app.include_router(gate_router(), prefix="/api")
        client = client_for(app)
        client.__enter__()
        clients.append(client)
        client.cookies.set(SESSION_COOKIE, person.session_token)
        client.headers[CSRF_HEADER] = person.csrf_token
        client.headers[ORG_HEADER] = str(org)
        return client

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


def security_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [
        r.security_event  # type: ignore[attr-defined]
        for r in caplog.records
        if r.name == "forge.security"
    ]


def snapshot(response: httpx.Response) -> tuple[int, list[tuple[str, str]], bytes]:
    """Everything the client receives: status, headers (in order) and body bytes."""
    return response.status_code, list(response.headers.multi_items()), response.content


def call(client: TestClient, route: str, kb_id: uuid.UUID) -> httpx.Response:
    method = {"read": "GET", "write": "POST", "manage": "PUT"}[route]
    return client.request(method, f"/api/test-kb/{kb_id}/{route}")


def new_entries(world: World, org: uuid.UUID, before: list[dict[str, Any]]) -> list[Any]:
    return [
        (
            e["actor_user_id"],
            e["action"],
            e["outcome"],
            e["target_type"],
            e["target_id"],
            e["details"],
        )
        for e in world.audit(org)[len(before) :]
    ]


# case -> (person, base or None for an unknown id, synthetic route); expectations in the test.
OUTCOMES = {
    "member_with_perm": ("eve", "contrats", "read"),
    "member_without_perm": ("eve", "contrats", "write"),
    "non_member_member": ("eve", "rh", "read"),
    "non_member_admin_read": ("bob", "rh", "read"),
    "non_member_admin_administer": ("bob", "rh", "manage"),
    "guest": ("dave", "contrats", "read"),
    "other_org": ("carole", "ventes", "read"),
    "unknown": ("carole", None, "read"),
}


@pytest.mark.parametrize("case", list(OUTCOMES))
def test_require_kb_outcomes(
    kb_world: World,
    gate: Callable[[Person, uuid.UUID], TestClient],
    caplog: pytest.LogCaptureFixture,
    case: str,
) -> None:
    """Plan « Autorisation » (steps 1 to 5) and « Réponses de refus »: each kind of caller, its
    answer, and where the refusal is logged."""
    world = kb_world
    person_key, base_key, route = OUTCOMES[case]
    person: Person = getattr(world, person_key)
    base: KnowledgeBase | None = getattr(world, base_key) if base_key else None
    kb_id = base.id if base else uuid.uuid4()
    acme_before, globex_before = world.audit(world.acme), world.audit(world.globex)
    client = gate(person, world.acme)

    with caplog.at_level(logging.INFO, logger="forge.security"):
        response = call(client, route, kb_id)
        # The same request on a base that does not exist, for the « identical » cases.
        missing = call(client, route, uuid.uuid4())

    acme_new = new_entries(world, world.acme, acme_before)
    kb_denials = [e for e in security_events(caplog) if e["name"] == "knowledge_base_access_denied"]
    if case == "member_with_perm":
        assert response.status_code == 200
        assert response.json() == {
            "knowledge_base_id": str(world.contrats.id),
            "name": "Contrats",
            "level": "standard",
            "access": "member",
            "role": "reader",
            "permissions": ["kb:read"],
        }
    elif case == "member_without_perm":
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
        assert acme_new[0] == (
            world.eve.id,
            "permission.denied",
            "denied",
            "knowledge_base",
            str(world.contrats.id),
            {"permission": "kb:write", "knowledge_base_id": str(world.contrats.id)},
        )
    elif case == "non_member_admin_read":
        assert (response.status_code, response.json()) == (403, NOT_A_MEMBER)
        assert acme_new[0] == (
            world.bob.id,
            "knowledge_base.access_denied",
            "denied",
            "knowledge_base",
            str(world.rh.id),
            {"permission": "kb:read"},
        )
        # Not on the platform log: only the second call (a missing base) is.
        assert len(kb_denials) == 1
    elif case == "non_member_admin_administer":
        assert response.status_code == 200
        assert response.json() == {
            "knowledge_base_id": str(world.rh.id),
            "name": "RH",
            "level": "confidential",
            "access": "administer",
            "role": None,
            "permissions": [],
        }
    elif case == "guest":
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
        assert acme_new[0] == (
            world.dave.id,
            "permission.denied",
            "denied",
            "organization",
            str(world.acme),
            {"permission": "knowledge_bases:use"},
        )
        assert snapshot(response) == snapshot(missing)  # nothing about the base is read
    else:  # non_member_member, other_org, unknown: exactly the answer of a missing base
        assert (response.status_code, response.json()) == (404, KB_NOT_FOUND)
        assert snapshot(response) == snapshot(missing)
        assert acme_new == []
        assert kb_denials[0] == {
            "name": "knowledge_base_access_denied",
            "user_id": str(person.id),
            "organization_id": str(world.acme),
            "reason": None,
        }
    if case in {"member_with_perm", "non_member_admin_administer"}:
        assert acme_new == []
    assert world.audit(world.globex) == globex_before


def test_non_member_member_denial_goes_to_platform_log(
    kb_world: World,
    gate: Callable[[Person, uuid.UUID], TestClient],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R19 (FR-4, FR-13): Eve, Member of Acme, aiming at « RH » gets a 404 logged on the platform
    log only; Bob, Admin, aiming at it gets a 403 logged in Acme's audit log only."""
    world = kb_world
    acme_before = world.audit(world.acme)
    eve, bob = gate(world.eve, world.acme), gate(world.bob, world.acme)

    with caplog.at_level(logging.INFO, logger="forge.security"):
        assert eve.get(f"/api/test-kb/{world.rh.id}/read").status_code == 404
        eve_events = security_events(caplog)
        assert world.audit(world.acme) == acme_before
        caplog.clear()
        assert bob.get(f"/api/test-kb/{world.rh.id}/read").status_code == 403
        bob_events = security_events(caplog)

    assert eve_events == [
        {
            "name": "knowledge_base_access_denied",
            "user_id": str(world.eve.id),
            "organization_id": str(world.acme),
            "reason": None,
        }
    ]
    assert [e for e in bob_events if e["name"] == "knowledge_base_access_denied"] == []
    assert [e["action"] for e in world.audit(world.acme)[len(acme_before) :]] == [
        "knowledge_base.access_denied"
    ]


def test_kb_role_reread_at_each_request(
    kb_world: World, gate: Callable[[Person, uuid.UUID], TestClient]
) -> None:
    """FR-8: Eve's base role is read at each request, in the same session, without reconnecting:
    Reader (write refused), then Editor (write allowed), then removed (the base is not found)."""
    world = kb_world
    eve = gate(world.eve, world.acme)
    contrats = world.contrats.id
    assert eve.post(f"/api/test-kb/{contrats}/write").status_code == 403

    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'editor'"
        " WHERE knowledge_base_id = %s AND user_id = %s",
        contrats,
        world.eve.id,
    )
    granted = eve.post(f"/api/test-kb/{contrats}/write")
    assert granted.status_code == 200
    assert (granted.json()["role"], granted.json()["permissions"]) == (
        "editor",
        ["kb:read", "kb:write"],
    )

    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        contrats,
        world.eve.id,
    )
    gone = eve.get(f"/api/test-kb/{contrats}/read")
    assert (gone.status_code, gone.json()) == (404, KB_NOT_FOUND)


def test_admin_member_takes_administer_path_only_where_declared(
    kb_world: World, gate: Callable[[Person, uuid.UUID], TestClient]
) -> None:
    """FR-11, FR-55: an organization Admin who is a Reader of a base can still do what
    `knowledge_bases:administer` allows (`administer=True`), but nothing else beyond his base
    role (a write stays refused: being an Admin gives no access to the content, FR-13)."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "owner", world.bob: "reader"})
    bob = gate(world.bob, world.acme)

    managed = bob.put(f"/api/test-kb/{projets.id}/manage")
    assert managed.status_code == 200
    assert (managed.json()["access"], managed.json()["role"]) == ("administer", "reader")
    assert bob.get(f"/api/test-kb/{projets.id}/read").json()["access"] == "member"
    refused = bob.post(f"/api/test-kb/{projets.id}/write")
    assert (refused.status_code, refused.json()) == (403, PERMISSION_DENIED)


def test_require_readable_refuses_whole_request_with_first_unreadable_answer(
    kb_world: World, gate: Callable[[Person, uuid.UUID], TestClient]
) -> None:
    """FR-40, FR-46, AC-47: steps 2 to 4 for each base, in the order given; the first unreadable
    base refuses the whole request with its own answer."""
    world = kb_world
    eve, bob = gate(world.eve, world.acme), gate(world.bob, world.acme)
    unknown = uuid.uuid4()

    def readable(client: TestClient, *ids: uuid.UUID) -> httpx.Response:
        return client.post("/api/test-kb/readable", json={"ids": [str(i) for i in ids]})

    allowed = readable(eve, world.contrats.id)
    assert allowed.status_code == 200
    assert [kb["name"] for kb in allowed.json()["readable"]] == ["Contrats"]

    missing = readable(eve, unknown)
    assert (missing.status_code, missing.json()) == (404, KB_NOT_FOUND)
    for ids in ((world.contrats.id, world.rh.id), (world.contrats.id, world.ventes.id)):
        refused = readable(eve, *ids)
        assert snapshot(refused) == snapshot(missing)

    acme_before = world.audit(world.acme)
    first_not_member = readable(bob, world.rh.id, unknown)
    assert (first_not_member.status_code, first_not_member.json()) == (403, NOT_A_MEMBER)
    first_unknown = readable(bob, unknown, world.rh.id)
    assert (first_unknown.status_code, first_unknown.json()) == (404, KB_NOT_FOUND)
    # One refusal audited (« RH », first of its request); the second request stopped at the
    # unknown base, before « RH ».
    assert [(e["action"], e["target_id"]) for e in world.audit(world.acme)[len(acme_before) :]] == [
        ("knowledge_base.access_denied", str(world.rh.id))
    ]


async def test_base_lookup_filters_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: the base is read with an explicit filter on the organization, in addition
    to RLS. Under Acme's context, asking for « Contrats » as if Globex were active finds nothing
    (RLS alone would let the row through)."""
    world = kb_world
    async with request_db_factory() as db:
        await db.set_user(world.carole.id, world.carole.email)
        await db.set_organization(world.acme)
        found = await knowledge_bases.find_with_role(
            db, world.acme, world.contrats.id, world.carole.id
        )
        crossed = await knowledge_bases.find_with_role(
            db, world.globex, world.contrats.id, world.carole.id
        )
    assert (found.name, found.role) == ("Contrats", "owner")
    assert crossed is None
