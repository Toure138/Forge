"""Who changes the spending limits, and what a change does (spec 013, T018 and T019; FR-2 to FR-5,
FR-22): `PUT /organization/spending/limits` and `PUT /organization/members/{id}/spending-limit`."""

import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import NoResultFound

from app.core.errors import ApiError
from app.services import memberships, spending
from tests.api.spending import COST, GEMINI, OUTPUT, REACHED, USAGE, Desk
from tests.api.test_cross_org_ids import snapshot
from tests.api.test_members import NOT_FOUND, PERMISSION_DENIED
from tests.api.test_rag_agent import cited
from tests.api.test_spending_view import DOLLAR, ME, OVERVIEW
from tests.conftest import RequestDbFactory
from tests.factories import World
from tests.fakes.models import FakeModels

LIMITS = "/api/organization/spending/limits"
ABOVE_CAP = {
    "code": "limit_above_platform_cap",
    "message": "This limit is above the maximum set by the platform.",
}
BEFORE = {"organization": 50 * DOLLAR, "member": 10 * DOLLAR, "guest": 2 * DOLLAR}


@pytest.fixture
def world(kb_world: World) -> World:
    for org in (kb_world.acme, kb_world.globex):
        kb_world.set_spending_limits(org, **BEFORE)
    return kb_world


def body(organization: Any = 50, member: Any = 10, guest: Any = 2) -> dict[str, Any]:
    return {
        "organization_limit_usd": organization,
        "member_limit_usd": member,
        "guest_limit_usd": guest,
    }


def stored(world: World, org: uuid.UUID) -> dict[str, Any]:
    """Every limit of `org`: its own, then the particular ones by person."""
    columns = "organization_limit_micros, member_limit_micros, guest_limit_micros"
    (limits,) = world.query(org, f"SELECT {columns} FROM organizations WHERE id = %s", org)
    people = world.query(
        org,
        "SELECT user_id, spending_limit_micros FROM memberships"
        " WHERE organization_id = %s AND spending_limit_micros IS NOT NULL",
        org,
    )
    return {
        **{name.removesuffix("_limit_micros"): value for name, value in limits.items()},
        **{row["user_id"]: row["spending_limit_micros"] for row in people},
    }


Call = Callable[[TestClient, World], httpx.Response]
Changes = Callable[[World], dict[Any, Any]]


def member_limit(person: uuid.UUID) -> str:
    return f"/api/organization/members/{person}/spending-limit"


# route: (request, status of a success, what it changes, the details of its entry in the log)
ROUTES: dict[str, tuple[Call, int, Changes, Changes | None]] = {
    "read": (lambda c, w: c.get(OVERVIEW), 200, lambda w: {}, None),
    "limits": (
        lambda c, w: c.put(LIMITS, json=body(organization=40.5, guest=0)),
        200,
        lambda w: {"organization": 40_500_000, "guest": 0},
        lambda w: {
            "from_organization_limit_micros": 50_000_000,
            "to_organization_limit_micros": 40_500_000,
            "from_guest_limit_micros": 2_000_000,
            "to_guest_limit_micros": 0,
        },
    ),
    # Of an Owner: an Admin changes it too, as they change their own (plan, « Écarts », 4).
    "owner": (
        lambda c, w: c.put(member_limit(w.alice.id), json={"limit_usd": 0.29}),
        204,
        lambda w: {w.alice.id: 290_000},
        lambda w: {
            "user_id": str(w.alice.id),
            "from_limit_micros": None,
            "to_limit_micros": 290_000,
        },
    ),
    "admin": (
        lambda c, w: c.put(member_limit(w.bob.id), json={"limit_usd": 20}),
        204,
        lambda w: {w.bob.id: 20 * DOLLAR},
        lambda w: {
            "user_id": str(w.bob.id),
            "from_limit_micros": None,
            "to_limit_micros": 20 * DOLLAR,
        },
    ),
}


@pytest.mark.parametrize("route", list(ROUTES))
@pytest.mark.parametrize("who", ["alice", "bob", "carole", "dave"])
def test_only_owner_and_admin_read_and_change_limits(world: World, who: str, route: str) -> None:
    """AC-1 (FR-2, FR-22): Alice and Bob succeed, and a change is logged with the old and the new
    value; the others are refused, the refusal is logged and nothing changes. Sent again, the same
    values change nothing and log nothing."""
    call, status, changes, details = ROUTES[route]
    actor, client = world.people[who], world.client_as(world.people[who], world.acme)
    globex = stored(world, world.globex)

    response = call(client, world)

    (event,) = world.audit(world.acme) or [None]
    if who in ("carole", "dave"):
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
        assert stored(world, world.acme) == BEFORE
        assert event is not None
        assert (event["actor_user_id"], event["action"], event["outcome"], event["details"]) == (
            actor.id,
            "permission.denied",
            "denied",
            {"permission": "spending:manage"},
        )
        return
    assert response.status_code == status, response.text
    assert stored(world, world.acme) == BEFORE | changes(world)
    assert stored(world, world.globex) == globex
    if details is None:
        assert event is None
        return
    assert event is not None
    assert (event["action"], event["target_type"], event["target_id"]) == (
        ("spending.limits_updated", "organization", str(world.acme))
        if route == "limits"
        else ("spending.member_limit_updated", "member", details(world)["user_id"])
    )
    assert (event["actor_user_id"], event["outcome"]) == (actor.id, "success")
    assert event["details"] == details(world)
    if response.content:  # the new view, at once
        assert response.json() == client.get(OVERVIEW).json()
        assert response.json()["limits"] == body(organization=40.5, guest=0)

    assert call(client, world).status_code == status
    assert world.audit(world.acme) == [event]


