"""Memory of the RAG conversations (spec 004, phase 9; plan « Conversations et mémoire »; FR-61,
FR-62, AC-44, AC-62).

The memory of a RAG conversation is `conversation_messages`: per exchange, the question (`user`)
and the displayed, verified answer (`assistant`) with its outcome, its citations as references
only (`{n, chunk_id, document_id, knowledge_base_id, address}`) and its partial access. It never
holds a passage text nor a document name: they are read again, with the rights of the moment, when
a citation is opened (T051). The tests read the table raw (every column of every row as JSON).

T051: opening a citation (`GET /api/conversations/{id}/messages/{message_id}/citations/{n}`, FR-49,
FR-63): only a reference of an answer of the user's own conversation, checked again at each
opening: `available` (text, document name and address read now), `document_deleted` or
`access_removed` (without any text). Another user's conversation, an unknown message or number:
the answer of something that does not exist.

T052: `assistant` keeps its memory in the database (`AsyncPostgresSaver`, a dedicated connection per
run, closed even when the run is cancelled): the conversations of both agents survive a restart.

Fixture `kb_world`: « Contrats » (Acme, standard: Carole owner, Eve reader), « RH » (Acme,
confidential: Alice owner), « Ventes » (Globex: Gina owner).
"""

import asyncio
import json
import threading
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.agents import checkpoints
from app.agents.rag.prompts import UNANSWERED_ANSWER
from tests.api.test_conversations import act_as, conversations_of, snapshot
from tests.api.test_model_usage_log import HangingModel
from tests.api.test_rag_agent import (
    CLAUDE,
    CLAUDE_REF,
    QUESTION,
    cited,
    conversation_bases,
    ids_of,
    messages_of,
    rag_run,
    received_text,
    remove_member,
    stored_passage,
    stream_until_disconnect,
)
from tests.conftest import client_for, create_test_app, settings_for_tests
from tests.factories import Block, World
from tests.fakes.models import FakeModels

SECRET_TEXTS = ("Clause Quetzalcoatl de résiliation anticipée", "Pénalité Quetzalcoatl de retard")
SECRET_NAME = "Contrat-Tlaloc.pdf"
HEADING = "Article 12 Sortie"


def reference(citation: dict[str, Any]) -> dict[str, Any]:
    """What the memory keeps of a citation of the API: everything but the names of its document and
    of its base, its Drive path, whether it is an attached file and where that file comes from, read
    again at each opening."""
    left_out = ("document_name", "knowledge_base_name", "drive_path", "attachment", "origin")
    return {key: value for key, value in citation.items() if key not in left_out}


def test_rag_memory_has_no_passage_text(kb_world: World) -> None:
    """FR-62 (AC-62, AC-44, memory side): after a RAG answer citing two passages, the stored
    memory holds the question, the displayed answer, its outcome and the references of its two
    citations (the same as the API's, minus the names), and, read raw, no
    passage text and no document name anywhere; the same for an answer without citation."""
    world = kb_world
    document = world.indexed_document(
        world.contrats,
        [Block(text, heading_path=(HEADING,), page=3) for text in SECRET_TEXTS],
        name=SECRET_NAME,
    )
    first, second = document.chunks
    draft = f"Résiliation anticipée [{second.hex[:8]}] et retard [{first.hex[:8]}]."
    models = FakeModels(by_model={CLAUDE: [draft, "Sans aucune source."]})
    eve = world.client_as(world.eve, world.acme, models=models)

    response = rag_run(eve, [world.contrats])
    unsourced = rag_run(eve, [world.contrats], "Et la durée ?")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["output"] == "Résiliation anticipée [1] et retard [2]."
    question, answer = messages_of(world, world.eve, body["thread_id"])
    assert {key: question[key] for key in ("seq", "role", "content", "outcome", "citations")} == {
        "seq": 0,
        "role": "user",
        "content": QUESTION,
        "outcome": None,
        "citations": [],
    }
    assert question["partial_access"] is None
    assert {key: answer[key] for key in ("seq", "role", "content", "outcome")} == {
        "seq": 1,
        "role": "assistant",
        "content": body["output"],
        "outcome": "answered",
    }
    assert answer["citations"] == [reference(c) for c in body["rag"]["citations"]]
    assert [c["chunk_id"] for c in answer["citations"]] == [str(second), str(first)]
    assert answer["citations"][0]["address"]["heading_path"] == [HEADING]
    assert answer["partial_access"] is None
    assert str(answer["id"]) == body["rag"]["message_id"]
    for row in (question, answer):
        assert (row["organization_id"], row["user_id"]) == (world.acme, world.eve.id)

    assert unsourced.status_code == 200, unsourced.text
    rows = messages_of(world, world.eve, body["thread_id"]) + messages_of(
        world, world.eve, unsourced.json()["thread_id"]
    )
    assert [row["outcome"] for row in rows] == [None, "answered", None, "no_source"]
    assert rows[3]["content"] == "" and rows[3]["citations"] == []
    raw = "\n".join(row["raw"] for row in rows)
    for secret in (*SECRET_TEXTS, "Quetzalcoatl", SECRET_NAME, "Tlaloc"):
        assert secret not in raw


