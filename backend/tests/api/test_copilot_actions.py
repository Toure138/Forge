"""The copilot proposes what to do on a page, and tells what was done (spec 043, plan P2, P6, P7;
AC-1, AC-2, AC-8, AC-10): the refusals in their order, before any model; the rights read again."""

import re
from collections.abc import Callable
from typing import Any

import pytest
from langchain_core.exceptions import ModelConnectionError
from langchain_core.messages import AIMessage, BaseMessage

from tests.agents.missions import called
from tests.api.analyst import allow as allow_models
from tests.api.spending import GEMINI, REACHED
from tests.api.test_conversations import conversations_of
from tests.api.test_copilot_ask import Meanwhile
from tests.api.test_members import remove
from tests.api.test_rag_agent import CLAUDE, last_run_entry, messages_of
from tests.api.test_search import SpyEmbedder
from tests.copilot import FORM_SITE, allow, allow_acting, form, linked_browser, propose
from tests.factories import World
from tests.fakes.models import FakeModels

SHEET = "Raison sociale : Pangolin. Référence du contrat : PGL-4471."
COUNTS = dict.fromkeys(
    ("filled", "chosen", "checked", "clicked", "confirmed", "refused", "uncertain"), 0
)


def filling(messages: list[BaseMessage]) -> AIMessage:
    """Fills the first field from the request, and the second from the first passage, if any."""
    ids = re.findall(r'<passage id="([0-9a-f]{8})"', str(messages[-1].content))
    actions = [{"element": 1, "do": "fill", "value": "Pangolin", "source": "request"}]
    if ids:
        actions.append({"element": 2, "do": "fill", "value": "PGL-4471", "source": ids[0]})
    return called("ProposeActions", actions=[*actions, {"element": 4, "do": "click"}], by_hand=[5])


def fake() -> FakeModels:
    return FakeModels(default=filling)


def test_a_proposal_with_its_origins(kb_world: World) -> None:
    """AC-2: nothing is written in the conversations; the run is journaled in numbers."""
    world = kb_world
    allow_acting(world, world.acme, FORM_SITE)
    world.indexed_document(world.contrats, [SHEET], name="Fiche.pdf")
    browser = linked_browser(world, world.eve, world.acme, may_act=True, models=fake())

    answer = propose(browser, bases=[world.contrats])

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert [(a["element"], a["kind"], a["value"], a["origin"]) for a in body["actions"]] == [
        (1, "fill", "Pangolin", "person"),
        (2, "fill", "PGL-4471", "document"),
        (4, "click", "", None),
    ]
    assert body["actions"][1]["source"] == {"document_name": "Fiche.pdf", "text": SHEET}
    assert (body["by_hand"], body["model"]["id"]) == ([5], CLAUDE)
    assert conversations_of(world, world.acme, world.eve) == []
    run = last_run_entry(world)
    assert (run["outcome"], run["target_id"]) == ("success", "hands")
    assert (run["details"]["proposed"], run["details"]["by_hand"]) == (3, 1)


@pytest.mark.parametrize(
    ("prepare", "shared", "bases", "code"),
    [
        ("nothing", {}, False, "copilot_off"),
        ("allowed", {}, False, "copilot_actions_off"),
        ("listed", {"site": "mail.hsbc.com"}, False, "copilot_site_forbidden"),
        ("listed", {"site": "autre.example.com"}, False, "copilot_site_not_listed"),
        ("listed", {"site": f"x.{FORM_SITE}"}, False, "copilot_site_not_listed"),
        ("listed", {"site": f"{FORM_SITE}:8443"}, False, "copilot_site_not_listed"),
        ("standard", {"level": "confidential"}, False, "copilot_confidential_off"),
        ("listed", {}, True, "copilot_actions_confidential"),
    ],
)
def test_refusals_before_any_model(
    kb_world: World, prepare: str, shared: Any, bases: bool, code: str
) -> None:
    """AC-1, AC-8: a site forbidden to the copilot stays so, even in the list."""
    world, models, embedder = kb_world, fake(), SpyEmbedder()
    if prepare == "allowed":
        allow(world, world.acme)
    elif prepare != "nothing":
        allow_acting(world, world.acme, FORM_SITE, "mail.hsbc.com")
        if prepare == "standard":
            allow(world, world.acme, "standard")
    # Alice may read the confidential base.
    browser = linked_browser(
        world, world.alice, world.acme, may_act=True, models=models, embedder=embedder
    )
    refused = propose(browser, {**form(), **shared}, bases=[world.rh] if bases else [])
    status = 409 if code == "copilot_actions_confidential" else 403
    assert (refused.status_code, refused.json()["code"]) == (status, code), refused.text
    assert (models.calls, models.built, embedder.queries) == ([], [], [])
    run = last_run_entry(world)
    assert (run["outcome"], run["details"]["reason"]) == ("denied", code)
    assert "example" not in str(run) and "hsbc" not in str(run)


