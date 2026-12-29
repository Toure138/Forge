"""The sources sent with an answer (spec 026, T001 to T004; FR-5, FR-6, FR-7; AC-4, AC-5, AC-6,
server side): the name of their base, for a person who may know it now, and never the text of a
passage before it is opened.

« Base Cachalot » (Acme) is Carole's; Alice (Owner of Acme), Eve (Member) and Dave (Guest) are
Readers of it. Its only document has two passages, and every answer cites the first one alone.
"""

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage
from sqlalchemy import text

from app.agents.blocks.prompts import READ_PROMPT
from app.agents.rag.citations import citation_of
from app.agents.workflow import prompts as workflow_prompts
from app.core.authz import OrgContext, Role, permissions_for
from app.services import shown_sources
from tests.agents import make_passage
from tests.agents.bench import noted, sent
from tests.api.analyst import CLAUDE, GEMINI, STAGES, Worker, allow, approve, data_of, events_of
from tests.api.analyst import ask as ask_analyst
from tests.api.spending import USAGE
from tests.api.test_configured_agent_runs import ask as ask_agent
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_rag_agent import rag_run, run_result
from tests.api.workflow import RUNS, Office
from tests.conftest import read_every_context
from tests.factories import IndexedDocument, KnowledgeBase, Person, World
from tests.fakes.models import FakeModels
from tests.services.test_document_access import engine_of_the_test, leave
from tests.services.test_drive_access import principal_of
from tests.test_workflow_schemas import LETTER, NEWS

BASE = "Base Cachalot"
CITED = "Le préavis du Cormoran est de trois mois."
UNCITED = "Le préavis du Marabout est de six mois."
# Every place that sends sources (plan, P1).
PLACES = ["invoke", "stream", "configured", "analyst", "workflow", "approval", "reopened"]


@dataclass(frozen=True)
class Desk:
    world: World
    base: KnowledgeBase
    document: IndexedDocument


@pytest.fixture
def desk(kb_world: World) -> Desk:
    world = kb_world
    readers = {world.alice: "reader", world.eve: "reader", world.dave: "reader"}
    base = world.kb(BASE, world.acme, members={world.carole: "owner", **readers})
    allow(world, GEMINI, CLAUDE)
    return Desk(world, base, world.indexed_document(base, [CITED, UNCITED], name="Accord.pdf"))


@dataclass(frozen=True)
class Answer:
    """What a person got from Forge: its raw text, the sources in it, and where the first opens."""

    client: TestClient
    raw: str
    sources: list[dict[str, Any]]
    first_source: str

    def open(self) -> httpx.Response:
        return self.client.get(self.first_source)


def models_of(desk: Desk) -> FakeModels:
    """A model that does the work of every agent, and only ever cites the first passage."""
    answer = f"Trois mois [{desk.document.chunks[0].hex[:8]}]."
    analyst = Worker(write=lambda _: answer)

    def reply(messages: list[BaseMessage]) -> AIMessage | str:
        asked = messages[0].content
        if asked in (READ_PROMPT, workflow_prompts.READ_PROMPT):
            return noted(messages)
        return analyst(messages) if asked in STAGES else answer

    return FakeModels(default=reply, usage=USAGE)


def answered(desk: Desk, person: Person, place: str) -> Answer:
    """`person` gets an answer from `place`, on the base."""
    world, models = desk.world, models_of(desk)
    if place in ("workflow", "approval", "reopened"):
        found = _run(Office(world, person), models, desk.base, place)
    else:
        client = world.client_as(person, world.acme, models=models)
        found = _conversation(desk, person, client, place)
    # The second passage was read, and is not cited.
    assert any(UNCITED in sent(messages) for messages in models.received)
    assert [source["chunk_id"] for source in found.sources] == [str(desk.document.chunks[0])]
    return found


