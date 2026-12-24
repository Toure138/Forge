"""A message refused by a spending limit (spec 013, T010, T012 and T014; plan « Enveloppe
d'ouverture », « Refus et non-révélation »): the first call is paid in the transaction that opens
the run, last of all. A refusal leaves nothing but its entry in the usage log, says which limit is
reached and never an amount of the organization nor of the platform; an account that cannot be used
calls no model; what was set aside for nothing is given back.
"""

import asyncio
import json
import uuid
from typing import Any

import pytest
from langchain_core.messages import BaseMessage

from app.agents.assistant.graph import INSTRUCTIONS_BYTES
from tests.api.analyst import STAGES, Worker, rows
from tests.api.spending import (
    AGENT_ERROR,
    COST,
    GEMINI,
    LOCAL,
    OUTPUT,
    QUESTION,
    USAGE,
    Desk,
    unavailable_account,
)
from tests.api.test_conversations import CONVERSATION_NOT_FOUND
from tests.api.test_model_usage_log import WAIT_SECONDS
from tests.api.test_rag_agent import asgi_scope
from tests.api.test_rag_confidentiality import set_rules
from tests.api.test_search import SpyEmbedder
from tests.conftest import create_test_app
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.models import FakeModels, Reply

PASSAGE = "Le préavis est de trois mois."
# (agent, mode); of the Analyst, its preparation.
RAG_CASES = [("rag", "invoke"), ("rag", "stream"), ("configured", "stream")]
CASES = [*RAG_CASES, ("assistant", "invoke"), ("assistant", "stream"), ("analyst", "stream")]
LIMITS = ["person", "organization", "platform"]


@pytest.fixture
def desk(kb_world: World) -> Desk:
    kb_world.indexed_document(kb_world.contrats, [PASSAGE])
    return Desk(kb_world)


def talkative() -> FakeModels:
    """Answers any agent, the steps of the Analyst included."""
    worker = Worker()

    def answer(messages: list[BaseMessage]) -> Reply:
        return worker(messages) if str(messages[0].content) in STAGES else "Trois mois."

    return FakeModels(default=answer, usage=USAGE)


@pytest.mark.parametrize("limit", LIMITS)
@pytest.mark.parametrize(("agent", "mode"), CASES)
def test_reached_limit_refuses_before_anything(
    desk: Desk, agent: str, mode: str, limit: str
) -> None:
    """AC-7 (FR-9, FR-11, FR-20): each agent, each limit, for a new conversation and for the next
    message of another one: a JSON refusal with the limit, its renewal and whether a free model
    would do (never for the Analyst); no amount; no model called, no conversation created, nothing
    counted; the refusal is in the usage log. A plan of the Analyst that waited still waits."""
    world, models = desk.world, talkative()
    first = desk.ask(world.client_as(desk.person, world.acme, models=models), agent)
    assert first.status_code == 200 and "event: error" not in first.text, first.text
    (thread_id,) = desk.conversations()
    calls, used, kept = len(models.calls), desk.used, desk.reservations()
    settings = desk.reach(limit)
    eve = world.client_as(desk.person, world.acme, models=models, settings=settings)

    for more in ({}, {"thread_id": str(thread_id)}):
        refused = desk.ask(eve, agent, mode, "Mon secret zanzibar", **more)

        assert refused.status_code == 409, refused.text
        assert refused.headers["content-type"] == "application/json"
        assert refused.json() == desk.refusal(limit, free=agent != "analyst")
        entry = desk.last_run()
        assert (entry["outcome"], entry["actor_user_id"]) == ("denied", desk.person.id)
        details = entry["details"]
        assert (details["model_id"], details["mode"]) == (GEMINI, mode)
        assert (details["result"], details["reason"]) == ("refused", "spending_limit_reached")
        assert "zanzibar" not in str(entry)
    assert len(models.calls) == calls
    assert desk.conversations() == [thread_id]
    assert (desk.used, desk.reservations()) == (used, kept)
    statuses = [row["status"] for row in rows(world, "analyses", desk.person)]
    assert statuses == (["pending"] if agent == "analyst" else [])


