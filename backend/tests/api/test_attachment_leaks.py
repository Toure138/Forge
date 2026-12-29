"""Nothing of an attached file leaves its conversation (spec 017, T015; FR-15, FR-25; AC-10,
AC-15)."""

from typing import Any
from uuid import UUID

import pytest

from tests.api.analyst import Worker, approve, data_of, events_of
from tests.api.analyst import ask as ask_analyst
from tests.api.test_configured_agent_runs import ask as ask_agent
from tests.api.test_conversations import sse_events
from tests.api.test_rag_agent import CLAUDE
from tests.api.test_rag_attachments import events, short
from tests.api.workflow import Office
from tests.attachment_helpers import attached
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import read, search, write

WITNESS = "Remise de Globex : le quokka vaut mille deux cents."
HABIT = "Remise de Globex dans les contrats : cinq pour cent."
QUESTION = "Quelle est la remise de Globex ?"
FILE = "Offre Ocelot.txt"


class Told:
    """Carole's file, read; and what fake models are given elsewhere, which all cite it."""

    def __init__(self, world: World) -> None:
        self.world = world
        world.indexed_document(world.contrats, [HABIT], name="Contrat.pdf")
        client = world.client_as(world.carole, world.acme)
        self.thread, self.file = attached(world, client, WITNESS, FILE)
        self.mark = short(world, self.file)
        self.models = FakeModels(by_model={CLAUDE: [f"Le quokka {self.mark}."] * 4})

    def client(self, person: Any = None, models: FakeModels | None = None) -> Any:
        world = self.world
        return world.client_as(person or world.carole, world.acme, models=models or self.models)

    def nothing_given(self, models: FakeModels | None = None, *seen: str) -> None:
        received = (models or self.models).received
        given = "\n".join(str(message.content) for call in received for message in call)
        assert "cinq pour cent" in given  # it did read the base
        for text in (given, *seen):
            assert "mille deux cents" not in text and "Ocelot" not in text


@pytest.fixture
def told(kb_world: World) -> Told:
    return Told(kb_world)


def test_found_in_its_conversation(told: Told) -> None:
    """The witness: the same question, where the file is."""
    final = dict(events(told.client(), told.thread, QUESTION))["final"]
    assert [c["document_name"] for c in final["citations"]] == [FILE]


def test_another_conversation_and_a_forged_citation(told: Told) -> None:
    """AC-10: neither a new conversation of Carole on « Contrats », nor another one that has a
    file, finds it; the mark that the model makes up is removed."""
    world, bases = told.world, [str(told.world.contrats.id)]
    started = told.client().post(
        "/api/agents/rag/stream", json={"message": QUESTION, "knowledge_base_ids": bases}
    )
    other, _ = attached(
        world, told.client(), "Autre remise.", "Autre.txt", knowledge_base_ids=bases
    )
    for found in (dict(sse_events(started.text)), dict(events(told.client(), other, QUESTION))):
        assert found["final"]["citations"] == []
        assert told.mark not in found["final"]["text"]
        told.nothing_given(None, str(found["sources"]) if "sources" in found else "")


def test_the_same_agent_of_someone_else(told: Told) -> None:
    """AC-10: with « Juridique », a file of Carole's is not found by Dave, nor by Alice who owns
    the agent."""
    world = told.world
    base = world.kb("Accords", world.acme, members={world.alice: "owner", world.dave: "reader"})
    world.add_kb_member(base, world.carole, "reader")
    world.indexed_document(base, [HABIT])
    agent = world.agent(world.alice, [base], shared_with=[world.carole, world.dave])
    path = f"/api/configured-agents/{agent.id}/attachments"
    attached(world, told.client(), WITNESS, FILE, path=path)
    for person in (world.dave, world.alice):
        answered = ask_agent(told.client(person), agent, QUESTION)
        final = dict(sse_events(answered.text))["final"]
        assert final["citations"] == [] and told.mark not in final["text"]
        told.nothing_given()


def test_direct_search(told: Told) -> None:
    """AC-10: a direct search looks in the bases only, whoever asks."""
    world = told.world
    for person in (world.carole, world.eve):
        body = {"query": QUESTION, "knowledge_base_ids": [str(world.contrats.id)]}
        found = told.client(person).post("/api/knowledge-bases/search", json=body)
        assert found.status_code == 200, found.text
        assert HABIT in found.text and "quokka" not in found.text and "Ocelot" not in found.text


def test_analyst(told: Told) -> None:
    """AC-10: Carole's analysis on « Contrats »: the file is neither offered nor read."""
    models = FakeModels(default=Worker())
    client = told.client(models=models)
    planned = events_of(ask_analyst(client, told.world.contrats, message=QUESTION))
    plan = data_of(planned, "plan")
    assert [document["name"] for document in plan["documents"]] == ["Contrat.pdf"]
    done = approve(client, plan)
    assert "cinq pour cent" in str(models.received)
    told.nothing_given(models, done.text)


def test_workflow(told: Told) -> None:
    """AC-10: neither does a workflow of Carole."""
    office = Office(told.world, told.world.carole)
    models = FakeModels(default=lambda messages: "Rien.")
    client = office.client(models)
    launched = office.launch(client, office.workflow([search(), read(), write()]))
    assert launched.status_code == 200, launched.text
    told.nothing_given(models, launched.text)


def test_reading_process_of_another_organization(told: Told) -> None:
    """AC-15: under Globex, the process that reads the files sees nothing of Acme's."""
    world = told.world
    for table, column in (("documents", "id"), ("chunks", "document_id")):
        query = f"SELECT count(*) AS n FROM {table} WHERE {column} = %s"
        counted = [
            world.worker_query(org, query, UUID(str(told.file)))[0]["n"]
            for org in (world.acme, world.globex)
        ]
        assert counted == [1, 0], table
