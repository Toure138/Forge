"""The first file creates the conversation (spec 017, T007; FR-3, FR-19; AC-2, AC-6)."""

from datetime import timedelta
from uuid import UUID, uuid4

import httpx
import pytest

from tests.api.test_attachment_checks import headers
from tests.api.test_documents_upload import stored_files
from tests.api.test_model_rules import GEMINI
from tests.db.conftest import DEFAULT_MODEL_ID, set_context
from tests.factories import Person, World

RAG = "/api/agents/rag/attachments"
CONTENT = b"Private notes about the offer."
CLAUDE = "anthropic:claude-opus-5-5"


def set_rules(world: World, allowed: list[str], confidential: list[str]) -> None:
    world.execute(
        world.acme,
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s,"
        " confidential_model_ids = %s WHERE id = %s",
        allowed,
        allowed[0],
        confidential,
        world.acme,
    )


def attach(
    world: World, person: Person, path: str = RAG, level: str = "standard", **params: object
):
    return world.client_as(person, world.acme).post(
        path,
        params=params,
        content=CONTENT,
        headers=headers("notes.txt", len(CONTENT), level),
    )


def rows(world: World, person: Person) -> list[tuple[object, ...]]:
    set_context(world.conn, org=world.acme, user=person.id)
    found = world.conn.execute(
        "SELECT id, agent_name, configured_agent_id, model_id, title, unasked_until,"
        " last_message_at FROM conversations"
    ).fetchall()
    world.conn.commit()
    return found


def bases_of(world: World, person: Person, conversation: UUID) -> set[UUID]:
    set_context(world.conn, org=world.acme, user=person.id)
    found = world.conn.execute(
        "SELECT knowledge_base_id FROM conversation_knowledge_bases WHERE conversation_id = %s",
        (conversation,),
    ).fetchall()
    world.conn.commit()
    return {row[0] for row in found}


def refused(world: World, response: httpx.Response, status: int, code: str) -> None:
    """Nothing is kept of a refused file: no conversation, no document, no original."""
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert rows(world, world.carole) == []
    assert stored_files(world) == []


def test_rag_without_base(kb_world: World) -> None:
    """AC-2: the conversation exists, with its model, for 24 hours without a question; nothing is
    called nor set aside. With bases, they are recorded."""
    world = kb_world
    audit = world.audit(world.acme)
    added = attach(world, world.carole)
    assert added.status_code == 201, added.text
    conversation = added.json()["conversation"]
    assert conversation["model"]["id"] == DEFAULT_MODEL_ID
    thread = UUID(conversation["id"])
    assert rows(world, world.carole) == [
        (thread, "rag", None, DEFAULT_MODEL_ID, None, world.now + timedelta(hours=24), world.now)
    ]
    assert bases_of(world, world.carole, thread) == set()
    assert world.spending(world.acme) == {}
    assert world.audit(world.acme) == audit
    # It is the conversation the next file goes to.
    again = world.client_as(world.carole, world.acme).post(
        f"/api/conversations/{thread}/attachments",
        content=b"Other notes.",
        headers=headers("other.txt", 12),
    )
    assert again.status_code == 201, again.text

    based = attach(world, world.carole, knowledge_base_ids=[str(world.contrats.id)])
    assert based.status_code == 201, based.text
    created = UUID(based.json()["conversation"]["id"])
    assert created != thread
    assert bases_of(world, world.carole, created) == {world.contrats.id}


def test_rag_without_base_or_file_refused(kb_world: World) -> None:
    """FR-3: without a file, the first message still needs a base."""
    world = kb_world
    asked = world.client_as(world.carole, world.acme).post(
        "/api/agents/rag/invoke", json={"message": "Hello?"}
    )
    refused(world, asked, 422, "knowledge_bases_required")


def test_refused_file_creates_no_conversation(kb_world: World) -> None:
    world = kb_world
    client = world.client_as(world.carole, world.acme)
    mismatch = client.post(RAG, content=b"MZ program", headers=headers("offer.pdf", 10))
    refused(world, mismatch, 422, "file_type_mismatch")
    refused(world, attach(world, world.carole, level=""), 422, "attachment_level_required")
    unknown = attach(world, world.carole, knowledge_base_ids=[str(uuid4())])
    refused(world, unknown, 404, "knowledge_base_not_found")
    twice = attach(world, world.carole, knowledge_base_ids=[str(world.contrats.id)] * 2)
    refused(world, twice, 422, "knowledge_bases_required")
    refused(world, attach(world, world.carole, model_id="nope:model"), 403, "model_not_allowed")
    last = world.audit(world.acme)[-1]
    assert (last["action"], last["outcome"], last["target_id"]) == ("agent.run", "denied", "rag")
    assert last["details"]["reason"] == "model_not_allowed"
    assert "notes" not in str(last)


def test_configured_agent(kb_world: World) -> None:
    """The bases of the agent are recorded; none readable is no refusal, since there is a file."""
    world = kb_world
    readable = world.agent(world.alice, [world.contrats, world.rh], shared_with=[world.carole])
    added = attach(world, world.carole, f"/api/configured-agents/{readable.id}/attachments")
    assert added.status_code == 201, added.text
    thread = UUID(added.json()["conversation"]["id"])
    assert bases_of(world, world.carole, thread) == {world.contrats.id, world.rh.id}
    assert [row[:3] for row in rows(world, world.carole)] == [(thread, "configured", readable.id)]

    unread = world.agent(world.alice, [world.rh], shared_with=[world.carole])
    path = f"/api/configured-agents/{unread.id}"
    assert attach(world, world.carole, f"{path}/attachments").status_code == 201
    private = world.agent(world.alice, [world.contrats])
    hidden = attach(world, world.carole, f"/api/configured-agents/{private.id}/attachments")
    assert (hidden.status_code, hidden.json()["code"]) == (404, "agent_not_found")


@pytest.mark.parametrize("configured", [False, True])
def test_confidential_models_offered(kb_world: World, configured: bool) -> None:
    """AC-6: with a confidential file, only the models permitted for it are offered and taken."""
    world = kb_world
    set_rules(world, [GEMINI, CLAUDE], [CLAUDE])
    path = "/api/agents/rag"
    if configured:
        agent = world.agent(world.alice, [world.contrats], shared_with=[world.carole])
        path = f"/api/configured-agents/{agent.id}"
    client = world.client_as(world.carole, world.acme)

    def offered(confidential: bool) -> set[str]:
        params = {"confidential_attachment": confidential}
        listed = client.get(f"{path}/models", params=params)
        assert listed.status_code == 200, listed.text
        return {model["id"] for model in listed.json()["models"]}

    assert offered(False) == {GEMINI, CLAUDE}
    assert offered(True) == {CLAUDE}
    attachments = f"{path}/attachments"
    denied = attach(world, world.carole, attachments, "confidential", model_id=GEMINI)
    refused(world, denied, 403, "model_not_confidential")
    kept = attach(world, world.carole, attachments, "confidential", model_id=CLAUDE)
    assert kept.status_code == 201, kept.text
    assert kept.json()["conversation"]["model"]["id"] == CLAUDE
