"""The bases of a discussion with « Forge », its confidentiality and the rights read again (spec
040; FR-5, FR-6, FR-7, FR-17; AC-3, constitution X and XI)."""

from typing import Any

import pytest
from langchain_core.messages import BaseMessage

from app.agents.mission.prompts import PREPARE_PROMPT
from tests.api.analyst import CLAUDE, GEMINI, allow, approve, data_of, events_of
from tests.api.choices import rank
from tests.api.forge import (
    ForgeWorker,
    ask_agent,
    chosen,
    desk_of,
    open_the_web,
    said,
    send,
    view_of,
)
from tests.api.missions import approve as approve_mission
from tests.api.test_attachment_checks import headers
from tests.factories import KnowledgeBase, Person, World
from tests.web.sites import FakeEngine, Sites

QUESTION = "Quel est le préavis ?"


@pytest.fixture
def desk(kb_world: World) -> World:
    """Carole reads « Contrats » (standard) and « Paie » (confidential); only Claude may receive
    what is confidential."""
    kb_world.indexed_document(kb_world.contrats, ["Le préavis est de trois mois"], name="Bail.pdf")
    allow(kb_world, CLAUDE, GEMINI, confidential=(CLAUDE,))
    return kb_world


@pytest.fixture
def paie(desk: World) -> Any:
    base = desk.kb(
        "Paie", desk.acme, "confidential", members={desk.alice: "owner", desk.carole: "reader"}
    )
    desk.indexed_document(base, ["Le salaire de Paul est de mille"], name="Salaires.pdf")
    return base


def start_of(client: Any) -> list[str]:
    response = client.get("/api/forge")
    assert response.status_code == 200, response.text
    return [base["name"] for base in response.json()["knowledge_bases"]]


def remove_member(world: World, kb: KnowledgeBase, person: Person) -> None:
    statement = "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s"
    world.execute(world.acme, statement, kb.id, person.id)


