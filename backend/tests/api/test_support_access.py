"""The support access (spec 031): who is an operator, asking, deciding, ending (AC-1 to AC-6, AC-9,
AC-11). What the sheet holds is in `test_support_sheet.py`."""

import uuid
from datetime import timedelta
from typing import Any

import pytest

from tests.api.test_suspended_routes import DELETION, of_an_organization, schedule
from tests.factories import World
from tests.route_requests import api_routes, concrete_path, opened_by_a_link, sample_request
from tests.support import CODE, MINE, OPEN, RECEIVED, Support, refusal, told

NOWHERE = "/api/no-such-route"
CLOSED = (409, "support_request_closed")
MISSING = (404, "support_request_not_found")
OVER = (410, "support_access_ended")


@pytest.fixture
def support(world: World) -> Support:
    eve = world.add_person("eve", "Eve", "eve@acme.example")
    world.add_member(world.acme, eve, "owner")
    return Support(world)


def iso(moment: Any) -> str:
    text: str = moment.isoformat()
    return text.replace("+00:00", "Z")


# --- AC-1: who is an operator ---


def test_nobody_is_an_operator_by_default(support: Support) -> None:
    """The routes of the support are those of a platform that has none."""
    world = support.world
    for person, org in ((support.omar, None), (world.alice, world.acme)):
        client = world.client_as(person, org)
        never = client.get(NOWHERE)
        for path in (MINE, f"{MINE}/{uuid.uuid4()}/sheet/organization"):
            assert (client.get(path).status_code, client.get(path).json()) == (404, never.json())
        assert client.get("/api/auth/session").json()["support_operator"] is False
    alice = world.client_as(world.alice, world.acme)
    for method, path in (("GET", OPEN), ("GET", RECEIVED), ("PUT", CODE)):
        assert alice.request(method, path).json() == never.json()
    assert alice.get("/api/organization").json()["support_available"] is False


def test_only_a_designated_account_operates(support: Support) -> None:
    world = support.world
    alice = support.client(world.alice, world.acme)
    never = alice.get(NOWHERE).json()
    body = {"code": support.code(), "reason": "Documents bloqués", "hours": 24}
    request = support.opened()
    for answer in (
        alice.get(MINE),
        alice.post(MINE, json=body),
        support.sheet(request, by=alice),
    ):
        assert (answer.status_code, answer.json()) == (404, never)
    assert alice.get("/api/auth/session").json()["support_operator"] is False
    assert support.operator().get("/api/auth/session").json()["support_operator"] is True
    shown = {
        person.key: support.client(person, world.acme).get("/api/organization").json()
        for person in (world.alice, world.bob, world.carole, world.dave)
    }
    assert {key: o["support_available"] for key, o in shown.items()} == {
        "alice": True,
        "bob": True,
        "carole": False,
        "dave": False,
    }


@pytest.mark.parametrize("access", ["none", "open"])
def test_an_operator_enters_no_organization(support: Support, access: str) -> None:
    """AC-1, AC-9: every route of an organization, read or write, whether its access is open or
    not: the answer of an organization that never was."""
    world = support.world
    if access == "open":
        support.opened()
    omar = support.operator()
    assert omar.get("/api/organizations").json() == []
    before = {org: len(world.audit(org)) for org in (world.acme, world.globex)}
    tried, wrong = 0, {}
    for route in api_routes():
        if opened_by_a_link(route) or not of_an_organization(route):
            continue
        for method in sorted(route.methods - {"HEAD"}):
            for org in (world.acme, world.globex, uuid.uuid4()):
                headers = {"X-Organization-Id": str(org)}
                answer = omar.request(
                    method, concrete_path(route.path), **sample_request(route, headers)
                )
                tried += 1
                if refusal(answer) != (404, "organization_not_found"):
                    wrong[f"{method} {route.path}"] = answer.text
    assert wrong == {} and tried > 300
    assert {org: len(world.audit(org)) for org in before} == before


# --- AC-2, AC-3: the code and the request ---