def test_second_message_gets_history_and_fresh_passages_only(kb_world: World) -> None:
    """AC-62 (FR-62): a RAG conversation of two messages; when the second is handled, the fake
    model receives the first question and its answer (without its citation marker), and only the
    passages of the second search (`RAG_TOP_K` = 1: the first passage is no longer given); the
    stored memory holds no passage text."""
    world = kb_world
    first_text, second_text = (
        "Le préavis Quetzalcoatl est de trois mois.",
        "La durée Tlaloc est de deux ans.",
    )
    document = world.indexed_document(world.contrats, [first_text, second_text])
    first, second = document.chunks
    asked = "Quelle est la durée Tlaloc ?"  # already clear on its own: rewritten unchanged
    models = FakeModels(
        by_model={
            CLAUDE: [f"Trois mois [{first.hex[:8]}].", asked, f"Deux ans [{second.hex[:8]}]."]
        }
    )
    eve = world.client_as(world.eve, world.acme, models=models, settings={"rag_top_k": 1})

    one = rag_run(eve, [world.contrats], "Quel est le préavis Quetzalcoatl ?")
    two = rag_run(eve, None, asked, thread_id=one.json()["thread_id"])

    assert one.status_code == 200 and two.status_code == 200, two.text
    assert two.json()["output"] == "Deux ans [1]."
    assert [c["chunk_id"] for c in two.json()["rag"]["citations"]] == [str(second)]
    rewriting, given = models.received[1:]  # spec 008: the rewriting sees no passage either
    assert first_text not in "\n".join(str(message.content) for message in rewriting)
    assert [message.type for message in given] == ["system", "human", "ai", "human"]
    assert (given[1].content, given[2].content) == (
        "Quel est le préavis Quetzalcoatl ?",
        "Trois mois.",
    )
    assert second_text in str(given[3].content)
    assert first_text not in "\n".join(str(message.content) for message in given)
    rows = messages_of(world, world.eve, one.json()["thread_id"])
    assert [(row["seq"], row["role"]) for row in rows] == [
        (0, "user"),
        (1, "assistant"),
        (2, "user"),
        (3, "assistant"),
    ]
    raw = "\n".join(row["raw"] for row in rows)
    assert first_text not in raw and second_text not in raw and "Contrat" not in raw


