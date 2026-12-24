"""Who sees what was spent (spec 013, T017; FR-17, FR-18, FR-20): `GET /organization/spending/me`,
one's own account, and `GET /organization/spending`, the organization's, by person.

The whole answers are compared: whatever is not listed here would be a leak (another person's
spending or the total for a Member, the name of an agent, of a base or of a document for anyone).
"""

import uuid
from datetime import date, timedelta
from typing import Any

import pytest

from app.services import spending
from tests.api.spending import set_aside, spend
from tests.api.test_members import PERMISSION_DENIED
from tests.factories import Person, World

ME = "/api/organization/spending/me"
OVERVIEW = "/api/organization/spending"
DOLLAR = 1_000_000
CENT = 10_000
PREVIOUS, CURRENT, NEXT = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)


@pytest.fixture
def world(kb_world: World) -> World:
    """Acme at 50 $, 10 $ per Member and 2 $ per Guest, in November 2026."""
    for org in (kb_world.acme, kb_world.globex):
        kb_world.set_spending_limits(
            org, organization=50 * DOLLAR, member=10 * DOLLAR, guest=2 * DOLLAR
        )
    return kb_world


def mine(spent: float, reserved: float, limit: float, remaining: float) -> dict[str, Any]:
    return {
        "spent_usd": spent,
        "reserved_usd": reserved,
        "limit_usd": limit,
        "remaining_usd": remaining,
        "renews_on": NEXT.isoformat(),
    }


def get(
    world: World, person: Person, path: str, org: uuid.UUID | None = None, **caps: float
) -> Any:
    response = world.client_as(person, org or world.acme, settings=caps).get(path)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("who", ["alice", "bob", "carole", "eve", "dave"])
def test_each_person_sees_only_what_they_may(world: World, who: str) -> None:
    """AC-16 (FR-17, FR-18): everyone sees their own account and nothing else; Owners and Admins
    also see each person and, on one line, the people who left; it adds up to the total."""
    frank = world.add_person("frank", "Frank Garnier", "frank@acme.example")
    world.add_member(world.acme, frank, "member")
    world.set_spending_limit(world.acme, world.eve, 20 * DOLLAR)
    spend(world, world.acme, world.carole, 3 * DOLLAR)
    set_aside(world, world.acme, world.carole, 50 * CENT)
    spend(world, world.acme, world.eve, 1)  # a millionth of a dollar is not lost
    spend(world, world.acme, world.dave, 2 * DOLLAR)
    spend(world, world.acme, frank, 4 * DOLLAR)
    spend(world, world.acme, frank, 1 * DOLLAR, month=PREVIOUS)
    spend(world, world.acme, world.carole, 7 * DOLLAR, month=PREVIOUS)
    spend(world, world.globex, world.gina, 9 * DOLLAR)
    world.execute(
        world.acme,
        "DELETE FROM memberships WHERE organization_id = %s AND user_id = %s",
        world.acme,
        frank.id,
    )
    person = world.people[who]

    assert (
        get(world, person, ME)
        == {
            "alice": mine(0, 0, 10, 10),
            "bob": mine(0, 0, 10, 10),
            "carole": mine(3, 0.5, 10, 6.5),
            "eve": mine(0.000001, 0, 20, 19.999999),
            "dave": mine(2, 0, 2, 0),
        }[who]
    )

    response = world.client_as(person, world.acme).get(OVERVIEW)
    if who not in ("alice", "bob"):
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
        event = world.audit(world.acme)[-1]
        assert (event["actor_user_id"], event["action"], event["outcome"]) == (
            person.id,
            "permission.denied",
            "denied",
        )
        assert event["details"] == {"permission": "spending:manage"}
        return

    def line(key: str, role: str, spent: float, limit: float | None = None) -> dict[str, Any]:
        particular = {"limit_usd": limit, "particular": key == "eve"}
        return {
            "user_id": str(world.people[key].id),
            "name": world.people[key].name,
            "role": role,
            "spent_usd": spent,
            "limit": None if limit is None else particular,
        }

    assert response.status_code == 200, response.text
    assert response.json() == {
        "limits": {"organization_limit_usd": 50, "member_limit_usd": 10, "guest_limit_usd": 2},
        "organization_cap_usd": 1_000_000,
        "current": {
            "month": CURRENT.isoformat(),
            "total_usd": 9.500001,  # what is set aside included
            "people": [
                line("alice", "owner", 0, 10),
                line("bob", "admin", 0, 10),
                line("carole", "member", 3.5, 10),
                line("dave", "guest", 2, 2),
                line("eve", "member", 0.000001, 20),
            ],
            "departed_usd": 4,
        },
        "previous": {
            "month": PREVIOUS.isoformat(),
            "total_usd": 8,
            "people": [
                line("alice", "owner", 0),
                line("bob", "admin", 0),
                line("carole", "member", 7),
                line("dave", "guest", 0),
                line("eve", "member", 0),
            ],
            "departed_usd": 1,
        },
    }