def test_the_answer_never_tells_whether_a_code_works(support: Support) -> None:
    world = support.world
    old = support.code()
    new = support.client(world.alice, world.acme).put(CODE).json()["code"]
    omar = support.operator()
    typed = f" {new[:5].lower()}-{new[5:]} ".replace("0", "O").replace("1", "l")
    answers = [support.ask(code, by=omar) for code in (typed, "Z" * 26, old, "à\x7f?")]
    assert {(a.status_code, a.content) for a in answers} == {(202, b"")}

    mine = omar.get(MINE).json()
    assert len(mine) == 4
    assert len({tuple(sorted((k, v) for k, v in r.items() if k != "id")) for r in mine}) == 1
    assert set(mine[0]) == {
        "id",
        "reason",
        "hours",
        "status",
        "created_at",
        "expires_at",
        "end_reason",
    }
    alice = support.client(world.alice, world.acme).get(RECEIVED).json()
    assert [r["operator_email"] for r in alice["requests"]] == ["omar@forge.test"]
    assert support.client(world.gina, world.globex).get(RECEIVED).json()["requests"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"reason": "Trop peu"},
        {"reason": "  court    "},
        {"reason": "x" * 301},
        {"reason": "Documents\x00 bloqués"},
        {"hours": 48},
        {"hours": 0},
        {"code": " "},
        {"code": "Z" * 65},
        {"organization_id": str(uuid.uuid4())},
    ],
)
def test_a_request_is_checked(support: Support, body: dict[str, Any]) -> None:
    omar = support.operator()
    asked = {"code": support.code(), "reason": "Documents bloqués", "hours": 1}
    assert omar.post(MINE, json=asked | body).status_code == 422
    assert omar.get(MINE).json() == []


def test_ten_requests_an_hour(support: Support) -> None:
    omar, code = support.operator(), support.code()
    for i in range(10):
        assert support.ask(f"{i}" * 26, by=omar).status_code == 202
    assert refusal(support.ask(code, by=omar)) == (429, "too_many_support_requests")
    support.world.clock.advance(hours=1)
    assert support.ask(code, by=omar).status_code == 202


def test_the_code_belongs_to_the_owners(support: Support) -> None:
    """AC-3: the same for each Owner, hard to guess, replaced at will; told to nobody else."""
    world = support.world
    code = support.code()
    assert len(code) == 26 and code.isascii() and code.isalnum()
    assert support.code(world.eve) == code
    assert support.code(world.gina, world.globex) != code
    for person in (world.bob, world.carole, world.dave):
        client = support.client(person, world.acme)
        for method, path in (("GET", RECEIVED), ("PUT", CODE)):
            assert refusal(client.request(method, path)) == (403, "permission_denied")
    new = support.client(world.eve, world.acme).put(CODE).json()["code"]
    assert new != code and support.code() == new
    assert told(world, world.acme) == [("code_replaced", world.eve.id, {})]


# --- AC-4, AC-5: accepting ---


def test_an_owner_alone_decides(support: Support) -> None:
    world = support.world
    assert support.ask(support.code(), hours=1).status_code == 202
    waiting = support.last()
    assert {k: waiting[k] for k in ("status", "hours", "decided_at", "ended_at")} == {
        "status": "pending",
        "hours": 1,
        "decided_at": None,
        "ended_at": None,
    }
    for decision in ("accept", "refuse", "stop"):
        for person in (world.bob, world.carole, world.dave):
            answer = support.decide(waiting["id"], decision, by=person)
            assert refusal(answer) == (403, "permission_denied")
        gina = support.decide(waiting["id"], decision, by=world.gina, org=world.globex)
        assert refusal(gina) == MISSING
        stranger = support.decide(waiting["id"], decision, by=world.gina)
        assert refusal(stranger) == (404, "organization_not_found")
    assert refusal(support.decide(waiting["id"], "stop")) == CLOSED
    assert support.last() == waiting
    assert refusal(support.sheet(waiting["id"])) == MISSING, "asked is not accepted"

    world.clock.advance(minutes=50)
    assert support.decide(waiting["id"], "accept").status_code == 204
    accepted = support.last()
    assert (accepted["status"], accepted["expires_at"]) == (
        "open",
        iso(world.now + timedelta(hours=1)),
    )
    world.clock.advance(minutes=59)
    assert support.sheet(waiting["id"]).json()["name"] == "Acme"
    for decision in ("accept", "refuse"):
        assert refusal(support.decide(waiting["id"], decision, by=world.eve)) == CLOSED


def test_a_refusal(support: Support) -> None:
    support.ask(support.code())
    request = support.last()["id"]
    assert support.decide(request, "refuse").status_code == 204
    assert support.operator().get(MINE).json()[0]["status"] == "refused"
    assert refusal(support.sheet(request)) == MISSING
    assert refusal(support.decide(request, "accept")) == CLOSED
    assert support.ask(support.code()).status_code == 202, "another one may be asked"