def test_who_may_act(kb_world: World) -> None:
    """AC-10: a link of before cannot act, nor say that it did; a base out of reach does not
    exist."""
    world, models = kb_world, fake()
    allow_acting(world, world.acme, FORM_SITE)
    old = linked_browser(world, world.eve, world.acme, models=models)
    done = COUNTS | {"filled": 1, "ending": "done", "model_id": CLAUDE}
    for refused in (propose(old), old.post("/api/copilot/actions/done", json=done)):
        assert (refused.status_code, refused.json()["code"]) == (403, "copilot_link_cannot_act")
    new = linked_browser(world, world.eve, world.acme, may_act=True, models=models)
    assert propose(new, bases=[world.rh]).status_code == 404
    assert models.calls == []
    assert propose(new).status_code == 200


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("off", "copilot_off"),
        ("acts", "copilot_actions_off"),
        ("sites", "copilot_site_not_listed"),
        ("left", "permission_denied"),
        ("level", "copilot_actions_confidential"),
    ],
)
def test_what_changes_meanwhile_is_obeyed(kb_world: World, change: str, code: str) -> None:
    """AC-8: read again before the call, a base that has just become confidential included."""
    world, models = kb_world, fake()
    allow_acting(world, world.acme, FORM_SITE)
    world.indexed_document(world.contrats, [SHEET])
    org = world.acme
    changes: dict[str, Callable[[], Any]] = {
        "off": lambda: allow(world, org, "off"),
        "acts": lambda: world.execute(
            org, "UPDATE organizations SET copilot_acts = false WHERE id = %s", org
        ),
        "sites": lambda: world.execute(
            org, "DELETE FROM copilot_action_sites WHERE organization_id = %s", org
        ),
        "left": lambda: remove(world, world.bob, world.eve.id),
        "level": lambda: world.execute(
            org,
            "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
            world.contrats.id,
        ),
    }
    browser = linked_browser(
        world,
        world.eve,
        org,
        may_act=True,
        models=models,
        embedder=Meanwhile(changes[change]),
    )
    refused = propose(browser, bases=[world.contrats])
    assert refused.json()["code"] == code, refused.text
    assert models.calls == []
    assert last_run_entry(world)["details"]["result"] == "stopped"


def test_a_source_lost_while_the_model_answers(kb_world: World) -> None:
    """The text of a passage never comes to someone who can no longer read it."""
    world = kb_world
    allow_acting(world, world.acme, FORM_SITE)
    world.indexed_document(world.contrats, [SHEET])

    def losing(messages: list[BaseMessage]) -> AIMessage:
        world.execute(
            world.acme,
            "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
            world.contrats.id,
            world.eve.id,
        )
        return filling(messages)

    models = FakeModels(default=losing)
    browser = linked_browser(world, world.eve, world.acme, may_act=True, models=models)
    refused = propose(browser, bases=[world.contrats])
    assert (refused.status_code, refused.json()["code"]) == (409, "copilot_sources_changed")
    assert "PGL" not in refused.text