@pytest.mark.parametrize("agent", ["rag", "configured"])
def test_free_model_is_offered_only_if_permitted(desk: Desk, agent: str) -> None:
    """FR-11: « a free model » is one of the platform that this person may use here: permitted by
    the organization and, on a confidential base, for confidential bases."""
    world = desk.world
    desk.reach("person")
    eve = world.client_as(desk.person, world.acme, models=talkative())
    assert desk.ask(eve, agent).json() == desk.refusal("person", free=True)

    set_rules(world, [GEMINI, LOCAL], [GEMINI])
    world.add_kb_member(world.rh, desk.person, "reader")
    desk.shared = world.agent(world.carole, [world.rh], shared_with=[desk.person])
    bases = [world.rh] if agent == "rag" else None
    assert desk.ask(eve, agent, bases=bases).json() == desk.refusal("person", free=False)


def test_free_model_must_suit_the_agent(desk: Desk) -> None:
    """FR-11: `assistant` needs tools; a local model without them is no way out."""
    world = desk.world
    desk.reach("person")
    eve = world.client_as(desk.person, world.acme, models=talkative())
    assert desk.ask(eve, "assistant").json() == desk.refusal("person", free=True)
    set_rules(world, [GEMINI, "ollama:local-notools"], [])
    assert desk.ask(eve, "assistant").json() == desk.refusal("person", free=False)


@pytest.mark.parametrize(("agent", "mode"), CASES)
def test_rights_come_before_the_budget(desk: Desk, agent: str, mode: str) -> None:
    """FR-21: an inaccessible conversation or agent answers the same, limit reached or not."""
    world = desk.world
    eve = world.client_as(desk.person, world.acme, models=talkative())
    unknown = {"thread_id": str(uuid.uuid4())}
    hidden = f"/api/configured-agents/{uuid.uuid4()}/stream"

    def answers() -> list[tuple[int, bytes]]:
        asked = [desk.ask(eve, agent, mode, **unknown), eve.post(hidden, json={"message": "?"})]
        return [(response.status_code, response.content) for response in asked]

    before = answers()
    desk.reach("person")
    assert answers() == before
    assert [status for status, _ in before] == [404, 404]
    assert json.loads(before[0][1]) == CONVERSATION_NOT_FOUND


