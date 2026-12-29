"""A question from the browser copilot (spec 042, plan P4; FR-8, FR-11, FR-13, FR-15, FR-17, FR-20,
FR-24): what is refused before any model, the model chosen, the answer, and what is told of it."""

import json
import threading
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage

from tests.api.analyst import allow as allow_models
from tests.api.spending import GEMINI, REACHED
from tests.api.test_conversations import conversations_of, sse_events
from tests.api.test_members import remove
from tests.api.test_model_usage_log import HangingModel
from tests.api.test_rag_agent import (
    CLAUDE,
    PASSAGE,
    last_run_entry,
    messages_of,
    start,
    stream_until_disconnect,
)
from tests.api.test_search import SpyEmbedder
from tests.conftest import create_test_app
from tests.copilot import add_link, allow, ask, cites_all, linked_browser, page
from tests.factories import World
from tests.fakes.models import FakeModels

LOCAL = "ollama:local-test"


def fake() -> FakeModels:
    return FakeModels(default=cites_all)


@pytest.mark.parametrize(
    ("setting", "shared", "code"),
    [
        ("off", page(), "copilot_off"),
        ("standard", page(level="confidential"), "copilot_confidential_off"),
        ("confidential", page(site="mail.hsbc.com"), "copilot_site_forbidden"),
        ("confidential", page(site="paie.example.org:8443"), "copilot_site_forbidden"),
    ],
)
def test_refusals_before_any_model(kb_world: World, setting: str, shared: Any, code: str) -> None:
    """AC-5, AC-14: nothing is embedded, called nor created; the audit says why, never the site."""
    world, models, embedder = kb_world, fake(), SpyEmbedder()
    allow(world, world.acme, setting)
    sites = world.client_as(world.bob, world.acme).put(
        "/api/organization/copilot/sites", json={"sites": ["example.org"]}
    )
    assert sites.status_code == 200, sites.text
    browser = linked_browser(world, world.eve, world.acme, models=models, embedder=embedder)

    refused = ask(browser, shared, bases=[world.contrats])

    assert (refused.status_code, refused.json()["code"]) == (403, code), refused.text
    assert (models.calls, models.built, embedder.queries) == ([], [], [])
    assert conversations_of(world, world.acme, world.eve) == []
    run = last_run_entry(world)
    assert (run["outcome"], run["details"]["reason"]) == ("denied", code)
    assert "hsbc" not in str(run) and "example" not in str(run)


def test_off_opens_nothing_else(kb_world: World) -> None:
    """AC-14: neither the models nor the passages of a conversation of before."""
    world = kb_world
    browser = linked_browser(world, world.eve, world.acme)
    citation = {"thread_id": str(world.acme), "message_id": str(world.acme), "n": 1}
    for path, body in (("models", {}), ("citation", citation)):
        refused = browser.post(f"/api/copilot/{path}", json=body)
        assert (refused.status_code, refused.json()["code"]) == (403, "copilot_off")
    assert browser.get("/api/copilot/setup").json()["access"] == "off"


def test_the_strictest_level_decides(kb_world: World) -> None:
    """AC-6: a confidential page, or a confidential base with a standard page, leaves only the
    models allowed for it; asked for another one, the run is refused and nothing is called."""
    world = kb_world
    allow(world, world.acme)
    allow_models(world, CLAUDE, LOCAL, confidential=[LOCAL])
    models = fake()
    browser = linked_browser(world, world.alice, world.acme, models=models)

    def offered(**scope: Any) -> list[str]:
        response = browser.post("/api/copilot/models", json=scope)
        assert response.status_code == 200, response.text
        return sorted(model["id"] for model in response.json()["models"])

    assert offered() == sorted([CLAUDE, LOCAL])
    assert offered(confidential_page=True) == [LOCAL]
    assert offered(knowledge_base_ids=[str(world.rh.id)]) == [LOCAL]

    secret, open_page = page(level="confidential"), page()
    for refused in (
        ask(browser, secret, model_id=CLAUDE),
        ask(browser, open_page, bases=[world.rh], model_id=CLAUDE),
    ):
        assert (refused.status_code, refused.json()["code"]) == (403, "model_not_confidential")
    assert models.calls == []
    assert ask(browser, secret, model_id=LOCAL).status_code == 200
    assert ask(browser, open_page, model_id=CLAUDE).status_code == 200
    assert models.calls == [LOCAL, CLAUDE]


