"""An organization whose deletion is asked answers nothing to anybody (spec 030, FR-4, FR-10;
AC-3, AC-8). Every route of the application is tried: a new one is covered without a change."""

from datetime import datetime
from typing import Any

import pytest

from app.core import authz
from tests.copilot import add_link, allow, as_browser, challenge_of
from tests.factories import Person, World
from tests.route_requests import api_routes, concrete_path, opened_by_a_link, sample_request

DELETION = "/api/organization/deletion"

# Written by hand: what a member of a suspended organization may still ask in it.
STILL_OPEN = {"leave_organization", "cancel_organization_deletion"}
# These read no active organization: they belong to a person, and some need a right in at least one
# organization that is not about to be deleted (`test_a_suspended_organization_gives_no_right`).
PERSONAL = ("/api/drive/", "/api/copilot/links")


def schedule(world: World, by: Person | None = None) -> datetime:
    """Ask for the deletion of Acme, as an Owner does: the date it is erased."""
    owner = world.client_as(by or world.alice, world.acme)
    name = owner.get("/api/organization").json()["name"]
    answer = owner.post(DELETION, json={"name": name})
    assert answer.status_code == 200, answer.text
    return datetime.fromisoformat(answer.json()["due_at"])


def of_an_organization(route: Any) -> bool:
    def permissions(dependant: Any) -> set[str]:
        own = authz.declared_permission(dependant.call)
        below = [permissions(d) for d in dependant.dependencies]
        return set().union({own} if own else set(), *below)

    asked = permissions(route.dependant) & set(authz.ORGANIZATION_PERMISSIONS)
    return bool(asked) and not route.path.startswith(PERSONAL)


@pytest.mark.parametrize("who", ["alice", "bob", "carole", "dave"])
def test_every_organization_route_is_refused(world: World, who: str) -> None:
    due_at = schedule(world)
    person = world.people[who]
    session = world.client_as(person, world.acme)
    browser = as_browser(world.client_as(person, world.acme), add_link(world, person))
    refused = {
        "code": "organization_suspended",
        "message": "This organization is about to be deleted.",
        "deletion_due_at": due_at.isoformat().replace("+00:00", "Z"),
    }
    routes = [r for r in api_routes() if of_an_organization(r)]
    tried, wrong = 0, {}
    for route in routes:
        if route.name in STILL_OPEN:
            continue
        client = browser if opened_by_a_link(route) else session
        for method in sorted(route.methods - {"HEAD"}):
            tried += 1
            answer = client.request(method, concrete_path(route.path), **sample_request(route, {}))
            if (answer.status_code, answer.content and answer.json()) != (409, refused):
                wrong[f"{method} {route.path}"] = (answer.status_code, answer.text)
    assert wrong == {}
    assert tried > 100 and {r.name for r in routes} >= STILL_OPEN
    assert [r for r in routes if opened_by_a_link(r)]


def test_from_its_date_on_it_does_not_exist(world: World) -> None:
    """The erasure has not begun: the answer is that of an organization that never was."""
    schedule(world)
    world.clock.advance(days=14)
    world.renew_sessions()
    never = world.client_as(world.alice, world.globex).get("/api/organization")
    assert (never.status_code, never.json()["code"]) == (404, "organization_not_found")
    alice = world.client_as(world.alice, world.acme)
    for answer in (
        alice.get("/api/organization"),
        alice.get("/api/organization/members"),
        alice.delete(DELETION),
        alice.post("/api/organization/leave"),
    ):
        assert (answer.status_code, answer.json()) == (404, never.json())
    assert alice.get("/api/organizations").json() == []


def test_strangers_learn_nothing(world: World) -> None:
    gina = world.client_as(world.gina, world.acme)
    before = gina.get("/api/organization")
    schedule(world)
    after = gina.get("/api/organization")
    assert after.status_code == 404
    assert (after.status_code, after.json()) == (before.status_code, before.json())
    assert gina.delete(DELETION).json() == before.json()


def test_a_suspended_organization_gives_no_right(drive_world: World) -> None:
    """A right held in Acme alone opens nothing personal any more (FR-4)."""
    world = drive_world
    allow(world, world.acme)
    carole = world.client_as(world.carole)
    link = {"name": "Chrome", "challenge": challenge_of()}
    assert carole.post("/api/drive/authorizations").status_code == 204
    assert carole.post("/api/copilot/links", json=link).status_code < 300
    schedule(world)
    assert carole.post("/api/drive/authorizations").status_code == 403
    assert carole.post("/api/copilot/links", json=link).status_code == 403
