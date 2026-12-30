"""What an organization allows of the web (spec 037, FR-14 to FR-16, FR-18; AC-10, AC-11)."""

import pytest

from tests.factories import World

WEB = "/api/organization/web"
OFF = {"enabled": False, "only_listed": False, "sites": []}


def test_off_by_default_and_changed_by_managers(world: World) -> None:
    alice = world.client_as(world.alice, world.acme)
    bob = world.client_as(world.bob, world.acme)
    assert alice.get(WEB).json() == OFF | {"available": False}
    wanted = {
        "enabled": True,
        "only_listed": False,
        "sites": ["https://www.interdit.fr/x", "autre.fr", "interdit.fr"],
    }
    changed = bob.put(WEB, json=wanted)
    assert changed.json() == {
        "enabled": True,
        "only_listed": False,
        "sites": ["autre.fr", "interdit.fr"],
        "available": False,
    }
    alice.put(WEB, json={"enabled": True, "only_listed": True, "sites": ["interdit.fr"]})
    alice.put(WEB, json={"enabled": True, "only_listed": True, "sites": ["interdit.fr"]})
    assert alice.get(WEB).json()["only_listed"] is True
    assert world.client_as(world.gina, world.globex).get(WEB).json()["enabled"] is False
    entries = [
        (e["actor_user_id"], e["details"])
        for e in world.audit(world.acme)
        if e["action"] == "organization.web_changed"
    ]
    assert entries == [
        (world.bob.id, {"enabled": True, "only_listed": False, "added": 2, "removed": 0}),
        (world.alice.id, {"enabled": True, "only_listed": True, "added": 0, "removed": 1}),
    ]


@pytest.mark.parametrize(
    "wrong",
    [
        {},
        {"enabled": True},
        OFF | {"autre": 1},
        OFF | {"sites": ["pas un site"]},
        OFF | {"sites": [f"s{n}.fr" for n in range(201)]},
    ],
)
def test_what_is_refused(world: World, wrong: dict[str, object]) -> None:
    alice = world.client_as(world.alice, world.acme)
    assert alice.put(WEB, json=wrong).status_code == 422
    assert alice.get(WEB).json()["enabled"] is False


@pytest.mark.parametrize("who", ["carole", "dave"])
def test_only_managers(world: World, who: str) -> None:
    client = world.client_as(getattr(world, who), world.acme)
    for answer in (client.get(WEB), client.put(WEB, json=OFF | {"enabled": True})):
        assert (answer.status_code, answer.json()["code"]) == (403, "permission_denied")
    mine = client.get("/api/organization").json()["permissions"]
    assert ("web:use" in mine) is (who == "carole") and "web:manage" not in mine
