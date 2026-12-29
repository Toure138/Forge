"""The sources of an answer taken from an attached file (spec 017, T013; FR-17, FR-18, FR-20; AC-9,
AC-12, AC-13)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.types.json import Jsonb

from tests.api.test_rag_agent import CLAUDE, messages_of, received_text
from tests.api.test_rag_attachments import ABOUT, HABIT, OFFER, events, short
from tests.attachment_helpers import attached
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.models import FakeModels

SECRET = "Zorglub"
SAID = "La remise est de mille deux cents."


class Answered:
    """Carole's conversation, on « Contrats » and a file, whose answer cites the file only."""

    def __init__(self, world: World) -> None:
        self.world = world
        world.indexed_document(world.contrats, [HABIT])
        client = world.client_as(world.carole, world.acme)
        base = [str(world.contrats.id)]
        self.thread, self.file = attached(
            world, client, OFFER, f"Offre {SECRET}.txt", knowledge_base_ids=base
        )
        self.path = f"/api/conversations/{self.thread}"
        said = f"{SAID.removesuffix('.')} {short(world, self.file)}."
        self.models = FakeModels(by_model={CLAUDE: [said, *["Rien."] * 4]})
        self.client = world.client_as(world.carole, world.acme, models=self.models)
        self.final = dict(events(self.client, self.thread, ABOUT))["final"]

    def open(self) -> dict[str, Any]:
        opened = self.client.get(f"{self.path}/messages/{self.final['message_id']}/citations/1")
        assert opened.status_code == 200, opened.text
        body: dict[str, Any] = opened.json()
        return body

    def answer(self) -> dict[str, Any]:
        view = self.client.get(self.path)
        assert view.status_code == 200, view.text
        shown: dict[str, Any] = view.json()["exchanges"][0]["answer"]
        return shown

    def delete_file(self) -> None:
        assert self.client.delete(f"{self.path}/attachments/{self.file}").status_code == 204


@pytest.fixture
def said(kb_world: World) -> Answered:
    return Answered(kb_world)


def test_open_and_download(said: Answered) -> None:
    """AC-9: the passage as it is now, « attached file » instead of a base; the original."""
    [source] = said.final["citations"]
    assert (source["attachment"], source["knowledge_base_id"]) == (True, None)
    opened = {"status": "available", "citation": source | {"text": OFFER}, "preview": None}
    assert said.open() == opened
    original = said.client.get(f"{said.path}/attachments/{source['document_id']}/original")
    assert original.status_code == 200 and OFFER.encode() in original.content
    # Reopened from the history: the same answer, with the same source.
    answer = said.answer()
    assert answer["text"] == said.final["text"]
    assert answer["citations"] == [source]


def test_reference_without_base_stored(said: Answered) -> None:
    """The memory keeps the reference, without a base nor any other key, text nor name."""
    [question, answer] = messages_of(said.world, said.world.carole, said.thread)
    [source] = said.final["citations"]
    [reference] = answer["citations"]
    assert set(reference) == {"n", "chunk_id", "document_id", "knowledge_base_id", "address"}
    assert reference["knowledge_base_id"] is None
    assert reference["document_id"] == source["document_id"] == str(said.file)
    raw = question["raw"].replace(ABOUT, "") + answer["raw"]
    assert SECRET not in raw


def test_deleted_file_shows_document_deleted(said: Answered) -> None:
    said.delete_file()
    assert said.open() == {"status": "document_deleted", "citation": None, "preview": None}


def test_deleted_file_hides_answer(said: Answered) -> None:
    """AC-13: read again, the answer is hidden; the next question does not give it to the model."""
    said.delete_file()
    assert said.answer() == {"status": "hidden"}
    said.client.post(
        "/api/agents/rag/invoke", json={"message": "Et ensuite ?", "thread_id": said.thread}
    )
    assert len(said.models.received) > 1
    for turn in range(1, len(said.models.received)):
        given = received_text(said.models, turn)
        assert "mille deux cents" not in given and SECRET not in given.replace(ABOUT, "")
    assert SAID.split()[0] in messages_of(said.world, said.world.carole, said.thread)[1]["content"]


def test_forged_reference_to_another_conversation(said: Answered) -> None:
    """AC-10: an answer of another conversation of Carole that would point to the file tells that
    it is gone, and is hidden when read again."""
    world = said.world
    client = world.client_as(
        world.carole, world.acme, models=FakeModels(by_model={CLAUDE: ["Rien."]})
    )
    other, _ = attached(world, client, "Autre fichier.", "other.txt")
    message = dict(events(client, other, ABOUT))["final"]["message_id"]
    [stored] = messages_of(world, world.carole, said.thread)[1]["citations"]
    set_context(world.conn, org=world.acme, user=world.carole.id)
    with pytest.raises(Exception, match="permission denied"):  # nobody rewrites an answer
        world.conn.execute(
            "UPDATE conversation_messages SET citations = %s WHERE id = %s",
            (Jsonb([stored]), message),
        )
    world.conn.rollback()
    set_context(world.conn, org=world.acme, user=world.carole.id)
    forged = uuid4()
    for role, seq, content, citations, outcome in (
        ("user", 2, "Q", [], None),
        ("assistant", 3, "Forged [1].", [stored], "answered"),
    ):
        world.conn.execute(
            "INSERT INTO conversation_messages (id, organization_id, conversation_id, user_id,"
            " seq, role, content, outcome, citations, created_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                forged if role == "assistant" else uuid4(),
                world.acme,
                UUID(other),
                world.carole.id,
                seq,
                role,
                content,
                outcome,
                Jsonb(citations),
                world.now,
            ),
        )
    world.conn.commit()
    path = f"/api/conversations/{other}"
    opened = client.get(f"{path}/messages/{forged}/citations/1")
    assert opened.json() == {"status": "document_deleted", "citation": None, "preview": None}
    assert client.get(path).json()["exchanges"][-1]["answer"] == {"status": "hidden"}
    assert SECRET not in opened.text