def test_invalid_limit_changes_nothing(world: World) -> None:
    """AC-2 (FR-1, FR-3, FR-5): a new organization has the limits of Q3. An amount below 0, empty
    or above the cap is refused, the last one with its reason, even beside two valid ones."""
    alice = world.client_as(world.alice, settings={"organization_monthly_cap_usd": 100})
    created = uuid.UUID(alice.post("/api/organizations", json={"name": "Initech"}).json()["id"])
    alice.headers["X-Organization-Id"] = str(created)
    assert alice.get(OVERVIEW).json()["limits"] == body(50, 10, 2)
    audit = world.audit(created)

    for wrong in (-1, None, "", 5.001):
        for field in ("organization", "member", "guest"):
            assert alice.put(LIMITS, json=body(**{field: wrong})).status_code == 422, wrong
    for above in (100.01, 1e300):
        for field in ("organization", "member", "guest"):
            refused = alice.put(LIMITS, json=body(1, 1, 1) | body(**{field: above}))
            assert (refused.status_code, refused.json()) == (422, ABOVE_CAP)
    path = member_limit(world.alice.id)
    for wrong in ({}, {"limit_usd": -1}, {"limit_usd": ""}, {"limit_usd": 5, "role": "owner"}):
        assert alice.put(path, json=wrong).status_code == 422, wrong
    refused = alice.put(path, json={"limit_usd": 100.01})
    assert (refused.status_code, refused.json()) == (422, ABOVE_CAP)
    assert stored(world, created) == BEFORE
    assert world.audit(created) == audit

    assert alice.put(LIMITS, json=body(100, 100, 0)).status_code == 200  # the cap is allowed
    assert alice.put(path, json={"limit_usd": 100}).status_code == 204


def test_new_organizations_share_the_platform_cap(world: World) -> None:
    """AC-14 (US-4, FR-5): Eve, blocked in Acme, creates organizations: each one is stopped by its
    own limits, and all of them together by the cap of the platform."""
    desk = Desk(world)
    desk.reach("person")
    # No usage told: a call keeps its whole reservation, more than half of the cap.
    settings = {"llm_model": GEMINI, "platform_monthly_cap_usd": 2.5 * OUTPUT / DOLLAR}
    models = FakeModels(default=lambda messages: "Bonjour")
    eve = world.client_as(world.eve, world.acme, models=models, settings=settings)
    assert desk.ask(eve, "assistant").json() == desk.refusal("person")

    created = [
        eve.post("/api/organizations", json={"name": name}).json()["id"] for name in ("Un", "Deux")
    ]
    eve.headers["X-Organization-Id"] = created[0]
    lowered = body(organization=REACHED / DOLLAR)
    assert eve.put(LIMITS, json=lowered).status_code == 200
    assert desk.ask(eve, "assistant").json() == desk.refusal("organization", free=False)
    assert models.calls == []
    assert eve.put(LIMITS, json=body()).status_code == 200
    assert desk.ask(eve, "assistant").status_code == 200
    assert len(models.calls) == 1

    eve.headers["X-Organization-Id"] = created[1]
    assert desk.ask(eve, "assistant").json() == desk.refusal("platform", free=False)
    assert len(models.calls) == 1


def test_lowered_cap_applies(world: World) -> None:
    """AC-14 (FR-5): the operator lowers the cap of an organization under the limit of Acme: the
    cap applies to the next message, though the limit is still the one that was set."""
    desk = Desk(world)
    models = FakeModels(default=lambda messages: "Bonjour")
    eve = world.client_as(world.eve, world.acme, models=models)
    assert desk.ask(eve, "assistant").status_code == 200

    lowered = {"organization_monthly_cap_usd": REACHED / DOLLAR}
    eve = world.client_as(world.eve, world.acme, models=models, settings=lowered)
    assert desk.ask(eve, "assistant").json() == desk.refusal("organization")
    assert len(models.calls) == 1
    assert stored(world, world.acme) == BEFORE


