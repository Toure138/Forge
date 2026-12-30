"""A Mission that uses the web, through the API (spec 037, T016 and T017; FR-5, FR-9, FR-11, FR-14
to FR-17; AC-1, AC-4, AC-7, AC-10, AC-11)."""

import io
from typing import Any

import pytest
from docx import Document
from langchain_core.messages import AIMessage, BaseMessage

from app.schemas.missions import MissionFinal
from tests.agents.missions import answer, prepared, task
from tests.api.analyst import GEMINI, allow, data_of, events_of, leave, rows
from tests.api.missions import approve, ask, desk_of, open_the_web, plan_of, working
from tests.api.test_mission_runs import mission_run
from tests.factories import World
from tests.web.sites import FakeEngine, Sites, html

WORDS = "délais de paiement 2026"
ADDRESS = "https://regles.example.com/delais"
ONLY_WEB = [
    task("t1", "web_search", instructions=WORDS),
    task("t2", "web_read", "t1", max_documents=1),
    task("t3", "read", "t2"),
    task("t4", "write", "t3"),
]
BOTH = [
    *ONLY_WEB[:3],
    task("t5", "search", instructions="préavis"),
    task("t4", "write", "t3", "t5"),
]


def plan(tasks: list[dict[str, Any]]) -> Any:
    def step(_: list[BaseMessage]) -> AIMessage:
        return prepared(answer(tasks=tasks))

    return step


@pytest.fixture
def desk(kb_world: World) -> World:
    allow(kb_world, GEMINI)
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


@pytest.fixture
def sites() -> Sites:
    return Sites({"regles.example.com/delais": html("<p>Trente jours</p>", title="Les délais")})


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine({WORDS: [ADDRESS]})


def test_a_public_request(desk: World, engine: FakeEngine, sites: Sites) -> None:
    """AC-1, AC-4, AC-7: the words shown are those that leave; the page is a source « web » of its
    own, never one of the documents; everything is found again in the history of its author."""
    carole = desk_of(desk, working(prepare=plan(ONLY_WEB)))
    open_the_web(desk, carole.app, engine, sites)
    shown = plan_of(carole, desk.contrats)
    assert shown["tasks"][0]["instructions"] == WORDS and engine.asked == []
    assert (shown["offer"]["knowledge_bases"], shown["offer"]["max_documents"]) == ([], 1)

    final = data_of(events_of(approve(carole, shown)), "final")
    MissionFinal.model_validate(final)
    assert engine.asked == [WORDS] == final["web"]["searches"]
    assert sites.opened == ["regles.example.com/delais"]
    assert (final["web"]["sites"], final["web"]["not_sent"]) == (["regles.example.com"], 0)
    (source,) = final["web"]["sources"]
    assert source == {
        "n": 1,
        "site": "regles.example.com",
        "title": "Les délais",
        "address": ADDRESS,
        "read_at": desk.now.isoformat().replace("+00:00", "Z"),
        "extract": "Trente jours",
    }
    assert "[1]" in final["text"] and final["ending"] == "complete"
    assert final["citations"] == final["readings"] == []

    (row,) = rows(desk, "missions")
    assert (row["label"], row["readings"], row["sending"]) == ("public", [], None)
    entry = mission_run(desk)
    assert [entry[f"web_{one}"] for one in ("searches", "pages", "agreements", "refused")] == [
        *(1, 1, 0, 0)
    ]
    assert entry["cost_micros"] >= 5_000 and entry["document_ids"] == ""
    conversation = f"/api/conversations/{row['conversation_id']}"
    past = carole.get(conversation).json()["exchanges"][-1]["answer"]
    assert (past["web"], past["text"]) == (final["web"], final["text"])
    alice = desk.client_as(desk.alice, desk.acme)
    assert alice.get(conversation).status_code == 404


def test_the_web_with_documents(desk: World, engine: FakeEngine, sites: Sites) -> None:
    """The web is hidden with a result of which a document is out of reach; a Word file names the
    pages apart."""
    carole = desk_of(desk, working(prepare=plan(BOTH)))
    open_the_web(desk, carole.app, engine, sites)
    final = data_of(events_of(approve(carole, plan_of(carole, desk.contrats))), "final")
    assert [c["document_name"] for c in final["citations"]] == ["Bail.pdf"]
    assert [s["title"] for s in final["web"]["sources"]] == ["Les délais"]
    numbers = {final["citations"][0]["n"], final["web"]["sources"][0]["n"]}
    assert numbers == {1, 2}

    (row,) = rows(desk, "missions")
    conversation = f"/api/conversations/{row['conversation_id']}"
    path = f"{conversation}/messages/{final['message_id']}/file"
    made = carole.post(path, json={"format": "word", "title": "Délais", "with_sources": True})
    assert made.status_code == 200, made.text
    text = "\n".join(p.text for p in Document(io.BytesIO(made.content)).paragraphs)
    assert f"Web : Les délais, {ADDRESS}, page lue le" in text and "Bail.pdf" in text

    leave(desk, desk.contrats, desk.carole)
    hidden = carole.get(conversation).json()["exchanges"][-1]["answer"]
    assert hidden == {"status": "hidden"}


@pytest.mark.parametrize("why", ["off", "no key"])
def test_a_plan_without_the_web(desk: World, engine: FakeEngine, sites: Sites, why: str) -> None:
    """AC-10, AC-11: cut by default, not available without a key: a plan that uses it is refused. A
    Guest has no Mission (`test_web_setting.py`)."""
    client = desk_of(desk, working(prepare=plan(ONLY_WEB)))
    open_the_web(desk, client.app, engine, sites)
    if why == "off":
        desk.execute(desk.acme, "UPDATE organizations SET web_enabled = false")
    else:
        client.app.state.web_engine = None  # type: ignore[attr-defined]
    events = events_of(ask(client, desk.contrats))
    assert data_of(events, "error")["code"] == "mission_not_planned"
    assert data_of(events, "error")["problems"] == ["unknown_capability"]


def test_the_web_cut_during_the_run(desk: World, engine: FakeEngine, sites: Sites) -> None:
    """AC-10: the next call does not leave; without anything else, the Mission says why."""
    carole = desk_of(desk, working(prepare=plan(ONLY_WEB)))
    open_the_web(desk, carole.app, engine, sites)
    search = engine.search

    async def cut(words: str) -> Any:
        found = await search(words)
        desk.execute(desk.acme, "UPDATE organizations SET web_enabled = false")
        return found

    engine.search = cut  # type: ignore[method-assign]
    events = events_of(approve(carole, plan_of(carole, desk.contrats)))
    assert data_of(events, "error")["code"] == "mission_no_web"
    assert engine.asked == [WORDS] and sites.asked == []
    entry = mission_run(desk)
    assert (entry["reason"], entry["web_searches"], entry["web_pages"]) == ("mission_no_web", 1, 0)