@pytest.mark.parametrize(("agent", "mode"), CASES)
def test_unavailable_account_calls_no_model(
    desk: Desk, agent: str, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-15 (FR-10): the account cannot be used: a generic error, no model called, nothing created
    nor counted; it is not told as a limit reached."""
    world, models = desk.world, talkative()
    eve = world.client_as(desk.person, world.acme, models=models)
    with unavailable_account(world, monkeypatch):
        failed = desk.ask(eve, agent, mode)
    assert (failed.status_code, failed.json()) == (500, AGENT_ERROR)
    assert models.calls == [] and desk.conversations() == [] and desk.used == {}
    assert desk.ask(eve, agent, mode).status_code == 200
    assert desk.used == {desk.person.id: COST * (2 if agent == "analyst" else 1)}


@pytest.mark.parametrize(("agent", "mode"), RAG_CASES)
def test_unused_opening_is_given_back(kb_world: World, agent: str, mode: str) -> None:
    """Plan « Enveloppe d'ouverture »: no passage found, hence no answer to pay."""
    desk, models = Desk(kb_world), talkative()
    eve = kb_world.client_as(desk.person, kb_world.acme, models=models)
    response = desk.ask(eve, agent, mode)
    assert response.status_code == 200 and "no_documents" in response.text, response.text
    assert models.calls == []
    ((reserved, spent),) = desk.reservations()
    assert reserved > OUTPUT and spent == 0
    assert desk.used == {desk.person.id: 0}


@pytest.mark.parametrize("agent", ["rag", "configured", "assistant", "analyst"])
async def test_stream_that_never_starts_gives_its_opening_back(desk: Desk, agent: str) -> None:
    """FR-15: the person is gone before the first event: the stream is never read."""
    world, models = desk.world, talkative()
    app = create_test_app(world.clock, world.fake_google, models=models, embedder=world.embedder)
    body = json.dumps(desk.body(agent)).encode()
    during: list[dict[uuid.UUID, int]] = []

    messages = iter([{"type": "http.request", "body": body, "more_body": False}])

    async def receive() -> dict[str, Any]:
        for message in messages:
            return message
        await asyncio.Event().wait()
        raise AssertionError("never told anything else")

    async def send(message: dict[str, Any]) -> None:
        during.append(desk.used)
        raise OSError("gone")

    async with app.router.lifespan_context(app):
        with pytest.raises(BaseException):  # noqa: B017 - whatever the server would log
            scope = asgi_scope(world, desk.person, desk.path(agent, "stream"), body)
            await asyncio.wait_for(app(scope, receive, send), timeout=WAIT_SECONDS)
    assert during[0][desk.person.id] > OUTPUT
    assert models.calls == []
    assert desk.used == {desk.person.id: 0}


def test_conversation_that_cannot_be_created_counts_nothing(desk: Desk) -> None:
    """The conversation and its opening are one transaction: the agent is deleted while the
    question is embedded, so neither exists."""
    world = desk.world

    class Deletes(SpyEmbedder):
        def embed_query(self, text: str) -> list[float]:
            world.execute(world.acme, "DELETE FROM configured_agents WHERE id = %s", desk.shared.id)
            return super().embed_query(text)

    eve = world.client_as(desk.person, world.acme, models=talkative(), embedder=Deletes())
    gone = desk.ask(eve, "configured", message=QUESTION)
    assert (gone.status_code, gone.json()["code"]) == (404, "agent_not_found")
    assert desk.conversations() == [] and desk.used == {}


def test_long_conversation_reserves_its_whole_history(desk: Desk) -> None:
    """R6, FR-9: `assistant` reads its whole conversation again at each message. Past 50 steps, its
    last checkpoint holds only a part of it: what is set aside still covers all of it."""
    world, models = desk.world, talkative()
    eve = world.client_as(desk.person, world.acme, models=models)
    thread: dict[str, str] = {}
    texts = []
    for number in range(14):
        texts.append(f"Question {number} : " + "é" * 500)
        answered = desk.ask(eve, "assistant", "invoke", texts[-1], **thread)
        assert answered.status_code == 200, answered.text
        thread = {"thread_id": answered.json()["thread_id"]}
        texts.append("Trois mois.")
    set_context(world.conn, org=world.acme, user=desk.person.id)
    ((steps,),) = world.conn.execute(
        "SELECT max((metadata->>'step')::int) FROM checkpoints"
    ).fetchall()
    world.conn.commit()
    assert steps > 50

    amounts = [amount for amount, _ in desk.reservations()]  # the last one is the largest
    # What the last call was given: the texts, and the name on each past answer.
    history = sum(len(text.encode()) for text in texts[:-1]) + 13 * len("assistant")
    assert amounts[-1] == OUTPUT + 2_000 + INSTRUCTIONS_BYTES + history
    assert len(amounts) == len(models.calls) == 14  # each opening paid for its call

    # A limit that leaves enough for the message alone, not for the conversation.
    world.set_spending_limits(world.acme, member=sum(desk.used.values()) + amounts[0] + 1_000)
    refused = desk.ask(eve, "assistant", "invoke", "Et ?", **thread)
    assert (refused.status_code, refused.json()) == (409, desk.refusal("person"))
    assert desk.ask(eve, "assistant", "invoke", "Et ?").status_code == 200