def test_member_limit_applies_to_the_next_message(world: World) -> None:
    """AC-3 (FR-2, FR-4, P4): Eve is at her limit. A higher one of her own lets her next message
    pass, for her only; removed, at 0 $, or gone with her role, she is refused again. What she
    spent is kept all along."""
    desk = Desk(world)
    world.set_spending_limits(world.acme, member=REACHED, guest=REACHED)
    found = world.indexed_document(world.contrats, ["Le préavis est de trois mois."])
    models = FakeModels(default=cited(found.chunks[0], "Trois mois."), usage=USAGE)
    bob = world.client_as(world.bob, world.acme)
    eve = world.client_as(world.eve, world.acme, models=models)
    carole = world.client_as(world.carole, world.acme, models=models)
    path = member_limit(world.eve.id)

    def limit(usd: float | None) -> None:
        assert bob.put(path, json={"limit_usd": usd}).status_code == 204

    def passes() -> None:
        before = desk.used.get(world.eve.id, 0)
        response = desk.ask(eve, "configured")
        assert response.status_code == 200 and "event: final" in response.text, response.text
        assert desk.used[world.eve.id] == before + COST

    def refused() -> None:
        before = desk.used
        assert desk.ask(eve, "configured").json() == desk.refusal("person")
        assert desk.used == before

    refused()
    limit(1)
    passes()
    assert desk.ask(carole, "configured").json() == desk.refusal("person")
    limit(None)
    refused()
    limit(1)
    passes()
    limit(0)
    refused()
    limit(1)
    passes()

    # The same role again changes nothing; another one takes the limit away, and says so.
    role = f"/api/organization/members/{world.eve.id}"
    log = world.audit(world.acme)
    assert bob.patch(role, json={"role": "member"}).status_code == 200
    assert stored(world, world.acme)[world.eve.id] == DOLLAR
    assert world.audit(world.acme) == log
    assert bob.patch(role, json={"role": "guest"}).status_code == 200
    assert world.eve.id not in stored(world, world.acme)
    changed, removed = world.audit(world.acme)[-2:]
    assert (changed["action"], removed["action"]) == (
        "member.role_changed",
        "spending.member_limit_updated",
    )
    assert (removed["actor_user_id"], removed["target_id"], removed["details"]) == (
        world.bob.id,
        str(world.eve.id),
        {"user_id": str(world.eve.id), "from_limit_micros": DOLLAR, "to_limit_micros": None},
    )
    world.add_kb_member(world.contrats, world.eve, "reader")  # gone with her role too
    shared = carole.post(
        f"/api/configured-agents/{desk.shared.id}/shares", json={"email": world.eve.email}
    )
    assert shared.status_code == 201, shared.text
    refused()
    assert desk.used == {world.eve.id: 3 * COST}
    assert eve.get(ME).json()["spent_usd"] == 3 * COST / DOLLAR

    # Without a limit of their own, a change of role says nothing of it.
    log = world.audit(world.acme)
    assert bob.patch(role, json={"role": "member"}).status_code == 200
    assert [e["action"] for e in world.audit(world.acme)[len(log) :]] == ["member.role_changed"]


def test_unknown_and_foreign_members_answer_the_same(world: World) -> None:
    """AC-1 (FR-20): Gina, a person who left and nobody at all: the same 404, above the cap too;
    nothing changes nor is logged, here or in Globex."""
    frank = world.add_person("frank", "Frank Garnier", "frank@acme.example")
    world.set_spending_limit(world.globex, world.gina, 3 * DOLLAR)
    before = [(stored(world, org), world.audit(org)) for org in (world.acme, world.globex)]
    bob = world.client_as(world.bob, world.acme, settings={"organization_monthly_cap_usd": 100})
    for usd in (5, None, 500):
        answers = [
            bob.put(member_limit(person), json={"limit_usd": usd})
            for person in (world.gina.id, frank.id, uuid.uuid4())
        ]
        assert [(a.status_code, a.json()) for a in answers] == [(404, NOT_FOUND)] * 3
        assert len({snapshot(a)[2] for a in answers}) == 1
    after = [(stored(world, org), world.audit(org)) for org in (world.acme, world.globex)]
    assert after == before


async def test_limits_filter_the_organization_explicitly(
    world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: besides RLS, every query names the organization. In the context of Acme,
    asking for Globex finds nothing and changes nothing (RLS alone would find Acme)."""
    lowered = spending.OrganizationLimits(1, 1, 1)
    caps = spending.Caps(10**12, 10**12)
    async with request_db_factory() as db:
        await db.set_user(world.alice.id, world.alice.email)
        await db.set_organization(world.acme)
        db.organization_id = world.globex
        with pytest.raises(NoResultFound):
            await spending.overview(db, caps=caps, now=world.now)
        with pytest.raises(NoResultFound):
            await spending.set_limits(db, lowered, caps=caps, now=world.now)
        with pytest.raises(ApiError, match="not_found"):
            await memberships.set_spending_limit(
                db, user_id=world.eve.id, limit_micros=1, caps=caps, now=world.now
            )
    assert stored(world, world.acme) == BEFORE
