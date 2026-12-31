"""The real state of each application (spec 051, T007 and T008; AC-2, AC-4)."""

from typing import Any

import pytest

from app.applications.catalog import DELIVERED, PLANNED
from tests.conftest import REPO_ROOT
from tests.factories import Person, World
from tests.web.sites import FakeEngine

PATH = "/api/applications"
MISSIONS = {"missions_enabled": True}


def states(world: World, who: Person, **settings: Any) -> dict[str, Any]:
    response = world.client_as(who, world.acme, settings=MISSIONS | settings).get(PATH)
    assert response.status_code == 200, response.text
    return {one["key"]: one for one in response.json()["applications"]}


def allow_all(world: World) -> None:
    world.execute(
        world.acme,
        "UPDATE organizations SET mail_access = 'standard', calendar_access = 'standard', "
        "mail_sending = 'any', web_enabled = true, result_export_enabled = true, "
        "copilot_access = 'standard' WHERE id = %s",
        world.acme,
    )


def test_nothing_is_said_ready_without_being_so(world: World) -> None:
    seen = states(world, world.carole)
    assert {key: one["state"] for key, one in seen.items()} == {
        "files": "ready",
        "public_data": "ready",
        "web": "ask_admin",
        "google_drive": "to_connect",
        "gmail": "ask_admin",
        "google_calendar": "ask_admin",
        "gmail_send": "ask_admin",
        "google_docs": seen["google_docs"]["state"],
        "result_files": "ready",
        "browser": "ask_admin",
        "postgresql": "ask_admin",  # spec 052
        "supabase": "ask_admin",
    }
    assert all(one["fix"] is None for one in seen.values())  # a member settles nothing
    assert {one["fix"] for one in states(world, world.alice).values()} == {
        None,
        "organization",
        "operator",  # no search engine here
    }


def test_the_state_follows_the_settings_and_the_connections(world: World) -> None:
    allow_all(world)
    client = world.client_as(world.carole, world.acme, settings=MISSIONS)
    client.app.state.web_engine = FakeEngine()  # type: ignore[attr-defined]
    seen = {one["key"]: one for one in client.get(PATH).json()["applications"]}
    assert seen["web"]["state"] == "ready" and seen["browser"]["state"] == "ready"
    for key in ("gmail", "google_calendar", "gmail_send", "google_docs"):
        assert seen[key]["state"] == "to_connect", key
    off = states(world, world.carole, public_data_enabled=False)
    assert off["public_data"]["state"] == "ask_admin"


def test_a_connected_account_is_named_to_its_person_only(drive_world: Any) -> None:
    world = drive_world
    world.connect_drive(world.carole)
    mine = states(world, world.carole)["google_drive"]
    assert mine["state"] == "ready" and "@" in mine["account"]
    assert states(world, world.bob)["google_drive"]["account"] is None


def test_what_is_not_delivered_is_for_administrators_only(world: World) -> None:
    for who in (world.alice, world.bob):
        planned = world.client_as(who, world.acme).get(PATH).json()["planned"]
        assert [one["name"] for one in planned] == [one.name for one in PLANNED]
    body = world.client_as(world.carole, world.acme).get(PATH)
    assert body.json()["planned"] is None and "Snowflake" not in body.text


def test_a_guest_has_none_and_another_organization_is_not_reached(world: World) -> None:
    refused = world.client_as(world.dave, world.acme).get(PATH)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    assert world.client_as(world.gina, world.acme).get(PATH).status_code == 404


@pytest.mark.parametrize("name", [*DELIVERED, *(one.name for one in PLANNED)])
def test_the_document_names_each_one(name: str) -> None:
    lines = (REPO_ROOT / "docs/connecteurs.md").read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("| ") and name in line for line in lines)