def _conversation(desk: Desk, person: Person, client: TestClient, place: str) -> Answer:
    if place in ("invoke", "stream"):
        response = rag_run(client, [desk.base], mode=place)
        thread_id, _, result = run_result(response, place)
        raw = response.text
    else:
        if place == "analyst":
            plan = ask_analyst(client, desk.base)
            response = approve(client, data_of(events_of(plan), "plan"))
            raw = plan.text + response.text
        else:
            others = [] if person is desk.world.carole else [person]
            agent = desk.world.agent(desk.world.carole, [desk.base], shared_with=others)
            response = ask_agent(client, agent)
            raw = response.text
        events = events_of(response)
        thread_id, result = data_of(events, "metadata")["thread_id"], data_of(events, "final")
    path = f"/api/conversations/{thread_id}/messages/{result['message_id']}/citations/1"
    return Answer(client, raw, result["citations"], path)


def _run(office: Office, models: FakeModels, base: KnowledgeBase, place: str) -> Answer:
    client = office.client(models)
    if place == "workflow":
        response = office.launch(client, office.workflow(NEWS, base))
        events = events_of(response)
        run_id, shown = data_of(events, "metadata")["run_id"], data_of(events, "final")
    else:
        response = office.launch(client, office.workflow(LETTER, base), ["préavis", "Une lettre"])
        waiting = data_of(events_of(response), "approval")
        run_id = waiting["run_id"]
        if place == "reopened":
            response = client.get(f"{RUNS}/{run_id}")
            waiting = response.json()
        shown = waiting["approval"]
    return Answer(client, response.text, shown["citations"], f"{RUNS}/{run_id}/sources/1")


async def name_given(
    desk: Desk, person: Person, organization_id: UUID | None = None, base_id: UUID | None = None
) -> str | None:
    """The name that `shown_sources` gives to `person`, for a source of the base. The permissions
    of the request are those of an Owner: only the ones read now count."""
    owner = permissions_for(Role.OWNER)
    ctx = OrgContext(
        principal_of(person), organization_id or desk.world.acme, "?", Role.OWNER, owner
    )
    citation = citation_of(1, make_passage(CITED, knowledge_base_id=base_id or desk.base.id))
    async with engine_of_the_test() as engine:
        (source,) = await shown_sources.shown_apart(engine, ctx, [citation])
    assert source.model_dump(exclude={"knowledge_base_name"}) == citation.model_dump(
        exclude={"knowledge_base_name", "text"}
    )
    return source.knowledge_base_name


# --- the name of the base ---


async def test_base_name_for_members_only(desk: Desk) -> None:
    """AC-4: the members of the base, whatever their role in it. Bob administers Acme without being
    one of them, Alice owns Acme without being one of « RH »'s; Gina belongs to Globex only."""
    world = desk.world
    for person in (world.alice, world.carole, world.eve):
        assert await name_given(desk, person) == BASE
    assert await name_given(desk, world.bob) is None
    leave(world, world.alice, desk.base)
    assert await name_given(desk, world.alice) is None
    assert await name_given(desk, world.gina, world.globex) is None
    assert await name_given(desk, world.gina) is None
    # Her own base, asked for in another organization.
    assert await name_given(desk, world.gina, world.globex, world.ventes.id) == "Ventes"
    assert await name_given(desk, world.gina, base_id=world.ventes.id) is None


async def test_base_name_needs_the_membership_of_the_moment(desk: Desk) -> None:
    """AC-4: Eve loses the base, gets it back, then becomes a Guest who still reads it."""
    world = desk.world
    leave(world, world.eve, desk.base)
    assert await name_given(desk, world.eve) is None
    world.add_kb_member(desk.base, world.eve, "reader")
    assert await name_given(desk, world.eve) == BASE
    world.execute(
        world.acme,
        "UPDATE memberships SET role = 'guest' WHERE organization_id = %s AND user_id = %s",
        world.acme,
        world.eve.id,
    )
    assert await name_given(desk, world.eve) is None


