"""A stopped answer from the documents never serves for what follows (spec 025, T003; FR-29,
AC-16; plan « Contrat API »).

The server saves the exchange, then sends `final`: a person who stops between the two sees a stopped
answer that is saved all the same. The page therefore gives back, with each next question, the
`answer_id` that `metadata` announced; `history` leaves these exchanges out. An id gives no right:
it only shortens the memory of one's own conversation.
"""

import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.routes import agents as routes
from app.services import conversations
from tests.agents.bench import sent
from tests.api.analyst import events_of
from tests.api.spending import QUESTION, Desk
from tests.api.test_rag_agent import cited, messages_of
from tests.api.test_stopped_runs import NEXT, Discussion, ended, thread_of
from tests.conftest import RequestDbFactory
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.models import FakeModels

NOTICE = "Le délai de préavis est de trois mois."
AFTER = "Et la caution ?"
SECRET_QUESTION = "Question sur Tezcatlipoca"
DOCUMENT_AGENTS = pytest.mark.parametrize("agent", ["rag", "configured"])


@pytest.fixture
def desk(kb_world: World) -> Desk:
    return Desk(kb_world)


@pytest.fixture
def notice(desk: Desk) -> str:
    """An answer that cites the only document."""
    document = desk.world.indexed_document(desk.world.contrats, [NOTICE])
    return cited(document.chunks[0], NOTICE)


@DOCUMENT_AGENTS
def test_answer_id_is_announced_then_stored(desk: Desk, notice: str, agent: str) -> None:
    """The id told before the first word is the one of the stored answer, new for each answer;
    `assistant`, whose memory is elsewhere, has none."""
    eve = desk.world.client_as(
        desk.person, desk.world.acme, models=FakeModels(default=[notice] * 3)
    )

    first = dict(events_of(desk.ask(eve, agent)))
    thread_id = first["metadata"]["thread_id"]
    second = dict(events_of(desk.ask(eve, agent, message=NEXT, thread_id=thread_id)))

    announced = [events["metadata"]["answer_id"] for events in (first, second)]
    assert announced == [events["final"]["message_id"] for events in (first, second)]
    stored = messages_of(desk.world, desk.person, thread_id)
    assert announced == [str(row["id"]) for row in stored if row["role"] == "assistant"]
    assert len(set(announced)) == 2
    assistant = dict(events_of(desk.ask(eve, "assistant")))
    assert assistant["metadata"].keys() == {"thread_id", "model"}