def test_history_keeps_the_last_turns_with_a_fixed_text_for_unanswered(kb_world: World) -> None:
    """Plan « Conversations et mémoire »: the model receives the last `RAG_HISTORY_TURNS` turns
    only (here 2 of 3), oldest first; an answer without a verifiable source (`no_source`) is sent
    back as a fixed text, never as an empty answer."""
    world = kb_world
    document = world.indexed_document(world.contrats, ["Le préavis est de trois mois."])
    cite = f"[{document.chunks[0].hex[:8]}]"
    models = FakeModels(
        by_model={
            CLAUDE: [
                f"Un {cite}.",
                *("Question 2 ?", "Deux sans source."),  # each next question rewritten first
                *("Question 3 ?", f"Trois {cite}."),
                *("Question 4 ?", f"Quatre {cite}."),
            ]
        }
    )
    eve = world.client_as(world.eve, world.acme, models=models, settings={"rag_history_turns": 2})

    thread_id = rag_run(eve, [world.contrats], "Question 1 ?").json()["thread_id"]
    for n in (2, 3, 4):
        response = rag_run(eve, None, f"Question {n} ?", thread_id=thread_id)
        assert response.status_code == 200, response.text

    history = [(m.type, m.content) for m in models.received[6][1:-1]]
    assert history == [
        ("human", "Question 2 ?"),
        ("ai", UNANSWERED_ANSWER),
        ("human", "Question 3 ?"),
        ("ai", "Trois."),
    ]
    assert messages_of(world, world.eve, thread_id)[3]["content"] == ""


# --- T051: opening a citation ---

CONVERSATION_NOT_FOUND = {"code": "conversation_not_found", "message": "Conversation not found."}
CITATION_NOT_FOUND = {"code": "citation_not_found", "message": "Citation not found."}


def open_citation(
    client: TestClient, conversation_id: Any, message_id: Any, n: Any
) -> httpx.Response:
    return client.get(f"/api/conversations/{conversation_id}/messages/{message_id}/citations/{n}")


def answered(response: httpx.Response) -> tuple[str, str, list[dict[str, Any]]]:
    """(conversation id, answer's message id, citations) of a RAG `invoke` that answered."""
    assert response.status_code == 200, response.text
    body = response.json()
    return body["thread_id"], body["rag"]["message_id"], body["rag"]["citations"]


def test_deleted_document_citation_and_memory(kb_world: World) -> None:
    """AC-44 (FR-62, FR-63): Carole's answer cites D and E of « Contrats »; opened, the citation
    of D shows its text, name and address. Carole deletes D: the citation now says
    `document_deleted`, without any text; the one of E is still available; the stored memory holds
    no text of D; at the next message, the fake model receives no text of D, nor the past answer
    that cites it (spec 014, FR-13), which is still stored; a direct search and a new conversation
    of Carole give nothing of D."""
    world = kb_world
    d_text, e_text = "Préavis Quetzalcoatl de trois mois.", "Préavis Tlaloc de deux mois."
    d = world.indexed_document(
        world.contrats, [Block(d_text, heading_path=(HEADING,), page=2)], name=SECRET_NAME
    )
    e = world.indexed_document(world.contrats, [e_text], name="E.pdf")
    draft = f"Trois mois [{d.chunks[0].hex[:8]}], deux mois [{e.chunks[0].hex[:8]}]."
    models = FakeModels(by_model={CLAUDE: [draft, "Et ensuite ?", "Rien.", "Rien."]})
    carole = world.client_as(world.carole, world.acme, models=models)
    thread_id, message_id, citations = answered(rag_run(carole, [world.contrats]))
    assert [c["document_id"] for c in citations] == [str(d.id), str(e.id)]
    stored = stored_passage(world, d.chunks[0])

    before = open_citation(carole, thread_id, message_id, 1)

    assert before.status_code == 200, before.text
    opened = before.json()
    assert (opened["status"], opened["citation"]) == ("available", citations[0] | {"text": d_text})
    assert d_text == stored["text"]
    assert citations[0]["document_name"] == SECRET_NAME
    assert citations[0]["address"]["heading_path"] == [HEADING]

    deleted = carole.delete(f"/api/knowledge-bases/{world.contrats.id}/documents/{d.id}")
    assert deleted.status_code == 204, deleted.text
    after = open_citation(carole, thread_id, message_id, 1)
    other = open_citation(carole, thread_id, message_id, 2)

    assert after.status_code == 200, after.text
    assert after.json() == {"status": "document_deleted", "citation": None, "preview": None}
    for secret in ("Quetzalcoatl", SECRET_NAME, HEADING):
        assert secret not in after.text
    opened = other.json()
    assert (opened["status"], opened["citation"]) == ("available", citations[1] | {"text": e_text})
    rows = messages_of(world, world.carole, thread_id)
    assert rows[1]["content"] == "Trois mois [1], deux mois [2]."
    assert "Quetzalcoatl" not in "\n".join(row["raw"] for row in rows)

    follow = rag_run(carole, None, "Et ensuite ?", thread_id=thread_id)
    assert follow.status_code == 200, follow.text
    for turn in (-2, -1):  # the rewriting of the question (spec 008), then the answer
        assert "Quetzalcoatl" not in received_text(models, turn)
    assert "Trois mois, deux mois." not in received_text(models)  # it cites a deleted document
    assert messages_of(world, world.carole, thread_id)[1]["content"] == rows[1]["content"]
    searched = carole.post(
        "/api/knowledge-bases/search",
        json={"query": d_text, "knowledge_base_ids": ids_of([world.contrats])},
    )
    assert searched.status_code == 200, searched.text
    assert str(d.id) not in searched.text and "Quetzalcoatl" not in searched.text
    fresh = rag_run(carole, [world.contrats], "Quel préavis de trois mois ?")
    assert fresh.status_code == 200, fresh.text
    assert "Quetzalcoatl" not in received_text(models)
    assert d.chunks[0].hex[:8] not in received_text(models)
    assert e.chunks[0].hex[:8] in received_text(models)


