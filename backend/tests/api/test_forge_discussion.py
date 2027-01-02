"""One discussion with « Forge », a mode for each message (spec 040; FR-1 to FR-4, FR-8, FR-16,
FR-21; AC-1, AC-2)."""

import uuid

import pytest

from tests.api.analyst import CLAUDE, GEMINI, allow, approve, data_of, events_of
from tests.api.forge import (
    ForgeWorker,
    ask_agent,
    chosen,
    desk_of,
    said,
    send,
    view_of,
)
from tests.api.missions import approve as approve_mission
from tests.factories import World

QUESTION = "Quel est le préavis du contrat A ?"


@pytest.fixture
def desk(kb_world: World) -> World:
    kb_world.indexed_document(kb_world.contrats, ["Le préavis est de trois mois"], name="Bail.pdf")
    allow(kb_world, CLAUDE, GEMINI, confidential=(CLAUDE,))
    return kb_world


def test_each_message_has_its_mode_and_knows_what_comes_before(desk: World) -> None:
    """AC-1: a direct answer, a question, an analysis and a Mission follow each other in the same
    discussion. Each one is given what was said before; a Mission, the requests only."""
    worker = ForgeWorker()
    carole = desk_of(desk, worker)

    thread, events = said(carole, "direct", "Bonjour", bases=[desk.contrats])
    assert data_of(events, "metadata")["answer_id"]
    said(carole, "question", QUESTION, thread=thread)
    assert "Bonjour, je suis là." in worker.last("question")
    _, events = said(carole, "analysis", "Compare-le aux autres", thread=thread)
    events_of(approve(carole, data_of(events, "plan")))
    first = worker.seen[[mode for mode, _ in worker.seen].index("analysis")][1]
    assert "Trois mois" in str(first[-1].content) and QUESTION in str(first[-1].content)
    _, events = said(carole, "mission", "Fais-en un rapport et un tableau", thread=thread)
    prepared = worker.last("mission")
    assert QUESTION in prepared and "Compare-le aux autres" in prepared
    assert "Trois mois" not in prepared
    events_of(approve_mission(carole, data_of(events, "mission")))
    said(carole, "direct", "Merci. Résume tout", thread=thread)
    assert "Trois mois" in worker.last("direct")

    view = view_of(carole, thread)
    assert view["agent"]["kind"] == "forge"
    assert [(turn["mode"], turn["question"]) for turn in view["exchanges"]] == [
        ("direct", "Bonjour"),
        ("question", QUESTION),
        ("analysis", "Compare-le aux autres"),
        ("mission", "Fais-en un rapport et un tableau"),
        ("direct", "Merci. Résume tout"),
    ]
    assert [turn["position"] for turn in view["exchanges"]] == [0, 1, 2, 3, 4]
    assert {turn["answer"]["status"] for turn in view["exchanges"]} == {"shown"}
    assert view["exchanges"][1]["answer"]["citations"][0]["document_name"] == "Bail.pdf"
    assert view["exchanges"][3]["mission"]["status"] == "completed"
    assert (view["title"], view["continuation"]["possible"]) == ("Bonjour", True)
    assert desk.query(desk.acme, "SELECT count(*) AS n FROM checkpoints") == [{"n": 0}]
    listed = carole.post("/api/conversations/list", json={}).json()["entries"]
    assert [entry["id"] for entry in listed] == [thread]


def test_pages_of_a_long_discussion(desk: World) -> None:
    """AC-1: the order holds from one page to the next, a stopped answer keeping its place."""
    worker = ForgeWorker()
    carole = desk_of(desk, worker)
    thread, events = said(carole, "direct", "0", bases=[desk.contrats])
    for n in range(1, 23):
        said(carole, "question" if n % 2 else "direct", str(n), thread=thread)
    stopped = data_of(events, "metadata")["answer_id"]
    said(carole, "direct", "23", thread=thread, stopped_answer_ids=[stopped])

    view = view_of(carole, thread)
    assert [turn["question"] for turn in view["exchanges"]] == [str(n) for n in range(4, 24)]
    before = view["exchanges"][0]["position"]
    older = carole.get(f"/api/conversations/{thread}/exchanges", params={"before": before}).json()
    assert [turn["question"] for turn in older["exchanges"]] == ["1", "2", "3"]
    assert not older["has_older"]


