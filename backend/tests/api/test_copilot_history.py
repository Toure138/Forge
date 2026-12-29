"""What stays of a conversation of the browser copilot, and how Forge goes on with it (spec 042,
plan P3 and P7; FR-13, FR-23; AC-6, AC-15)."""

from typing import Any

import httpx

from tests.api.analyst import allow as allow_models
from tests.api.test_conversations import sse_events
from tests.api.test_rag_agent import CLAUDE, PASSAGE, follow_up, messages_of
from tests.copilot import QUESTION, allow, ask, cites_all, linked_browser, page
from tests.factories import Person, World
from tests.fakes.models import FakeModels

LOCAL = "ollama:local-test"


def fake() -> FakeModels:
    return FakeModels(default=cites_all)


def asked(world: World, person: Person, *args: Any, **more: Any) -> tuple[str, str]:
    """A question of `person`, answered: the ids of its conversation and of its answer."""
    browser = linked_browser(world, person, world.acme, models=fake())
    return ids(ask(browser, *args, **more))


def ids(response: httpx.Response) -> tuple[str, str]:
    assert response.status_code == 200, response.text
    events = dict(sse_events(response.text))
    assert "error" not in events, events
    return events["metadata"]["thread_id"], events["final"]["message_id"]


def reopened(world: World, person: Person, thread: str) -> Any:
    response = world.client_as(person, world.acme).get(f"/api/conversations/{thread}")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_page_alone_is_not_kept(kb_world: World) -> None:
    """AC-15: the question, the answer and the site; the source of the page says it is not kept;
    without a base, Forge cannot go on (`page_only`)."""
    world = kb_world
    allow(world, world.acme)
    thread, message = asked(world, world.eve, page())

    view = reopened(world, world.eve, thread)
    [exchange] = view["exchanges"]
    assert (exchange["question"], exchange["page_site"]) == (QUESTION, "guide.example.com")
    answer = exchange["answer"]
    assert (answer["text"], answer["page_sources"], answer["citations"]) == (
        "Le plafond est de 800 euros [1].",
        [1],
        [],
    )
    assert view["continuation"] == {"possible": False, "reason": "page_only"}
    stored = "".join(row["raw"] for row in messages_of(world, world.eve, thread))
    assert "Guide des achats" not in stored and "sans devis" not in stored

    eve = world.client_as(world.eve, world.acme, models=fake())
    source = eve.get(f"/api/conversations/{thread}/messages/{message}/citations/1")
    assert (source.status_code, source.json()["code"]) == (404, "citation_not_found")
    refused = follow_up(eve, thread)
    assert (refused.status_code, refused.json()["code"]) == (409, "no_readable_knowledge_base")


def test_with_bases_it_goes_on_in_forge(kb_world: World) -> None:
    """FR-13: Forge goes on with the bases alone; what writes the search reads
    the earlier question, never the answer that may hold a text of the page."""
    world = kb_world
    allow(world, world.acme)
    world.indexed_document(world.contrats, [PASSAGE])
    first_model = FakeModels(default=lambda messages: f"Quetzal : {cites_all(messages)}")
    browser = linked_browser(world, world.eve, world.acme, models=first_model)
    thread, _ = ids(ask(browser, page(), bases=[world.contrats]))

    assert reopened(world, world.eve, thread)["continuation"] == {"possible": True, "reason": None}
    models = fake()
    eve = world.client_as(world.eve, world.acme, models=models)
    answered = follow_up(eve, thread)
    assert answered.status_code == 200, answered.text
    search, answer = (str(call) for call in models.received)
    assert QUESTION in search and "Quetzal" not in search
    assert PASSAGE in answer and "shared_page" not in answer
    first, second = reopened(world, world.eve, thread)["exchanges"]
    assert (first["answer"]["page_sources"], second["answer"]["page_sources"]) == ([1], [])
    assert (first["page_site"], second["page_site"]) == ("guide.example.com", None)
    assert [c["n"] for c in first["answer"]["citations"]] == [2]


def test_a_confidential_page_marks_the_conversation(kb_world: World) -> None:
    """AC-6: once a page was confidential, only the models allowed for it answer: in the copilot
    for a standard page, and in Forge for the bases, even standard."""
    world = kb_world
    allow(world, world.acme)
    allow_models(world, LOCAL, CLAUDE, confidential=[LOCAL])
    world.indexed_document(world.contrats, [PASSAGE])
    marked, _ = asked(world, world.eve, page(level="confidential"), bases=[world.contrats])
    plain, _ = asked(world, world.eve, page(), bases=[world.contrats])

    allow_models(world, LOCAL, CLAUDE, confidential=[CLAUDE])  # the local one is not any more
    models = fake()
    eve = world.client_as(world.eve, world.acme, models=models)
    browser = linked_browser(world, world.eve, world.acme, models=models)
    for refused in (follow_up(eve, marked), ask(browser, page(), thread_id=marked)):
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "conversation_model_not_confidential"
    assert models.calls == []
    assert reopened(world, world.eve, marked)["continuation"]["possible"] is False
    assert follow_up(eve, plain).status_code == 200


def test_only_its_author_sees_it(kb_world: World) -> None:
    world = kb_world
    allow(world, world.acme)
    thread, _ = asked(world, world.eve, page())
    for person in (world.alice, world.bob, world.carole):
        client = world.client_as(person, world.acme)
        assert client.get(f"/api/conversations/{thread}").status_code == 404
        browser = linked_browser(world, person, world.acme, models=fake())
        assert ask(browser, page(), thread_id=thread).status_code == 404