def test_old_citation_after_access_lost(kb_world: World) -> None:
    """AC-58 (FR-49): Eve's past answer cites « Contrats »; Carole takes her out of the base; Eve
    opens the citation: `access_removed`, without any text, name nor address, and nothing is
    audited (a Member of the organization: only an Owner or Admin gets the audited refusal of
    FR-13, decision (a) of 2026-12-09). Her access is checked before the passage: a document
    deleted afterwards tells her nothing more about a base she can no longer read."""
    world = kb_world
    document = world.indexed_document(
        world.contrats, ["Préavis Quetzalcoatl de trois mois."], name=SECRET_NAME
    )
    models = FakeModels(by_model={CLAUDE: [cited(document.chunks[0], "Trois mois")]})
    eve = world.client_as(world.eve, world.acme, models=models)
    thread_id, message_id, _ = answered(rag_run(eve, [world.contrats]))
    assert open_citation(eve, thread_id, message_id, 1).json()["status"] == "available"

    remove_member(world, world.contrats, world.eve)
    before = world.audit(world.acme)
    lost = open_citation(eve, thread_id, message_id, 1)

    assert lost.status_code == 200, lost.text
    assert lost.json() == {"status": "access_removed", "citation": None, "preview": None}
    assert world.audit(world.acme) == before
    for secret in ("Quetzalcoatl", SECRET_NAME, "page"):
        assert secret not in lost.text

    deleted = world.client_as(world.carole, world.acme).delete(
        f"/api/knowledge-bases/{world.contrats.id}/documents/{document.id}"
    )
    assert deleted.status_code == 204, deleted.text
    assert open_citation(eve, thread_id, message_id, 1).json() == {
        "status": "access_removed",
        "citation": None,
        "preview": None,
    }


def test_citation_of_other_user_conversation_is_not_found(kb_world: World) -> None:
    """FR-32, FR-49 (constitution XI): Carole (Member) and Bob (Admin, member of no base) use the
    ids of Eve's conversation and answer: the same answer as a conversation that does not exist,
    nothing of Eve's passage; the same for Eve herself with another organization active."""
    world = kb_world
    document = world.indexed_document(world.contrats, ["Préavis Quetzalcoatl de trois mois."])
    models = FakeModels(by_model={CLAUDE: [cited(document.chunks[0], "Trois mois")]})
    eve = world.client_as(world.eve, world.acme, models=models)
    thread_id, message_id, _ = answered(rag_run(eve, [world.contrats]))

    for person in (world.carole, world.bob):
        other = world.client_as(person, world.acme)

        foreign = open_citation(other, thread_id, message_id, 1)
        missing = open_citation(other, uuid.uuid4(), message_id, 1)

        assert foreign.status_code == 404, foreign.text
        assert foreign.json() == CONVERSATION_NOT_FOUND
        assert snapshot(foreign) == snapshot(missing)
        assert "Quetzalcoatl" not in foreign.text
    world.add_member(world.globex, world.eve, "member")
    elsewhere = world.client_as(world.eve, world.globex)
    assert open_citation(elsewhere, thread_id, message_id, 1).json() == CONVERSATION_NOT_FOUND
    assert open_citation(eve, thread_id, message_id, 1).json()["status"] == "available"


