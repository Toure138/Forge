"""A question in a conversation that has files (spec 017, T012; FR-13, FR-14, FR-16, FR-19, FR-29;
AC-8, AC-9, AC-18)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.api.test_answer_blocks import table
from tests.api.test_attachment_routes import worker_sets
from tests.api.test_configured_agent_runs import ask as ask_agent
from tests.api.test_conversations import sse_events
from tests.api.test_rag_agent import CLAUDE, collapsed, last_run_entry, rag_run, received_text
from tests.api.test_rag_confidentiality import LOCAL, set_rules
from tests.api.test_rag_robust import (
    DEPOSIT,
    NOT_FOUND,
    NOTICE,
    ONE,
    QUESTION,
    STANDALONE,
    hooked,
)
from tests.attachment_helpers import RAG, add, attached
from tests.factories import Agent, KnowledgeBase, World
from tests.fakes.models import FakeModels

OFFER = "Offre Globex : remise Zorglub de 1 200 € ; livraison, 1 500 €."
HABIT = "Remise habituelle des contrats : cinq pour cent."
ABOUT = "Quelle remise Zorglub ?"


def short(world: World, document: UUID) -> str:
    """The mark by which a model cites the only passage of a document."""
    [row] = world.worker_query(world.acme, "SELECT id FROM chunks WHERE document_id = %s", document)
    return f"[{row['id'].hex[:8]}]"


class Talk:
    """A conversation of Carole, with `rag` or with « Juridique », that has a file."""

    def __init__(self, world: World, kind: str, base: KnowledgeBase) -> None:
        self.world, self.agent = world, None
        self.where: dict[str, Any] = {"knowledge_base_ids": [str(base.id)]}
        if kind == "configured":
            self.agent = world.agent(world.alice, [base], shared_with=[world.carole])
            self.where = {"path": f"/api/configured-agents/{self.agent.id}/attachments"}
        client = world.client_as(world.carole, world.acme)
        self.thread, self.file = attached(world, client, OFFER, "Offre Globex.txt", **self.where)

    def ask(self, models: Any, message: str, **settings: Any) -> list[tuple[str, Any]]:
        client = self.world.client_as(
            self.world.carole, self.world.acme, models=models, settings=settings
        )
        return events(client, self.thread, message, self.agent)


def ask(
    client: TestClient, thread: str, message: str, agent: Agent | None = None
) -> httpx.Response:
    if agent is not None:
        return ask_agent(client, agent, message, thread_id=thread)
    return rag_run(client, None, message, mode="stream", thread_id=thread)


def events(
    client: TestClient, thread: str, message: str, agent: Agent | None = None
) -> list[tuple[str, Any]]:
    response = ask(client, thread, message, agent)
    assert response.status_code == 200, response.text
    found = sse_events(response.text)
    assert "error" not in dict(found), response.text
    return found


@pytest.fixture
def base(kb_world: World) -> KnowledgeBase:
    world = kb_world
    base = world.kb("Accords", world.acme, members={world.alice: "owner", world.carole: "reader"})
    world.indexed_document(base, [HABIT], name="Accords.pdf")
    return base


@pytest.mark.parametrize("kind", ["rag", "configured"])
def test_bases_and_file_cited(kb_world: World, base: KnowledgeBase, kind: str) -> None:
    """AC-9: the passages of the base and of the file are both given, delimited, and both cited; the
    figures of the file make a chart."""
    world = kb_world
    talk = Talk(world, kind, base)
    [in_base] = world.worker_query(
        world.acme, "SELECT document_id FROM chunks WHERE knowledge_base_id = %s", base.id
    )
    mark, other = short(world, talk.file), short(world, in_base["document_id"])
    figures = table("Poste|Montant", f"Remise|1 200 € {mark}", f"Livraison|1 500 € {mark}")
    models = FakeModels(by_model={CLAUDE: [f"Remise {mark}, sinon cinq {other}.\n\n{figures}"]})

    found = talk.ask(models, ABOUT)

    given = received_text(models)
    assert OFFER in given and HABIT in given and "Offre Globex.txt" in given
    assert "notice" not in dict(found)
    final = dict(found)["final"]
    assert final["outcome"] == "answered"
    shown = [
        (c["document_name"], c["knowledge_base_id"], c["knowledge_base_name"], c["attachment"])
        for c in final["citations"]
    ]
    assert shown == [
        ("Offre Globex.txt", None, None, True),
        ("Accords.pdf", str(base.id), "Accords", False),
    ]
    assert [(block["kind"], block["state"]) for block in final["blocks"]] == [("chart", "ready")]


@pytest.mark.parametrize("kind", ["rag", "configured"])
def test_second_search_reaches_the_file(kb_world: World, base: KnowledgeBase, kind: str) -> None:
    """AC-9: the second search of spec 008 looks in the file too."""
    talk = Talk(kb_world, kind, base)
    mark = short(kb_world, talk.file)
    replies = [NOT_FOUND, "Offre Globex : remise Zorglub", f"Mille deux cents {mark}."]
    models = FakeModels(by_model={CLAUDE: replies})
    found = talk.ask(models, HABIT, **ONE)
    assert OFFER not in received_text(models, 0) and OFFER in received_text(models)
    assert [c["attachment"] for c in dict(found)["final"]["citations"]] == [True]


@pytest.mark.parametrize("kind", ["rag", "configured"])
def test_not_ready_notice(kb_world: World, base: KnowledgeBase, kind: str) -> None:
    """AC-8: the message counts the files not read yet, whatever the question; they are not
    searched. It comes before the first step."""
    world = kb_world
    talk = Talk(world, kind, base)
    client = world.client_as(world.carole, world.acme)
    waiting = add(client, b"Remise Marabout.", "waiting.txt", talk.thread)["attachment"]["id"]
    late = add(client, b"Remise Cormoran.", "late.txt", talk.thread)["attachment"]["id"]
    worker_sets(world, late, status="processing")
    messages = [ABOUT, "Quel temps fait-il ?"]
    models = FakeModels(by_model={CLAUDE: ["Je ne sais pas."] * 6})
    for message in messages:
        found = talk.ask(models, message)
        assert collapsed(found)[:3] == ["metadata", "notice", "step"]
        assert dict(found)["notice"] == {"code": "attachments_not_ready", "count": 2}
        assert "Marabout" not in received_text(models)
    for file in (waiting, late):
        worker_sets(world, file, status="error", error_reason="unreadable")
    assert "notice" not in dict(talk.ask(models, ABOUT))


def test_nothing_searchable(kb_world: World) -> None:
    """AC-8: without a base, a file in error only: the answer « no documents », and no call. Without
    any file left, the conversation has nothing to search."""
    world = kb_world
    models = FakeModels()
    client = world.client_as(world.carole, world.acme, models=models)
    added = add(client, b"Unreadable.")
    thread, file = added["conversation"]["id"], added["attachment"]["id"]
    worker_sets(world, file, status="error", error_reason="unreadable")

    final = dict(events(client, thread, ABOUT))["final"]
    assert (final["outcome"], final["text"], final["citations"]) == ("no_documents", "", [])
    assert models.calls == []
    assert last_run_entry(world)["details"]["partial_access"] is False

    assert client.delete(f"/api/conversations/{thread}/attachments/{file}").status_code == 204
    refused = ask(client, thread, ABOUT)
    assert (refused.status_code, refused.json()["code"]) == (409, "no_readable_knowledge_base")


def test_lost_base_leaves_the_file(kb_world: World, base: KnowledgeBase) -> None:
    """FR-3: the person who lost the only base still asks about their file; they are told that one
    base is missing."""
    world = kb_world
    talk = Talk(world, "rag", base)
    world.execute(
        world.acme, "DELETE FROM knowledge_base_members WHERE user_id = %s", world.carole.id
    )
    models = FakeModels(by_model={CLAUDE: [f"Remise {short(world, talk.file)}."]})
    found = talk.ask(models, ABOUT)
    assert dict(found)["notice"] == {"code": "partial_access", "readable": 0, "total": 1}
    assert dict(found)["final"]["outcome"] == "answered"
    assert HABIT not in received_text(models)


def test_confidential_file_rules_the_model(kb_world: World) -> None:
    """AC-6, FR-19: one confidential file makes the conversation confidential: once its model is no
    longer permitted, it goes no further, with no other model, and the history says so."""
    world = kb_world
    set_rules(world, [LOCAL, CLAUDE], [LOCAL])
    models = FakeModels(by_model={LOCAL: ["Rien.", "Rien."]})
    client = world.client_as(world.carole, world.acme, models=models)
    thread, _ = attached(world, client, OFFER, level="confidential")
    events(client, thread, ABOUT)
    path = f"/api/conversations/{thread}"
    assert client.get(path).json()["continuation"] == {"possible": True, "reason": None}

    set_rules(world, [CLAUDE, LOCAL], [])
    refused = ask(client, thread, ABOUT)
    assert refused.status_code == 409
    assert refused.json()["code"] == "conversation_model_not_confidential"
    assert set(models.calls) == {LOCAL}
    assert client.get(path).json()["continuation"] == {
        "possible": False,
        "reason": "model_unavailable",
    }


@pytest.mark.parametrize("changed", [False, True], ids=["permitted", "no longer permitted"])
def test_confidential_file_left_out_of_a_later_search(kb_world: World, changed: bool) -> None:
    """FR-19 (spec 008, FR-9): the rules change while the model writes: the second search leaves the
    confidential file out, and still looks in the standard one."""
    world = kb_world
    set_rules(world, [CLAUDE], [CLAUDE])
    client = world.client_as(world.carole, world.acme)
    thread, _ = attached(world, client, NOTICE)
    attached(world, client, DEPOSIT, "secret.txt", thread, level="confidential")
    hooks = {2: lambda: set_rules(world, [CLAUDE], [])} if changed else {}
    models, model = hooked([NOT_FOUND, STANDALONE, *[NOT_FOUND] * 3], hooks)
    asking = world.client_as(world.carole, world.acme, models=models, settings=ONE)
    events(asking, thread, QUESTION)
    given = "\n".join(str(message.content) for call in model._received for message in call)
    assert "trois mois" in given
    assert ("mille euros" in given) is not changed


def reserved(world: World, thread: str, answer: str) -> tuple[int, int, int]:
    """(set aside for a question, what it cost, calls)."""
    before = sum(world.spending(world.acme).values())
    during: list[int] = []
    look = {1: lambda: during.append(sum(world.spending(world.acme).values()) - before)}
    models, model = hooked([answer], look)
    client = world.client_as(world.carole, world.acme, models=models)
    events(client, thread, ABOUT)
    details = last_run_entry(world)["details"]
    return during[0], details["cost_micros"], len(model._received)


def test_same_reserve(kb_world: World, base: KnowledgeBase) -> None:
    """AC-18: a file changes neither what is set aside nor the number of calls; adding and reading
    it cost nothing."""
    world = kb_world
    client = world.client_as(world.carole, world.acme)
    bases: Sequence[str] = [str(base.id)]
    with_file, _ = attached(world, client, OFFER, knowledge_base_ids=bases)
    assert world.spending(world.acme) == {}
    without = add(client, b"Removed.", knowledge_base_ids=bases, path=RAG)
    thread = without["conversation"]["id"]
    removed = f"/api/conversations/{thread}/attachments/{without['attachment']['id']}"
    assert client.delete(removed).status_code == 204

    one, other = reserved(world, thread, "Rien."), reserved(world, with_file, "Rien.")
    assert one[0] == other[0] > 0
    assert one[2] == other[2] == 1