def test_models_say_their_provider(kb_world: World) -> None:
    """FR-13: before anything leaves, the person sees who will receive it."""
    world = kb_world
    allow(world, world.acme)
    allow_models(world, CLAUDE, LOCAL)
    body = linked_browser(world, world.eve, world.acme).post("/api/copilot/models", json={}).json()
    assert body["default_model_id"] == CLAUDE
    assert {m["id"]: m["provider"] for m in body["models"]} == {
        CLAUDE: "anthropic",
        LOCAL: "ollama",
    }


def test_only_copilot_conversations_go_on(kb_world: World) -> None:
    """FR-17: a stolen link does not open the conversations of Forge, even of the same person."""
    world = kb_world
    allow(world, world.acme)
    document = world.indexed_document(world.contrats, [PASSAGE])
    models = fake()
    eve = world.client_as(world.eve, world.acme, models=models)
    thread = start(eve, [world.contrats])
    [_, answer] = messages_of(world, world.eve, thread)
    browser = linked_browser(world, world.eve, world.acme, models=models)
    called = len(models.calls)

    refused = ask(browser, page(), thread_id=thread)
    opened = browser.post(
        "/api/copilot/citation",
        json={"thread_id": thread, "message_id": str(answer["id"]), "n": 1},
    )

    for response in (refused, opened):
        assert (response.status_code, response.json()["code"]) == (404, "conversation_not_found")
        assert str(document.id) not in response.text
    assert len(models.calls) == called


def test_the_stream(kb_world: World) -> None:
    """AC-7: the page and a base cited, each with its number; the extract of the page only in the
    final event; the passage of the base opened, with its rights, and no image offered."""
    world = kb_world
    allow(world, world.acme)
    document = world.indexed_document(world.contrats, [PASSAGE], name="Contrat.pdf")
    browser = linked_browser(world, world.eve, world.acme, models=fake())

    response = ask(browser, page(), bases=[world.contrats])

    events = sse_events(response.text)
    names = [name for name, _ in events]
    assert names[0] == "metadata" and names[-2:] == ["final", "done"], names
    before_final = json.dumps([data for name, data in events if name != "final"])
    assert "sans devis" not in before_final and "Guide des achats" not in before_final
    final = dict(events)["final"]
    assert (final["text"], final["outcome"]) == ("Le plafond est de 800 euros [1] [2].", "answered")
    assert final["page_excerpts"] == [
        {"n": 1, "text": "Le plafond des achats sans devis est de 800 euros."}
    ]
    assert [(c["n"], c["document_name"]) for c in final["citations"]] == [(2, "Contrat.pdf")]

    where = {
        "thread_id": dict(events)["metadata"]["thread_id"],
        "message_id": final["message_id"],
    }
    opened = browser.post("/api/copilot/citation", json={**where, "n": 2})
    assert opened.status_code == 200, opened.text
    assert opened.json()["citation"]["text"] == PASSAGE
    assert opened.json()["citation"]["document_id"] == str(document.id)
    assert opened.json()["preview"] is None
    of_the_page = browser.post("/api/copilot/citation", json={**where, "n": 1})
    assert (of_the_page.status_code, of_the_page.json()["code"]) == (404, "citation_not_found")


def test_the_next_question(kb_world: World) -> None:
    """FR-10, FR-13: with another page, or with none on the bases of the conversation; without any
    page nor base, there is nothing to answer from."""
    world = kb_world
    allow(world, world.acme)
    world.indexed_document(world.contrats, [PASSAGE])
    browser = linked_browser(world, world.eve, world.acme, models=fake())

    def thread_of(response: httpx.Response) -> str:
        assert response.status_code == 200, response.text
        return str(dict(sse_events(response.text))["metadata"]["thread_id"])

    alone = thread_of(ask(browser, page()))
    assert thread_of(ask(browser, page(text="Autre page."), thread_id=alone)) == alone
    refused = ask(browser, None, thread_id=alone)
    assert (refused.status_code, refused.json()["code"]) == (409, "no_readable_knowledge_base")
    based = thread_of(ask(browser, page(), bases=[world.contrats]))
    answered = dict(sse_events(ask(browser, None, thread_id=based).text))["final"]
    assert (len(answered["citations"]), answered["page_excerpts"]) == (1, [])