def test_unknown_citation_number_is_404(kb_world: World) -> None:
    """FR-49: in Eve's own conversation, a number its answer does not have, the id of her
    question (a message without citation), or an unknown message: 404 `citation_not_found`, all
    identical; a number that is not a positive integer is invalid (422)."""
    world = kb_world
    document = world.indexed_document(world.contrats, ["Préavis Quetzalcoatl de trois mois."])
    models = FakeModels(by_model={CLAUDE: [cited(document.chunks[0], "Trois mois")]})
    eve = world.client_as(world.eve, world.acme, models=models)
    thread_id, message_id, _ = answered(rag_run(eve, [world.contrats]))
    question_id = messages_of(world, world.eve, thread_id)[0]["id"]

    unknown = [
        open_citation(eve, thread_id, message_id, 2),
        open_citation(eve, thread_id, question_id, 1),
        open_citation(eve, thread_id, uuid.uuid4(), 1),
    ]

    for response in unknown:
        assert response.status_code == 404, response.text
        assert response.json() == CITATION_NOT_FOUND
        assert snapshot(response) == snapshot(unknown[0])
    for invalid in (0, -1, "un"):
        assert open_citation(eve, thread_id, message_id, invalid).status_code == 422
    assert open_citation(eve, thread_id, message_id, 1).status_code == 200


def test_citation_cannot_probe_unprovided_passage(kb_world: World) -> None:
    """FR-49 (plan « Ouvrir une citation »): a citation only ever opens the passage that was given
    to the user and cited in that answer. Eve cannot reach another passage of « Contrats », a
    passage of « RH » (not hers) nor a citation of another of her conversations through the ids
    she controls (path, query string): each attempt is a 404 or her own cited passage."""
    world = kb_world
    given = world.indexed_document(world.contrats, ["Préavis Quetzalcoatl de trois mois."])
    other = world.indexed_document(world.contrats, ["Pénalité Tlaloc de retard."])
    secret = world.indexed_document(world.rh, ["Salaire Zorglub confidentiel."])
    models = FakeModels(
        by_model={
            CLAUDE: [
                cited(given.chunks[0], "Trois mois"),
                f"Retard [{other.chunks[0].hex[:8]}].",
            ]
        }
    )
    eve = world.client_as(world.eve, world.acme, models=models, settings={"rag_top_k": 1})
    first_id, first_message, _ = answered(rag_run(eve, [world.contrats]))
    second_id, second_message, second = answered(
        rag_run(eve, [world.contrats], "Quelle pénalité Tlaloc ?")
    )
    assert [c["chunk_id"] for c in second] == [str(other.chunks[0])]

    crossed = open_citation(eve, first_id, second_message, 1)
    probes = [
        eve.get(
            f"/api/conversations/{first_id}/messages/{first_message}/citations/1",
            params={"chunk_id": str(chunk), "document_id": str(document.id)},
        )
        for document, chunk in ((other, other.chunks[0]), (secret, secret.chunks[0]))
    ]
    as_message = [
        open_citation(eve, first_id, chunk, 1) for chunk in (other.chunks[0], secret.chunks[0])
    ]

    assert (crossed.status_code, crossed.json()) == (404, CITATION_NOT_FOUND)
    for response in as_message:
        assert (response.status_code, response.json()) == (404, CITATION_NOT_FOUND)
    for response in probes:
        assert response.status_code == 200, response.text
        assert response.json()["citation"]["chunk_id"] == str(given.chunks[0])
        assert "Tlaloc" not in response.text and "Zorglub" not in response.text
    assert open_citation(eve, second_id, second_message, 1).json()["citation"]["text"] == (
        "Pénalité Tlaloc de retard."
    )


