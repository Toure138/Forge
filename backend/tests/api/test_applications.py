"""The real state of each application (spec 051, T007 and T008; AC-2, AC-4)."""

from typing import Any

import pytest

from app.applications.catalog import DELIVERED, PLANNED, PLUGGABLE, SIGN_INS
from app.tool_servers.network import check_url
from tests.api.test_tool_server_admin import ADMIN, SERVERS, browser
from tests.conftest import REPO_ROOT
from tests.factories import Person, World
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.resolver import FakeResolver
from tests.web.sites import FakeEngine

PATH = "/api/applications"
# They sign people in at the host of their server.
ITS_OWN_PUBLISHER = ("GitLab", "HubSpot", "Notion", "Jira et Confluence", "Linear", "Zapier")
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
    assert body.json()["planned"] is None and "Outlook" not in body.text


def allow_notion(client: Any) -> None:
    client.app.state.settings.mcp_allowed_hosts.append("mcp.notion.com")
    client.app.state.tool_servers.resolver = FakeResolver({"mcp.notion.com": ["8.8.8.8"]})


def keyed(client: Any) -> dict[str, Any]:
    return {one["name"]: one for one in client.get(PATH).json()["pluggable"]}


def test_what_takes_a_key_says_its_state(world: World) -> None:
    """Spec 055 (AC-1): from the hosts of the operator, then from the server that was added."""
    fake = FakeMcpServer()
    client = browser(world, world.alice, fake)
    seen = keyed(client)
    assert [one.name for one in PLUGGABLE] == list(seen)
    assert (seen["GitHub"]["state"], seen["GitHub"]["host"]) == (
        "discovered",
        "api.githubcopilot.com",
    )
    assert seen["Odoo"]["state"] is seen["Odoo"]["url"] is None and seen["Odoo"]["example"]

    allow_notion(client)
    assert keyed(client)["Notion"]["state"] == "verified"
    given = {"name": "Notion", "url": seen["Notion"]["url"], "level": "standard", "secret": "k"}
    added = client.post(SERVERS, json=given)
    assert added.status_code == 201, added.text
    assert not any(tool["open"] for tool in added.json()["tools"])
    assert keyed(client)["Notion"]["state"] == "connected"
    path = f"{SERVERS}/{added.json()['id']}"
    assert client.patch(path, json={"disabled": True}).status_code == 200
    assert keyed(client)["Notion"]["state"] == "disabled"


def test_what_takes_a_key_is_for_the_administrators_of_one_organization(world: World) -> None:
    """Spec 055 (AC-2)."""
    fake = FakeMcpServer()
    client = browser(world, world.alice, fake)
    allow_notion(client)
    url = next(one.url for one in PLUGGABLE if one.name == "Notion")
    given = {"name": "Notion", "url": url, "level": "standard", "secret": "k"}
    assert client.post(SERVERS, json=given).status_code == 201
    assert client.get(ADMIN).json()["servers"]
    other = browser(world, world.gina, fake, org=world.globex)
    assert keyed(other)["Notion"]["state"] == "discovered"
    member = browser(world, world.carole, fake).get(PATH)
    assert member.json()["pluggable"] is None and "notion.com" not in member.text


@pytest.mark.parametrize("one", PLUGGABLE, ids=lambda one: one.name)
def test_each_address_is_one_that_forge_accepts(one: Any) -> None:
    """Spec 055 (AC-6): of the publisher, or the shape of one."""
    address = one.url or one.example
    host = address.split("/")[2]
    assert str(check_url(address, [host])) == address
    for guide in (one.key_guide, one.app_guide):
        assert guide is None or guide.startswith("https://")
    if "person" in one.sign_ins:  # spec 056: where it sends a person was read too
        assert host in SIGN_INS or one.name in ITS_OWN_PUBLISHER


def test_a_guest_has_none_and_another_organization_is_not_reached(world: World) -> None:
    refused = world.client_as(world.dave, world.acme).get(PATH)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    assert world.client_as(world.gina, world.acme).get(PATH).status_code == 404


@pytest.mark.parametrize("name", [*DELIVERED, *(one.name for one in (*PLUGGABLE, *PLANNED))])
def test_the_document_names_each_one(name: str) -> None:
    lines = (REPO_ROOT / "docs/connecteurs.md").read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("| ") and name in line for line in lines)