def test_each_message_decides_its_own_model(desk: World) -> None:
    """AC-1: the person's choice wins, for this message; the next one has the organization's. The
    plan keeps the one that prepared it."""
    carole = desk_of(desk, ForgeWorker())
    thread, events = said(carole, "direct", "Bonjour", bases=[desk.contrats], model_id=GEMINI)
    assert data_of(events, "metadata")["model"]["id"] == GEMINI
    _, events = said(carole, "question", QUESTION, thread=thread)
    assert data_of(events, "metadata")["model"]["id"] == CLAUDE
    _, events = said(carole, "analysis", "Compare", thread=thread, model_id=GEMINI)
    events = events_of(approve(carole, data_of(events, "plan")))
    assert data_of(events, "metadata")["model"]["id"] == GEMINI
    _, events = said(carole, "mission", "Un rapport", thread=thread, model_id=GEMINI)
    mission = data_of(events, "mission")
    assert mission["offer"]["model"]["id"] == GEMINI
    events = events_of(approve_mission(carole, mission))
    assert data_of(events, "metadata")["model"]["id"] == GEMINI

    models = [turn["model"]["id"] for turn in view_of(carole, thread)["exchanges"]]
    assert models == [GEMINI, CLAUDE, GEMINI, GEMINI]


def test_a_shared_agent_answers_in_the_discussion(desk: World) -> None:
    """FR-8: with its own instructions and bases, which the other messages do not search."""
    worker = ForgeWorker()
    projets = desk.kb("Projets", desk.acme, members={desk.alice: "owner", desk.carole: "reader"})
    desk.indexed_document(projets, ["Le projet Zorglub finit en mai"], name="Zorglub.pdf")
    agent = desk.agent(
        desk.alice,
        [projets],
        name="Projets",
        instructions="Réponds court.",
        shared_with=[desk.carole],
    )
    carole = desk_of(desk, worker)
    thread, _ = said(carole, "direct", "Bonjour", bases=[desk.contrats])

    events = events_of(ask_agent(carole, agent, "Quand finit Zorglub ?", thread_id=thread))
    assert data_of(events, "final")["citations"][0]["document_name"] == "Zorglub.pdf"
    assert "Réponds court." in worker.last("question") and "Bonjour" in worker.last("question")
    _, events = said(carole, "question", "Quand finit Zorglub ?", thread=thread)
    names = {cited["document_name"] for cited in data_of(events, "final")["citations"]}
    assert names == {"Bail.pdf"}

    view = view_of(carole, thread)
    assert view["knowledge_bases"]["names"] == ["Contrats"]
    assert [turn["mode"] for turn in view["exchanges"]] == ["direct", "agent", "question"]
    assert view["exchanges"][1]["agent"] == {"id": str(agent.id), "name": "Projets"}
    # No longer shared: its name is not told any more.
    desk.execute(desk.acme, "DELETE FROM configured_agent_shares WHERE agent_id = %s", agent.id)
    again = view_of(carole, thread)
    assert again["exchanges"][1]["agent"] == {"id": None, "name": None}


def test_a_waiting_mission_goes_on_with_the_next_message(desk: World) -> None:
    """Plan P6: no fact is asked of a model; the person may still choose another mode."""
    worker = ForgeWorker()
    carole = desk_of(desk, worker)
    thread, _ = said(carole, "mission", "Un rapport", bases=[desk.contrats])
    calls = len(worker.seen)

    choice = chosen(carole, "Ajoute un tableau", thread_id=thread).json()
    assert (choice["mode"], choice["rule"]) == ("mission", "mission_waiting")
    other = chosen(carole, "Bonjour", thread_id=thread, mode="direct").json()
    assert (other["mode"], other["mode_by"]) == ("direct", "person")
    assert len(worker.seen) == calls
    said(carole, "mission", "Ajoute un tableau", thread=thread)
    assert "Un rapport" in worker.last("mission")
    statuses = [turn["mission"]["status"] for turn in view_of(carole, thread)["exchanges"]]
    assert statuses == ["abandoned", "pending"]