def test_two_organizations_two_accounts(world: World) -> None:
    """AC-17 (FR-20): Eve, at her limit in Acme, is also a Guest of Globex: her account there is
    whole, and neither organization shows anything of the other."""
    world.add_member(world.globex, world.eve, "guest")
    set_aside(world, world.acme, world.eve, 10 * DOLLAR)
    spend(world, world.globex, world.eve, 1 * DOLLAR)

    assert get(world, world.eve, ME) == mine(0, 10, 10, 0)
    assert get(world, world.eve, ME, world.globex) == mine(1, 0, 2, 1)

    globex = get(world, world.gina, OVERVIEW, world.globex)["current"]
    assert [(p["name"], p["spent_usd"]) for p in globex["people"]] == [
        (world.eve.name, 1),
        (world.gina.name, 0),
    ]
    assert (globex["total_usd"], globex["departed_usd"]) == (1, 0)
    assert get(world, world.alice, OVERVIEW)["current"]["total_usd"] == 10
    # The account of another organization answers like one that does not exist.
    for path in (ME, OVERVIEW):
        answers = [world.client_as(world.gina, org).get(path) for org in (world.acme, uuid.uuid4())]
        assert [a.status_code for a in answers] == [404, 404]
        assert answers[0].content == answers[1].content


def test_expired_reservation_is_shown_as_spent(world: World) -> None:
    """Plan « Données » (FR-15): past its time, a reservation that was never settled is money
    spent, in the view as in the account; one of the month before is not in this month's."""
    set_aside(world, world.acme, world.eve, 2 * DOLLAR)
    set_aside(world, world.acme, world.eve, 3 * DOLLAR, lifetime=timedelta(hours=1))
    set_aside(world, world.acme, world.eve, 4 * DOLLAR, month=PREVIOUS)
    seen = [get(world, world.eve, ME)]
    world.clock.advance(seconds=spending.CALL_LIFETIME.total_seconds())
    seen.append(get(world, world.eve, ME))
    assert seen == [mine(0, 5, 10, 5), mine(2, 3, 10, 5)]


def test_lowest_of_my_limit_and_the_cap_is_shown(world: World) -> None:
    """FR-5: the operator lowered the cap of an organization under the limit of a person: that is
    their limit. The cap of the whole platform and the limit of the organization are not told
    (FR-17, FR-20)."""
    world.set_spending_limits(world.acme, organization=6 * DOLLAR)
    spend(world, world.acme, world.eve, 5 * DOLLAR)
    capped = {"organization_monthly_cap_usd": 4}
    assert get(world, world.eve, ME, **capped) == mine(5, 0, 4, 0)
    assert get(world, world.dave, ME, **capped) == mine(0, 0, 2, 2)
    assert get(world, world.eve, ME, platform_monthly_cap_usd=1) == mine(5, 0, 10, 5)

    overview = get(world, world.alice, OVERVIEW, **capped)
    assert overview["organization_cap_usd"] == 4
    assert overview["limits"]["organization_limit_usd"] == 6  # as it was set
    limits = {p["name"]: p["limit"]["limit_usd"] for p in overview["current"]["people"]}
    assert limits[world.eve.name] == 4 and limits[world.dave.name] == 2