@DOCUMENT_AGENTS
async def test_answer_stopped_while_it_is_saved_is_never_used(
    desk: Desk, notice: str, agent: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page is closed once the exchange is saved and before `final` leaves: neither the next
    question nor the one after gets that exchange back, though it is in the database."""
    chat = Discussion(desk, agent, notice)
    page, save = chat.page(SECRET_QUESTION), routes._append_exchange

    async def saved_then_stopped(*args: Any) -> uuid.UUID:
        await save(*args)
        page.closed.set()
        await page.over.wait()  # the run is cancelled here
        raise AssertionError("the run was not cancelled")

    async with chat.app.router.lifespan_context(chat.app):
        with monkeypatch.context() as patched:
            patched.setattr(routes, "_append_exchange", saved_then_stopped)
            await page.read()
        assert ended(page) == []
        stopped = dict(page.events)["metadata"]["answer_id"]
        rows = messages_of(desk.world, desk.person, thread_of(page))
        assert (rows[0]["role"], rows[0]["content"]) == ("user", SECRET_QUESTION)
        assert str(rows[1]["id"]) == stopped

        for message in (NEXT, AFTER):
            chat.more = {"thread_id": thread_of(page), "stopped_answer_ids": [stopped]}
            following = await chat.ask(message)
            assert ended(following) == ["final", "done"]

    # Its own question, then the one after with the next one alone in its history.
    assert chat.script.steps == ["answer", "answer", "contextualize", "answer"]
    received = [sent(messages) for messages in chat.models.received[1:]]
    assert all(SECRET_QUESTION not in text for text in received)
    assert [NEXT in text for text in received] == [True, True, True]


async def exchange(
    world: World, db: conversations.RequestDb, conversation_id: uuid.UUID, name: str
) -> uuid.UUID:
    return await conversations.append_exchange(
        db,
        conversation_id,
        question=f"Question {name}",
        answer=f"Réponse {name}.",
        outcome="answered",
        citations=[],
        partial_access=None,
        now=world.now,
    )


async def test_stopped_answers_do_not_take_the_place_of_turns(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """They are left out before the last turns are counted: earlier exchanges take their place."""
    world = kb_world
    async with request_db_factory() as db:
        await db.set_user(world.eve.id, world.eve.email)
        await db.set_organization(world.acme)
        conversation = await conversations.create(
            db, "rag", "ollama:local-test", world.now, knowledge_base_ids=[world.contrats.id]
        )
        ids = [await exchange(world, db, conversation, name) for name in "ABCDE"]

        async def turns(*stopped: uuid.UUID) -> str:
            pairs = await conversations.history(db, conversation, 2, stopped)
            for question, answer in pairs:
                assert question.removeprefix("Question ") == answer[len("Réponse ") : -1]
            return "".join(question[-1] for question, _ in pairs)

        assert await turns() == "DE"
        assert await turns(ids[3], ids[4]) == "BC"
        assert await turns(ids[2]) == "DE"
        assert await turns(ids[4], ids[4], ids[0]) == "CD"
        assert await turns(*ids) == ""


async def test_ids_of_others_change_nothing(
    desk: Desk, notice: str, request_db_factory: RequestDbFactory
) -> None:
    """The id of an answer of another conversation, person or organization, or an invented one: the
    answer and what the model receives are those of a question without any id, and nobody's memory
    changes. The query names the person itself, in addition to RLS."""
    world, models = desk.world, FakeModels(default=lambda messages: notice)
    world.indexed_document(world.ventes, ["Le préavis est de six mois."])
    eve = world.client_as(world.eve, world.acme, models=models)
    carole = world.client_as(world.carole, world.acme, models=models)
    gina = world.client_as(world.gina, world.globex, models=models)

    def asked(
        client: TestClient, kb: KnowledgeBase, message: str = QUESTION, **more: Any
    ) -> dict[str, Any]:
        if "thread_id" not in more:
            more["knowledge_base_ids"] = [str(kb.id)]
        body = {"message": message, **more}
        return dict(events_of(client.post("/api/agents/rag/stream", json=body)))

    def follow_up(ids: list[str] | None) -> tuple[Any, ...]:
        """All that comes of a second question of Eve, but the ids that the server makes."""
        thread_id = asked(eve, world.contrats)["metadata"]["thread_id"]
        before = len(models.received)
        more = {} if ids is None else {"stopped_answer_ids": ids}
        events = asked(eve, world.contrats, NEXT, thread_id=thread_id, **more)
        assert events["metadata"].pop("thread_id") == thread_id
        assert events["metadata"].pop("answer_id") == events["final"].pop("message_id")
        return events, [sent(messages) for messages in models.received[before:]]

    others: list[tuple[Person, Any, dict[str, Any]]] = [
        (world.eve, world.acme, asked(eve, world.contrats)),
        (world.carole, world.acme, asked(carole, world.contrats)),
        (world.gina, world.globex, asked(gina, world.ventes)),
    ]
    expected = follow_up(None)
    assert QUESTION in expected[1][0]  # the first question comes back

    foreign = [events["final"]["message_id"] for _, _, events in others] + [str(uuid.uuid4())]
    for answer_id in foreign:
        assert follow_up([answer_id]) == expected
    assert follow_up(foreign) == expected
    assert follow_up([]) == expected

    for client, kb, (_, _, events) in zip(
        (eve, carole, gina), (world.contrats, world.contrats, world.ventes), others, strict=True
    ):
        before = len(models.received)
        asked(client, kb, NEXT, thread_id=events["metadata"]["thread_id"])
        assert QUESTION in sent(models.received[before])

    thread_id = uuid.UUID(others[0][2]["metadata"]["thread_id"])
    async with request_db_factory() as db:
        await db.set_user(world.eve.id, world.eve.email)
        await db.set_organization(world.acme)
        assert len(await conversations.history(db, thread_id, 10)) == 2
        db.user_id = world.carole.id  # RLS still lets the rows of Eve through
        assert await conversations.history(db, thread_id, 10) == []


@pytest.mark.parametrize("agent", ["rag", "configured", "assistant"])
def test_more_than_fifty_ids_is_422(desk: Desk, notice: str, agent: str) -> None:
    """The bound is in the contract; the assistant accepts the field, which changes nothing."""
    models = FakeModels(default=lambda messages: notice)
    eve = desk.world.client_as(desk.person, desk.world.acme, models=models)
    ids = [str(uuid.uuid4()) for _ in range(51)]

    refused = desk.ask(eve, agent, stopped_answer_ids=ids)
    assert refused.status_code == 422 and models.calls == []
    assert desk.conversations() == []
    assert ("done", {}) in events_of(desk.ask(eve, agent, stopped_answer_ids=ids[:50]))


@DOCUMENT_AGENTS
def test_ids_are_not_logged(
    desk: Desk, notice: str, agent: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Neither in the audit log nor in a record of any logger at DEBUG, statements included."""
    models = FakeModels(default=lambda messages: notice)
    eve = desk.world.client_as(desk.person, desk.world.acme, models=models)
    first = dict(events_of(desk.ask(eve, agent)))
    ids = [first["metadata"]["answer_id"], str(uuid.uuid4())]
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")

    more = {"thread_id": first["metadata"]["thread_id"], "stopped_answer_ids": ids}
    followed = desk.ask(eve, agent, message=NEXT, **more)
    refused = desk.ask(eve, agent, **{**more, "stopped_answer_ids": ids * 26})

    assert ended_with(followed) == "done" and refused.status_code == 422
    assert QUESTION not in sent(models.received[-1])  # they were used
    logged = [caplog.handler.format(record) for record in caplog.records]
    assert any("conversation_messages" in line for line in logged)
    logged.append(str(desk.world.audit(desk.world.acme)))
    for answer_id in ids:
        for form in (answer_id, uuid.UUID(answer_id).hex):
            assert [line for line in logged if form in line] == []


def ended_with(response: Any) -> str:
    return events_of(response)[-1][0]