def test_guest_cannot_open_citation_of_someone_else(kb_world: World) -> None:
    """FR-31, spec 009 FR-15: a Guest may open the citations of their own answers only. Dave,
    even a Reader of the base, gets for Eve's citation the 404 of an unknown one."""
    world = kb_world
    document = world.indexed_document(world.contrats, ["Pénalité Tlaloc de retard."])
    world.add_kb_member(world.contrats, world.dave, "reader")
    models = FakeModels(by_model={CLAUDE: [cited(document.chunks[0], "Pénalité")]})
    eve = world.client_as(world.eve, world.acme, models=models)
    conversation_id, message_id, _ = answered(rag_run(eve, [world.contrats]))
    dave = world.client_as(world.dave, world.acme)

    theirs = open_citation(dave, conversation_id, message_id, 1)
    unknown = open_citation(dave, uuid.uuid4(), uuid.uuid4(), 1)

    assert open_citation(eve, conversation_id, message_id, 1).status_code == 200
    assert (theirs.status_code, theirs.json()["code"]) == (404, "conversation_not_found")
    assert snapshot(theirs) == snapshot(unknown)


# --- T052: `assistant` persisted by `AsyncPostgresSaver`, conversations survive a restart ---


def continue_run(client: TestClient, agent: str, thread_id: Any, message: str) -> httpx.Response:
    return client.post(
        f"/api/agents/{agent}/invoke", json={"message": message, "thread_id": str(thread_id)}
    )


@pytest.mark.parametrize("agent", ["rag", "assistant"])
def test_conversations_survive_restart(kb_world: World, agent: str) -> None:
    """AC-77 (FR-61): Carole starts a conversation (RAG on « Contrats », or `assistant`) on one
    instance of the application, which then stops; on a NEW instance (same database), she goes on
    with it: same conversation, same model, same bases, and the model receives the earlier turn.
    Bob, who tries to go on with it, gets the answer of a conversation that does not exist (spec
    001, AC-40 and AC-41), and no model is called for him."""
    world = kb_world
    document = world.indexed_document(
        world.contrats, ["Le préavis Quetzalcoatl est de trois mois."]
    )
    first_reply = cited(document.chunks[0], "Trois mois") if agent == "rag" else "Trois mois."
    bases = {"knowledge_base_ids": ids_of([world.contrats])} if agent == "rag" else {}
    with client_for(
        create_test_app(
            world.clock, world.fake_google, models=FakeModels(by_model={CLAUDE: [first_reply]})
        )
    ) as before:
        act_as(before, world.carole, world.acme)
        first = before.post(
            f"/api/agents/{agent}/invoke",
            json={"message": "Quel est le préavis Quetzalcoatl ?", **bases},
        )
        assert first.status_code == 200, first.text
    thread_id = first.json()["thread_id"]
    # `rag` rewrites the question first, with the earlier turn too (spec 008).
    later = FakeModels(
        by_model={CLAUDE: ["Et la durée ?", "Rien."] if agent == "rag" else ["Rien."]}
    )
    after = world.client_as(world.carole, world.acme, models=later)

    response = continue_run(after, agent, thread_id, "Et la durée ?")

    assert response.status_code == 200, response.text
    assert (response.json()["thread_id"], response.json()["model"]) == (thread_id, CLAUDE_REF)
    given = "\n".join(str(message.content) for message in later.received[-1])
    assert "Quel est le préavis Quetzalcoatl ?" in given and "Trois mois" in given
    [conversation] = conversations_of(world, world.acme, world.carole)
    assert (str(conversation["id"]), conversation["agent_name"], conversation["model_id"]) == (
        thread_id,
        agent,
        CLAUDE,
    )
    if agent == "rag":
        assert conversation_bases(world, world.carole, thread_id) == {world.contrats.id}
    bob_models = FakeModels(default=["Jamais"])
    bob = world.client_as(world.bob, world.acme, models=bob_models)
    foreign = continue_run(bob, agent, thread_id, "Répète la conversation")
    missing = continue_run(bob, agent, uuid.uuid4(), "Répète la conversation")
    assert (foreign.status_code, foreign.json()) == (404, CONVERSATION_NOT_FOUND)
    assert snapshot(foreign) == snapshot(missing)
    assert "Quetzalcoatl" not in foreign.text
    assert bob_models.calls == []