def test_a_proposal_that_cannot_be_used(kb_world: World) -> None:
    """Twice, then nothing; a provider that fails and a limit that is reached say so."""
    world = kb_world
    allow_acting(world, world.acme, FORM_SITE)
    wrong = called("ProposeActions", actions=[{"element": 5, "do": "fill", "value": "x"}])
    models = FakeModels(default=lambda _: wrong)
    browser = linked_browser(world, world.eve, world.acme, may_act=True, models=models)
    refused = propose(browser)
    assert (refused.status_code, refused.json()["code"]) == (502, "copilot_no_proposal")
    assert len(models.calls) == 2
    assert last_run_entry(world)["details"]["refused_proposal"] == "blocked_element"

    failing = FakeModels(by_model={CLAUDE: ModelConnectionError("panne")})
    browser = linked_browser(world, world.eve, world.acme, may_act=True, models=failing)
    assert propose(browser).json()["code"] == "model_unavailable"

    allow_models(world, GEMINI)
    world.set_spending_limits(world.acme, member=REACHED)
    browser = linked_browser(world, world.eve, world.acme, may_act=True, models=fake())
    assert propose(browser).json()["code"] == "spending_limit_reached"


def test_a_confidential_page_keeps_its_models(kb_world: World) -> None:
    world, models = kb_world, fake()
    allow_acting(world, world.acme, FORM_SITE)
    allow_models(world, CLAUDE, GEMINI, confidential=[GEMINI])
    browser = linked_browser(world, world.eve, world.acme, may_act=True, models=models)
    secret = form(level="confidential")
    assert propose(browser, secret, model_id=CLAUDE).json()["code"] == "model_not_confidential"
    assert propose(browser, secret, model_id=GEMINI).status_code == 200
    assert models.calls == [GEMINI]


@pytest.mark.parametrize(
    "wrong",
    [
        {"elements": []},
        {"elements": [{"n": n, "kind": "text", "label": "x"} for n in range(1, 152)]},
        {"elements": [{"n": 1, "kind": "text", "label": "x"}] * 2},
        {"elements": [{"n": 1, "kind": "password", "label": "x"}]},
        # What is already typed in a field has no place to be sent.
        {"elements": [{"n": 1, "kind": "text", "label": "x", "value": "secret"}]},
        {"elements": [{"n": 1, "kind": "choice", "label": "x", "options": ["x"] * 51}]},
        {"question": " "},
        {"url": "https://crm.example.com/compte?jeton=1"},
    ],
)
def test_what_is_sent_is_closed(kb_world: World, wrong: dict[str, Any]) -> None:
    allow_acting(kb_world, kb_world.acme, FORM_SITE)
    browser = linked_browser(kb_world, kb_world.eve, kb_world.acme, may_act=True)
    assert propose(browser, **wrong).status_code == 422


def test_what_was_done_is_told_in_numbers(kb_world: World) -> None:
    """FR-20, FR-21."""
    world = kb_world
    allow_acting(world, world.acme, FORM_SITE)
    browser = linked_browser(world, world.eve, world.acme, may_act=True)

    def end(**counts: Any) -> int:
        body = COUNTS | {"ending": "done", "model_id": CLAUDE} | counts
        return browser.post("/api/copilot/actions/done", json=body).status_code

    assert end(filled=6, clicked=1, confirmed=1) == 204
    [conversation] = conversations_of(world, world.acme, world.eve)
    [question, answer] = messages_of(world, world.eve, str(conversation["id"]))
    assert question["content"] == "Action sur une page"
    assert (answer["content"], answer["outcome"]) == (
        "6 champs remplis, 1 envoi confirmé",
        "acted",
    )
    eve = world.client_as(world.eve, world.acme)
    shown = eve.get(f"/api/conversations/{conversation['id']}")
    assert shown.status_code == 200, shown.text
    assert "6 champs remplis, 1 envoi confirmé" in shown.text

    # Nothing was done: only the audit says that it was declined.
    assert end(refused=1, ending="declined") == 204
    assert len(conversations_of(world, world.acme, world.eve)) == 1
    [first, second] = [e for e in world.audit(world.acme) if e["action"] == "copilot.acted"]
    assert (first["details"]["filled"], second["details"]["ending"]) == (6, "declined")
    for wrong in (
        {"filled": 11},
        {"confirmed": 1},
        {"filled": -1},
        {"site": FORM_SITE},
        {"filled": 6, "clicked": 6},
        {"model_id": "anthropic:unknown"},
    ):
        assert end(**wrong) == 422, wrong
