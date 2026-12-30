"""What the browser copilot sends back to Forge (spec 040, FR-20; AC-10, constitution XI)."""

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.agents.test_choice_reader import recorded
from tests.agents.test_choice_rules import facts
from tests.api.analyst import CLAUDE
from tests.api.choices import CATALOG, FAST, ranked
from tests.api.test_forge_actions import rows
from tests.copilot import allow, linked_browser
from tests.factories import KnowledgeBase, World
from tests.fakes.models import FakeModels


def choose(browser: TestClient, *bases: KnowledgeBase, **body: Any) -> httpx.Response:
    body = {"question": "Lance les relances", **body}
    return browser.post(
        "/api/copilot/choice", json=body | {"knowledge_base_ids": [str(kb.id) for kb in bases]}
    )


def browser_of(world: World, models: FakeModels, **found: Any) -> TestClient:
    return linked_browser(
        world,
        world.carole,
        world.acme,
        models=models,
        catalog=CATALOG,
        settings={"missions_enabled": True},
    )


def reading(**found: Any) -> FakeModels:
    return FakeModels(
        by_model={FAST: lambda messages: recorded(facts(**found).model_dump())}, usage=(1_000, 100)
    )


@pytest.mark.parametrize(
    ("found", "with_page", "forge"),
    [
        ({"action": "launch"}, True, "launch"),
        ({"action": "open_screen", "screen": "members"}, False, "open_screen"),
        ({"deliverables": 2}, False, "mission"),
        ({"deliverables": 2}, True, None),  # about the page: answered here
        ({}, False, None),
    ],
)
def test_an_action_goes_to_forge(
    kb_world: World, found: dict[str, Any], with_page: bool, forge: str | None
) -> None:
    """AC-10: said by its kind, without what would be found there, and nothing is done."""
    world = kb_world
    ranked(world)
    allow(world, world.acme)
    world.workflow(world.carole, [world.contrats], name="Relances")
    browser, before = browser_of(world, reading(**found)), rows(world)
    response = choose(browser, world.contrats, with_page=with_page)
    assert (response.status_code, response.json()) == (200, {"forge": forge})
    assert rows(world) == before
    [event] = [e for e in world.audit(world.acme) if e["action"] == "agent.mode_chosen"]
    assert (event["details"]["copilot"], event["details"]["cost_micros"]) == (True, 140)
    assert event["details"].get("asked_action") == (forge if "action" in found else None)


def test_the_link_opens_no_action_of_forge(kb_world: World) -> None:
    ranked(kb_world)
    allow(kb_world, kb_world.acme)
    browser = browser_of(kb_world, reading())
    for method, path in (("GET", ""), ("POST", "/answers"), ("POST", "/actions")):
        refused = browser.request(method, f"/api/forge{path}", json={})
        assert refused.status_code == 401
    assert browser.post("/api/choices", json={"message": "Lance"}).status_code == 401


def test_the_question_is_read_with_the_rights_of_the_link(kb_world: World) -> None:
    """The copilot off, a base out of reach, a confidential page: refused, or answered without
    asking a model that may not receive it."""
    world = kb_world
    ranked(world, confidential=(CLAUDE,))
    models = reading(action="launch")
    browser = browser_of(world, models)
    allow(world, world.acme, "off")
    assert choose(browser).json()["code"] == "copilot_off"
    allow(world, world.acme)
    hidden = world.kb("Secrets", world.acme, members={world.alice: "owner"})
    assert choose(browser, hidden).status_code == 404
    assert models.calls == []
    assert choose(browser, with_page=True, confidential_page=True).json() == {"forge": None}
    assert models.calls == []
    assert choose(browser).json() == {"forge": "launch"}