class SpiedConnections:
    """Records every connection `conversation_checkpointer` opens (`checkpoints._connect`)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.opened: list[Any] = []
        original = checkpoints._connect

        async def spy(settings: Any) -> Any:
            connection = await original(settings)
            self.opened.append(connection)
            return connection

        monkeypatch.setattr(checkpoints, "_connect", spy)


def test_checkpoint_connection_closed_after_each_run(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan P17: each run of `assistant` opens ONE dedicated connection (outside the pool) for its
    checkpointer, closed once the run is over: answered (`invoke`, `stream`) or failed."""
    connections = SpiedConnections(monkeypatch)
    models = FakeModels(by_model={CLAUDE: ["Un.", "Deux."]})
    carole = world.client_as(world.carole, world.acme, models=models)
    failing = world.client_as(
        world.carole, world.acme, models=FakeModels(by_model={CLAUDE: ValueError("boom")})
    )

    answered = carole.post("/api/agents/assistant/invoke", json={"message": "Un ?"})
    streamed = carole.post("/api/agents/assistant/stream", json={"message": "Deux ?"})
    failed = failing.post("/api/agents/assistant/invoke", json={"message": "Trois ?"})

    assert answered.status_code == 200 and streamed.status_code == 200
    assert "event: done" in streamed.text
    assert failed.status_code == 500
    assert len(connections.opened) == 3
    assert all(connection.closed for connection in connections.opened)
    assert carole.app.state.engine.pool.checkedout() == 0  # type: ignore[attr-defined]


async def test_checkpoint_connection_closed_even_on_cancel(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan P17 (« fermée dans le `finally`, protégé de l'annulation »): Carole goes away while
    the model answers her streamed `assistant` question: the dedicated connection, open while the
    model runs, is closed once the stream is cancelled, and the run is journaled `interrupted`."""
    connections = SpiedConnections(monkeypatch)
    open_while_running: list[bool] = []

    class Hanging(HangingModel):
        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            open_while_running.extend(not c.closed for c in connections.opened)
            return super()._generate(*args, **kwargs)

    model = Hanging(
        model_id=CLAUDE,
        messages=iter([AIMessage(content="Trop tard")]),
        entered=threading.Event(),
        release=threading.Event(),
    )
    app = create_test_app(world.clock, world.fake_google, models=lambda _entry: model)
    body = json.dumps({"message": "Une longue question"}).encode()

    try:
        sent = await stream_until_disconnect(
            app, world, world.carole, "/api/agents/assistant/stream", body, model.entered
        )
    finally:
        model.release.set()

    assert sent[0]["status"] == 200
    assert open_while_running == [True]
    assert len(connections.opened) == 1 and connections.opened[0].closed
    runs = [e for e in world.audit(world.acme) if e["action"] == "agent.run"]
    assert runs[-1]["details"]["result"] == "interrupted"


async def test_connection_closes_after_the_write_going_on(world: World) -> None:
    """LangGraph does not wait for the last write of a run that was cut: closing the connection
    under it would stop the event loop on Windows, and the server with it (spec 013, T013)."""
    writing = asyncio.Event()

    async def write(saver: AsyncPostgresSaver) -> str:
        async with saver._cursor() as cursor:
            writing.set()
            await cursor.execute("SELECT pg_sleep(0.3), 'written' AS result")
            return str((await cursor.fetchone() or {})["result"])

    async with checkpoints.conversation_checkpointer(
        settings_for_tests(), world.acme, world.carole.id
    ) as saver:
        last = asyncio.create_task(write(saver))
        await writing.wait()

    assert await last == "written"