def test_a_discussion_belongs_to_forge_and_to_its_person(desk: World) -> None:
    """AC-2: neither an older conversation becomes one, nor one of them an older one; nobody else
    finds it."""
    carole = desk_of(desk, ForgeWorker())
    thread, _ = said(carole, "direct", "Bonjour", bases=[desk.contrats])
    old = carole.post(
        "/api/agents/rag/stream",
        json={
            "message": QUESTION,
            "knowledge_base_ids": [str(desk.contrats.id)],
        },
    )
    old_thread = data_of(events_of(old), "metadata")["thread_id"]
    view = view_of(carole, old_thread)
    assert view["agent"]["kind"] == "rag" and view["exchanges"][0]["mode"] is None

    refused = [
        send(carole, "question", QUESTION, thread=old_thread),
        carole.post("/api/agents/rag/stream", json={"message": QUESTION, "thread_id": thread}),
        send(desk_of(desk, ForgeWorker(), desk.alice), "direct", "Bonjour", thread=thread),
        send(carole, "direct", "Bonjour", thread=str(uuid.uuid4())),
        chosen(carole, "Bonjour", thread_id=old_thread),
    ]
    for response in refused:
        assert (response.status_code, response.json()["code"]) == (404, "conversation_not_found")
    unknown = carole.post("/api/agents/forge/stream", json={"message": "Bonjour"})
    assert (unknown.status_code, unknown.json()["code"]) == (404, "agent_not_found")
    whole = carole.post("/api/agents/rag/invoke", json={"message": QUESTION, "forge": True})
    assert whole.json()["code"] == "forge_needs_stream"
    guest = desk_of(desk, ForgeWorker(), desk.dave)
    assert send(guest, "direct", "Bonjour").status_code == 403


def test_a_direct_answer_is_not_kept_when_it_fails(desk: World) -> None:
    def broken(messages: object) -> str:
        raise RuntimeError("secret detail")

    carole = desk_of(desk, ForgeWorker(direct=broken))
    events = events_of(send(carole, "direct", "Bonjour", bases=[]))
    assert data_of(events, "error")["code"] == "agent_error"
    assert "secret" not in str(events)
    thread = data_of(events, "metadata")["thread_id"]
    assert carole.get(f"/api/conversations/{thread}").status_code == 404


def test_a_direct_answer_has_its_chart_at_once_and_read_again(desk: World) -> None:
    """Spec 065, AC-3: said to come from the message, and never kept."""
    drawn = "Voici.\n\n| Mois | Ventes |\n| - | - |\n| Janvier | 120 000 |\n| Février | 95 000 |"
    carole = desk_of(desk, ForgeWorker(direct=lambda messages: drawn))
    asked = "Fais un graphique : janvier 120000, février 95000"
    thread, events = said(carole, "direct", asked, bases=[])
    (block,) = data_of(events, "blocks")["blocks"]
    assert (block["line"], block["state"], block["origin"]) == (3, "ready", "message")
    assert [name for name, _ in events][-2:] == ["blocks", "done"]
    (turn,) = view_of(carole, thread)["exchanges"]
    assert turn["answer"]["blocks"] == [block]

    # The numbers of an earlier message are still the person's.
    _, events = said(carole, "direct", "Montre-le en courbe", bases=[], thread=thread)
    (again,) = data_of(events, "blocks")["blocks"]
    assert again["origin"] == "message"
    assert view_of(carole, thread)["exchanges"][1]["answer"]["blocks"] == [again]


def test_deleting_a_discussion_takes_everything(desk: World) -> None:
    """AC-2, FR-21."""
    carole = desk_of(desk, ForgeWorker())
    thread, _ = said(carole, "analysis", "Compare", bases=[desk.contrats])
    said(carole, "mission", "Un rapport", thread=thread)
    said(carole, "question", QUESTION, thread=thread)
    assert carole.delete(f"/api/conversations/{thread}").status_code == 204
    for table in ("conversations", "analyses", "missions", "conversation_messages"):
        assert desk.query(desk.acme, f"SELECT count(*) AS n FROM {table}") == [{"n": 0}], table