def test_the_spending_limit_counts_the_page(kb_world: World) -> None:
    """AC-10 (FR-15): the same question fits in what is left, a long page does not; a refusal
    creates nothing."""
    world = kb_world
    allow(world, world.acme)
    allow_models(world, GEMINI)
    models = FakeModels(default=cites_all, usage=(1_000, 50))
    browser = linked_browser(world, world.eve, world.acme, models=models)
    world.set_spending_limits(world.acme, member=60_000)
    assert ask(browser, page()).status_code == 200

    refused = ask(browser, page(text="é" * 60_000))
    assert (refused.status_code, refused.json()["code"]) == (409, "spending_limit_reached")
    world.set_spending_limits(world.acme, member=REACHED)
    assert ask(browser, page()).json()["code"] == "spending_limit_reached"
    assert (len(models.calls), len(conversations_of(world, world.acme, world.eve))) == (1, 1)


async def test_a_stop_keeps_no_page(kb_world: World) -> None:
    """AC-10: the panel closed while the model answers: the run stops, nothing of the page stays."""
    world = kb_world
    allow(world, world.acme)
    model = HangingModel(
        model_id=CLAUDE,
        messages=iter([AIMessage(content="Trop tard")]),
        entered=threading.Event(),
        release=threading.Event(),
    )
    app = create_test_app(world.clock, world.fake_google, models=lambda _entry: model)
    body = json.dumps({"question": "Une question", "page": page()}).encode()
    link = (b"authorization", f"Bearer {add_link(world, world.eve)}".encode())
    try:
        await stream_until_disconnect(
            app, world, world.eve, "/api/copilot/ask", body, model.entered, link
        )
    finally:
        model.release.set()
    assert last_run_entry(world)["details"]["result"] == "interrupted"
    [conversation] = conversations_of(world, world.acme, world.eve)
    assert messages_of(world, world.eve, str(conversation["id"])) == []


class Meanwhile(SpyEmbedder):
    """Something happens while the question is prepared, before the model is called."""

    def __init__(self, happens: Callable[[], Any]) -> None:
        super().__init__()
        self.happens = happens

    def embed_query(self, text: str) -> list[float]:
        self.happens()
        return super().embed_query(text)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("off", "copilot_off"),
        ("standard", "copilot_confidential_off"),
        ("model", "conversation_model_not_confidential"),
        ("left", "permission_denied"),
    ],
)
def test_the_setting_is_read_again(kb_world: World, change: str, code: str) -> None:
    """FR-20: what changes between the refusals and the call of the model is obeyed."""
    world, models = kb_world, fake()
    allow(world, world.acme)
    allow_models(world, LOCAL, CLAUDE, confidential=[LOCAL])
    world.indexed_document(world.contrats, [PASSAGE])

    def happens() -> None:
        match change:
            case "model":
                allow_models(world, LOCAL, CLAUDE, confidential=[CLAUDE])
            case "left":
                assert remove(world, world.bob, world.eve.id).status_code == 204
            case setting:
                allow(world, world.acme, setting)

    browser = linked_browser(
        world, world.eve, world.acme, models=models, embedder=Meanwhile(happens)
    )
    events = dict(sse_events(ask(browser, page(level="confidential"), bases=[world.contrats]).text))
    assert events["error"]["code"] == code, events
    assert "final" not in events and models.calls == []
    assert last_run_entry(world)["details"]["result"] == "stopped"


def test_usage_says_copilot_and_page_only(kb_world: World) -> None:
    """FR-24: that the copilot was used, and whether a page came; nothing in a run of Forge."""
    world = kb_world
    allow(world, world.acme)
    world.indexed_document(world.contrats, [PASSAGE])
    models = fake()
    browser = linked_browser(world, world.eve, world.acme, models=models)
    seen = []
    for shared in (page(), None):
        assert ask(browser, shared, bases=[world.contrats]).status_code == 200
        entry = last_run_entry(world)
        seen.append((entry["details"]["copilot"], entry["details"]["page"]))
        assert "guide" not in str(entry).lower() and "plafond" not in str(entry)
    assert seen == [(True, True), (True, False)]
    start(world.client_as(world.eve, world.acme, models=models), [world.contrats])
    assert not {"copilot", "page"} & last_run_entry(world)["details"].keys()
