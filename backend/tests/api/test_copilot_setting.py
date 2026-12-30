"""What an organization allows of the browser copilot, and the sites it forbids (spec 042, FR-19 to
FR-22, FR-24; AC-5, AC-14)."""

import pytest

from app.services.copilot_sites import STARTING_SITES
from tests.copilot import allow_acting, linked_browser
from tests.factories import World

SETTING = "/api/organization/copilot"
SITES = "/api/organization/copilot/sites"
ACTIONS = "/api/organization/copilot/actions"  # spec 043


def test_setting_is_off_and_changed_by_managers(world: World) -> None:
    alice = world.client_as(world.alice, world.acme)
    bob = world.client_as(world.bob, world.acme)
    gina = world.client_as(world.gina, world.globex)
    assert alice.get("/api/organization").json()["copilot_access"] == "off"
    for wrong in ({"access": "on"}, {"access": "off", "other": 1}, {}):
        assert alice.put(SETTING, json=wrong).status_code == 422

    assert alice.put(SETTING, json={"access": "standard"}).json()["copilot_access"] == "standard"
    assert bob.put(SETTING, json={"access": "confidential"}).status_code == 200

    assert alice.get("/api/organization").json()["copilot_access"] == "confidential"
    assert gina.get("/api/organization").json()["copilot_access"] == "off"
    entries = [
        (e["actor_user_id"], e["details"])
        for e in world.audit(world.acme)
        if e["action"] == "organization.copilot_access_changed"
    ]
    assert entries == [
        (world.alice.id, {"before": "off", "after": "standard"}),
        (world.bob.id, {"before": "standard", "after": "confidential"}),
    ]
    assert not [
        e for e in world.audit(world.globex) if e["action"] == "organization.copilot_access_changed"
    ]


@pytest.mark.parametrize("who", ["carole", "dave"])
def test_only_managers(world: World, who: str) -> None:
    client = world.client_as(getattr(world, who), world.acme)
    for answer in (
        client.put(SETTING, json={"access": "standard"}),
        client.get(SITES),
        client.put(SITES, json={"sites": []}),
        client.get(ACTIONS),
        client.put(ACTIONS, json={"enabled": True, "sites": []}),
    ):
        assert (answer.status_code, answer.json()["code"]) == (403, "permission_denied")
    assert client.get("/api/organization").json()["copilot_access"] == "off"


def test_sites_are_kept_and_audited_by_counts(world: World) -> None:
    alice = world.client_as(world.alice, world.acme)
    first = alice.put(SITES, json={"sites": ["https://www.paie.example/x", "rh.example"]})
    assert first.json() == {"sites": ["paie.example", "rh.example"]}
    alice.put(SITES, json={"sites": ["rh.example", "juridique.example", "rh.example"]})
    alice.put(SITES, json={"sites": ["juridique.example", "rh.example"]})  # nothing changes

    assert alice.get(SITES).json() == {"sites": ["juridique.example", "rh.example"]}
    assert world.client_as(world.gina, world.globex).get(SITES).json() == {"sites": []}
    entries = [
        e["details"]
        for e in world.audit(world.acme)
        if e["action"] == "organization.copilot_sites_changed"
    ]
    assert entries == [{"added": 2, "removed": 0}, {"added": 1, "removed": 1}]
    wrong = alice.put(SITES, json={"sites": ["pas un site"]})
    assert wrong.status_code == 422


def test_setup(kb_world: World) -> None:
    """What the extension reads with its link: the setting, both lists, and only the bases that
    this person can read, in this organization."""
    world = kb_world
    alice = world.client_as(world.alice, world.acme)
    alice.put(SETTING, json={"access": "standard"})
    alice.put(SITES, json={"sites": ["paie.example"]})
    carole = linked_browser(world, world.carole, world.acme)

    setup = carole.get("/api/copilot/setup").json()

    assert setup["access"] == "standard"
    assert set(setup["forbidden_sites"]) == {*STARTING_SITES, "paie.example"}
    readable = world.client_as(world.carole, world.acme).get("/api/knowledge-bases").json()
    mine = {b["id"]: b["level"] == "confidential" for b in readable if b["my_role"] is not None}
    assert mine
    assert {b["id"]: b["confidential"] for b in setup["knowledge_bases"]} == mine
    elsewhere = linked_browser(world, world.carole, world.globex).get("/api/copilot/setup")
    assert (elsewhere.status_code, elsewhere.json()["code"]) == (404, "organization_not_found")
    dave = linked_browser(world, world.dave, world.acme).get("/api/copilot/setup")
    assert (dave.status_code, dave.json()["code"]) == (403, "permission_denied")


def test_acting_is_off_and_set_site_by_site(world: World) -> None:
    """Spec 043, AC-1, FR-21: apart from the copilot itself; a site for itself only, with its port;
    the audit has numbers."""
    alice = world.client_as(world.alice, world.acme)
    assert alice.get(ACTIONS).json() == {"enabled": False, "sites": []}
    typed = ["https://www.Compta.example/x?y", "erp.example:8443", "compta.example:443"]
    kept = {"enabled": True, "sites": ["compta.example", "erp.example:8443"]}
    assert alice.put(ACTIONS, json={"enabled": True, "sites": typed}).json() == kept
    assert alice.put(ACTIONS, json=kept).json() == kept  # nothing changes
    assert alice.get(ACTIONS).json() == kept
    alice.put(ACTIONS, json={"enabled": False, "sites": ["compta.example"]})
    for wrong in ({"enabled": True}, {"enabled": 1, "sites": []}, {**kept, "sites": ["non"]}):
        assert alice.put(ACTIONS, json=wrong).status_code == 422

    gina = world.client_as(world.gina, world.globex)
    assert gina.get(ACTIONS).json() == {"enabled": False, "sites": []}
    entries = [
        e["details"]
        for e in world.audit(world.acme)
        if e["action"] == "organization.copilot_actions_changed"
    ]
    assert entries == [
        {"before": False, "after": True, "added": 2, "removed": 0},
        {"before": True, "after": False, "added": 0, "removed": 1},
    ]


def test_setup_says_whether_this_browser_may_act(world: World) -> None:
    """Spec 043, AC-10: the setting, the role and the link, all three. A link of before is told
    apart: it must be confirmed again."""

    def told(**link: bool) -> tuple[bool, bool, list[str]]:
        setup = linked_browser(world, world.carole, world.acme, **link).get("/api/copilot/setup")
        body = setup.json()
        return body["may_act"], body["needs_new_link"], body["action_sites"]

    assert told(may_act=True) == (False, False, [])
    allow_acting(world, world.acme, "compta.example")
    assert told(may_act=True) == (True, False, ["compta.example"])
    assert told() == (False, True, ["compta.example"])
    alice = world.client_as(world.alice, world.acme)
    alice.put(SETTING, json={"access": "off"})
    assert told(may_act=True) == (False, False, [])