async def test_guest_never_receives_the_base_name(desk: Desk) -> None:
    """AC-4: the same shared agent answers Eve and Dave, both Readers of the base. Nothing that the
    server sends to Dave holds its name, neither the answer nor the opened passage."""
    world = desk.world
    assert await name_given(desk, world.dave) is None

    for_eve, for_dave = (answered(desk, p, "configured") for p in (world.eve, world.dave))
    assert BASE in for_eve.raw and BASE in for_eve.open().text

    opened = for_dave.open()
    assert opened.json()["citation"]["text"] == CITED
    for given in (for_dave.raw, opened.text):
        assert "Cachalot" not in given
    assert for_dave.sources[0]["knowledge_base_name"] is None
    assert opened.json()["citation"]["knowledge_base_name"] is None


@pytest.mark.parametrize("place", PLACES)
def test_every_answer_names_the_base(desk: Desk, place: str) -> None:
    """AC-4: no place forgets to ask for the name."""
    found = answered(desk, desk.world.eve, place)
    assert [source["knowledge_base_name"] for source in found.sources] == [BASE]


def test_base_name_is_neither_stored_nor_logged(
    desk: Desk, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-4: after an answer from every place, each opened once, the name is only in the base."""
    world = desk.world
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    for place in PLACES:
        assert BASE in answered(desk, world.eve, place).open().text

    people = (world.alice, world.carole, world.eve, world.dave)
    stored = read_every_context([(p.id, p.email, world.acme) for p in people])
    holders = {
        table
        for table, rows in stored.items()
        if any("cachalot" in row.casefold() for row in rows.values())
    }
    assert holders == {"knowledge_bases"}
    assert "sqlalchemy.engine.Engine" in {record.name for record in caplog.records}
    assert "cachalot" not in logged_by_the_platform(caplog).casefold()


@pytest.mark.parametrize("place", ["stream", "analyst", "workflow"])
def test_failed_name_reading_keeps_a_paid_end(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, place: str
) -> None:
    """The database refuses the reading of the name: the answer is given, written and logged as
    usual, its source without a name."""

    async def failing(db: Any, knowledge_base_ids: Any) -> dict[UUID, str]:
        await db.connection.execute(text("SELECT 1 / 0"))
        return {}

    monkeypatch.setattr(shown_sources, "_names", failing)
    found = answered(desk, desk.world.eve, place)

    assert [source["knowledge_base_name"] for source in found.sources] == [None]
    assert desk.world.audit(desk.world.acme)[-1]["details"]["result"] == "completed"
    assert "base_names_not_read" in caplog.text
    monkeypatch.undo()
    assert found.open().json()["status"] == "available"


# --- the text of the passages ---


@pytest.mark.parametrize("place", PLACES)
def test_no_passage_text_is_sent_with_an_answer(desk: Desk, place: str) -> None:
    """AC-5: neither that of the cited passage, nor that of the one that was only found."""
    found = answered(desk, desk.world.eve, place)
    for passage in ("Cormoran", "Marabout"):
        assert passage not in found.raw
    assert "text" not in found.sources[0]


@pytest.mark.parametrize("place", ["invoke", "analyst", "workflow"])
def test_opened_source_gives_its_base_until_the_access_is_lost(desk: Desk, place: str) -> None:
    """AC-4, AC-6: the passage and the name of its base are read at the opening; without the base,
    neither is given."""
    world = desk.world
    found = answered(desk, world.eve, place)
    citation = found.sources[0] | {"knowledge_base_name": BASE, "text": CITED}
    opened = {"status": "available", "citation": citation, "preview": None}
    assert found.open().json() | {"preview": None} == opened

    leave(world, world.eve, desk.base)
    assert found.open().json() == {"status": "access_removed", "citation": None, "preview": None}

    world.add_kb_member(desk.base, world.eve, "reader")
    assert found.open().json() | {"preview": None} == opened