def refused(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def test_a_new_discussion_takes_the_last_standard_bases(desk: World, paie: Any) -> None:
    """AC-3: never a confidential one, one taken out, nor one that is no longer readable."""
    projets = desk.kb("Projets", desk.acme, members={desk.alice: "owner", desk.carole: "reader"})
    carole = desk_of(desk, ForgeWorker())
    assert start_of(carole) == []
    thread, _ = said(carole, "direct", "Bonjour", bases=[desk.contrats, projets, paie])
    assert start_of(carole) == ["Contrats", "Projets"]
    assert start_of(desk_of(desk, ForgeWorker(), desk.alice)) == []

    remove_member(desk, projets, desk.carole)
    assert start_of(carole) == ["Contrats"]
    said(carole, "direct", "Sans base", thread=thread, bases=[])
    assert start_of(carole) == []
    assert view_of(carole, thread)["knowledge_bases"]["total"] == 0
    guest = desk_of(desk, ForgeWorker(), desk.dave)
    assert refused(guest.get("/api/forge")) == (403, "permission_denied")


def test_the_bases_change_at_any_time(desk: World) -> None:
    """FR-5: those sent take the place of the others; one that cannot be read refuses the whole
    message, like one that does not exist, and changes nothing."""
    projets = desk.kb("Projets", desk.acme, members={desk.alice: "owner", desk.carole: "reader"})
    hidden = desk.kb("Secrets", desk.acme, members={desk.alice: "owner"})
    carole = desk_of(desk, ForgeWorker())
    thread, _ = said(carole, "question", QUESTION, bases=[desk.contrats])

    said(carole, "question", QUESTION, thread=thread, bases=[projets])
    assert view_of(carole, thread)["knowledge_bases"]["ids"] == [str(projets.id)]
    unknown = send(carole, "question", QUESTION, thread=thread, bases=[projets, hidden])
    assert refused(unknown) == (404, "knowledge_base_not_found")
    assert "Secrets" not in unknown.text
    assert view_of(carole, thread)["knowledge_bases"]["ids"] == [str(projets.id)]
    said(carole, "question", QUESTION, thread=thread, bases=[projets, desk.contrats])
    assert view_of(carole, thread)["knowledge_bases"]["total"] == 2
    none = send(carole, "analysis", "Compare", thread=thread, bases=[])
    assert refused(none) == (422, "knowledge_bases_required")


def test_a_confidential_discussion_stays_so(desk: World, paie: Any) -> None:
    """AC-3: in every mode, a direct answer and the choice of the mode included, and once the base
    was taken out."""
    carole = desk_of(desk, ForgeWorker())
    thread, _ = said(carole, "direct", "Bonjour", bases=[desk.contrats], model_id=GEMINI)
    assert view_of(carole, thread)["confidential"] is False

    for mode in ("direct", "question", "analysis", "mission"):
        response = send(carole, mode, "Paie", thread=thread, bases=[paie], model_id=GEMINI)
        assert refused(response) == (403, "model_not_confidential"), mode
    assert view_of(carole, thread)["confidential"] is False  # nothing was read
    said(carole, "question", "Salaire de Paul ?", thread=thread, bases=[paie], model_id=CLAUDE)
    said(carole, "direct", "Merci", thread=thread, bases=[desk.contrats], model_id=CLAUDE)

    assert view_of(carole, thread)["confidential"] is True
    for mode in ("direct", "question", "analysis", "mission"):
        response = send(carole, mode, "Résume", thread=thread, model_id=GEMINI)
        assert refused(response) == (403, "model_not_confidential"), mode
        choice = chosen(carole, "Résume", thread_id=thread, mode=mode, model_id=GEMINI)
        assert refused(choice) == (403, "model_not_confidential"), mode
    agent = desk.agent(desk.alice, [desk.contrats], shared_with=[desk.carole])
    response = ask_agent(carole, agent, "Résume", thread_id=thread, model_id=GEMINI)
    assert refused(response) == (403, "model_not_confidential")


def test_a_shared_agent_on_a_confidential_base_marks_the_discussion(desk: World, paie: Any) -> None:
    agent = desk.agent(desk.alice, [paie], shared_with=[desk.carole])
    carole = desk_of(desk, ForgeWorker())
    thread, _ = said(carole, "direct", "Bonjour", bases=[desk.contrats])
    events_of(ask_agent(carole, agent, "Salaire de Paul ?", thread_id=thread, model_id=CLAUDE))
    view = view_of(carole, thread)
    assert view["confidential"] is True and view["knowledge_bases"]["names"] == ["Contrats"]


def test_a_confidential_file_marks_the_discussion_even_once_deleted(desk: World) -> None:
    content = b"Notes secretes"
    carole = desk_of(desk, ForgeWorker())
    path = "/api/agents/rag/attachments"
    sent = headers("notes.txt", len(content), "confidential")
    low = carole.post(
        path, params={"forge": True, "model_id": GEMINI}, content=content, headers=sent
    )
    assert refused(low) == (403, "model_not_confidential")
    added = carole.post(path, params={"forge": True}, content=content, headers=sent).json()
    thread, file = added["conversation"]["id"], added["attachment"]["id"]
    choice = chosen(carole, "Que dit ce fichier ?", thread_id=thread, mode="question").json()
    assert choice["needs_bases"] is False

    removed = carole.delete(f"/api/conversations/{thread}/attachments/{file}")
    assert removed.status_code == 204
    response = send(carole, "direct", "Bonjour", thread=thread, model_id=GEMINI)
    assert refused(response) == (403, "model_not_confidential")
    said(carole, "direct", "Premier message", thread=thread)
    assert view_of(carole, thread)["title"] == "Premier message"
    more = carole.post(
        f"/api/conversations/{thread}/attachments",
        params={"model_id": GEMINI},
        content=content,
        headers=headers("autre.txt", len(content), "standard"),
    )
    assert more.status_code == 403


def test_a_file_first_takes_the_model_of_the_questions(desk: World) -> None:
    """Nobody chose one: the balanced rank, not the default of the organization (spec 038, FR-6)."""
    carole = desk_of(desk, ForgeWorker())
    path, sent = "/api/agents/rag/attachments", headers("notes.txt", 5, "standard")
    for balanced in (GEMINI, CLAUDE):
        rank(desk, fast=None, balanced=balanced, strong=None)
        added = carole.post(path, params={"forge": True}, content=b"Notes", headers=sent)
        assert added.status_code == 201, added.text
        kept = added.json()["conversation"]["model"]["id"]
        assert kept == balanced


def test_a_base_that_becomes_confidential_counts_for_what_was_said(desk: World) -> None:
    carole = desk_of(desk, ForgeWorker())
    thread, _ = said(carole, "question", QUESTION, bases=[desk.contrats], model_id=GEMINI)
    _, events = said(carole, "analysis", "Compare", thread=thread, model_id=GEMINI)
    plan = data_of(events, "plan")
    _, events = said(carole, "mission", "Un rapport", thread=thread, model_id=GEMINI)
    mission = data_of(events, "mission")
    said(carole, "direct", "Bonjour", thread=thread, bases=[])
    level = "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s"
    desk.execute(desk.acme, level, desk.contrats.id)

    response = send(carole, "direct", "Résume", thread=thread, model_id=GEMINI)
    assert refused(response) == (403, "model_not_confidential")
    assert refused(approve(carole, plan))[1] == "conversation_model_not_confidential"
    assert approve_mission(carole, mission).status_code == 409
    shown = view_of(carole, thread)["exchanges"][2]["mission"]
    assert shown["offer"] is None


def test_the_model_is_asked_for_again_during_an_answer(desk: World, paie: Any) -> None:
    """The rules change between two calls: what is confidential does not go a second time."""
    worker = ForgeWorker()
    carole = desk_of(desk, worker)
    thread, _ = said(carole, "question", "Salaire de Paul ?", bases=[paie])

    class Changing(ForgeWorker):
        def __call__(self, messages: list[BaseMessage]) -> Any:
            allow(desk, CLAUDE, GEMINI, confidential=(GEMINI,))
            return super().__call__(messages)

    other = Changing()
    events = events_of(send(desk_of(desk, other), "question", "Et pour Marie ?", thread=thread))
    assert data_of(events, "error")["code"] == "conversation_model_not_confidential"
    assert [mode for mode, _ in other.seen] == ["rewording"]


def test_what_is_no_longer_readable_goes_to_no_model(desk: World, paie: Any) -> None:
    """AC-3, FR-17: neither the answer that cites it, nor a direct answer that came after it."""
    said_after = "Donc trois mois, je le redis."
    worker = ForgeWorker(direct=lambda messages: said_after)
    carole = desk_of(desk, worker)
    thread, _ = said(carole, "question", QUESTION, bases=[desk.contrats])
    said(carole, "direct", "Redis-le", thread=thread, bases=[])
    remove_member(desk, desk.contrats, desk.carole)

    said(carole, "direct", "Encore", thread=thread)
    assert "rois mois" not in worker.last("direct")
    exchanges = view_of(carole, thread)["exchanges"]
    assert {turn["answer"]["status"] for turn in exchanges} == {"hidden"}


def test_another_base_is_named_only_if_it_may_be_added(desk: World, paie: Any) -> None:
    """AC-3, FR-7: a standard base of the person, never one that is hidden or confidential, and
    never added."""
    projets = desk.kb("Projets", desk.acme, members={desk.alice: "owner", desk.carole: "reader"})
    hidden = desk.kb("Secrets", desk.acme, members={desk.alice: "owner"})
    zorglub = "Le projet Zorglub finit en mai"
    for base in (hidden, paie):
        desk.indexed_document(base, [zorglub])
    worker = ForgeWorker(question=lambda messages: "[NOT_FOUND]")
    carole = desk_of(desk, worker)

    thread, events = said(carole, "question", zorglub, bases=[desk.contrats])
    assert data_of(events, "final")["elsewhere"] is None
    desk.indexed_document(projets, [zorglub])
    calls = len(worker.seen)
    _, events = said(carole, "question", zorglub, bases=[desk.contrats])
    assert data_of(events, "final")["elsewhere"] == {"id": str(projets.id), "name": "Projets"}
    assert len(worker.seen) == 2 * calls  # the search for another base asks no model
    assert view_of(carole, thread)["knowledge_bases"]["names"] == ["Contrats"]
    # The same question to `rag` alone says nothing of it, nor does one without a common word.
    alone = carole.post(
        "/api/agents/rag/stream",
        json={"message": zorglub, "knowledge_base_ids": [str(desk.contrats.id)]},
    )
    assert data_of(events_of(alone), "final")["elsewhere"] is None
    _, events = said(carole, "question", "Recette de cuisine", bases=[desk.contrats])
    assert data_of(events, "final")["elsewhere"] is None


def test_a_confidential_discussion_plans_nothing_on_the_web(desk: World, paie: Any) -> None:
    """The requests of the discussion may tell something of what was read."""
    worker = ForgeWorker()
    carole = desk_of(desk, worker)
    open_the_web(desk, carole.app, FakeEngine(), Sites({}))
    thread, _ = said(carole, "mission", "Un rapport", bases=[desk.contrats])
    assert "web" in str(worker.seen[-1][1][0].content)
    said(carole, "question", "Salaire de Paul ?", thread=thread, bases=[paie])
    said(carole, "mission", "Un autre rapport", thread=thread, bases=[desk.contrats])
    assert str(worker.seen[-1][1][0].content) == PREPARE_PROMPT