def test_a_request_waits_a_week(support: Support) -> None:
    """AC-5."""
    world, code = support.world, support.code()
    support.ask(code)
    request = support.last()["id"]
    assert refusal(support.ask(code)) == (409, "support_request_open")
    world.clock.advance(days=7)
    world.renew_sessions()
    assert refusal(support.decide(request, "accept")) == CLOSED
    assert (support.last()["status"], support.last()["end_reason"]) == ("ended", "unanswered")
    assert support.ask(support.code()).status_code == 202


def test_a_member_never_has_a_support_access(support: Support) -> None:
    """AC-5, AC-9: once Omar joins, his access ends; he has the rights of a Guest, no other."""
    world = support.world
    request = support.opened()
    invitation = world.add_invitation(world.acme, "omar@forge.test", "guest", world.bob)
    omar = support.operator()
    assert omar.post(f"/api/invitations/{invitation}/accept").status_code == 200
    assert refusal(support.sheet(request, by=omar)) == OVER
    assert omar.get(MINE).json()[0]["end_reason"] == "became_member"
    assert support.client(world.alice, world.acme).get(OPEN).json() == {"open": []}
    assert told(world, world.acme)[-1] == (
        "ended",
        None,
        {"reason": "became_member", "user_id": str(support.omar.id)},
    )
    assert support.ask(support.code(), by=omar).status_code == 202
    assert support.last()["id"] == request, "nothing reaches the organization"
    guest = {"X-Organization-Id": str(world.acme)}
    assert omar.get("/api/organization", headers=guest).json()["role"] == "guest"
    assert refusal(omar.get(RECEIVED, headers=guest)) == (403, "permission_denied")


# --- AC-6: ending ---


@pytest.mark.parametrize("end", ["stopped", "expired", "operator_removed"])
def test_an_end_is_immediate(support: Support, end: str) -> None:
    """AC-6: at the next request, a page already open included."""
    world = support.world
    request = support.opened()
    omar = support.operator()
    assert support.sheet(request, by=omar).status_code == 200
    alice, bob = (support.client(p, world.acme) for p in (world.alice, world.bob))
    until = iso(world.now + timedelta(hours=24))
    assert alice.get(OPEN).json() == {"open": [{"id": request, "expires_at": until}]}
    assert bob.get(OPEN).json() == alice.get(OPEN).json()
    for person in (world.carole, world.dave):
        answer = support.client(person, world.acme).get(OPEN)
        assert refusal(answer) == (403, "permission_denied")

    if end == "stopped":
        assert support.decide(request, "stop", by=world.eve).status_code == 204
        assert refusal(support.sheet(request, by=omar)) == OVER
    elif end == "expired":
        world.clock.advance(hours=24)
        world.renew_sessions()
        assert refusal(support.sheet(request)) == OVER
    else:
        support.settings = {"support_operators": "nina@forge.test"}
        assert support.sheet(request).json() == {"detail": "Not Found"}
    alice = support.client(world.people["alice"], world.acme)
    assert alice.get(OPEN).json() == {"open": []}
    assert (support.last()["status"], support.last()["end_reason"]) == ("ended", end)
    assert refusal(support.decide(request, "stop")) == CLOSED


# --- AC-11: an organization about to be deleted ---


def test_a_suspended_organization_closes_everything(support: Support) -> None:
    world, code = support.world, support.code()
    request = support.opened()
    nina = world.add_person("nina", "Nina", "nina@forge.test")
    world.clock.advance(seconds=1)
    assert support.ask(code, by=support.client(nina)).status_code == 202
    waiting = support.last()["id"]
    schedule(world)
    assert refusal(support.sheet(request)) == OVER
    assert refusal(support.decide(waiting, "accept")) == (409, "organization_suspended")
    late = world.add_person("late", "Late", "late@forge.test")
    support.settings = {"support_operators": "omar@forge.test,nina@forge.test,late@forge.test"}
    assert support.ask(code, by=support.client(late)).status_code == 202

    assert support.client(world.eve, world.acme).delete(DELETION).status_code == 204
    received = support.client(world.alice, world.acme).get(RECEIVED).json()
    assert {r["id"]: r["end_reason"] for r in received["requests"]} == {
        request: "organization_suspended",
        waiting: "organization_suspended",
    }
    assert received["code"] == code
    assert refusal(support.sheet(request)) == OVER
    world.clock.advance(minutes=1)
    assert support.ask(code).status_code == 202
    assert support.last()["status"] == "pending", "the code works again"
    ended = [details for action, _, details in told(world, world.acme) if action == "ended"]
    assert ended == [{"reason": "organization_suspended", "user_id": str(support.omar.id)}]
