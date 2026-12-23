"""The limits of an analysis, from the request to the result (spec 012, T020; plan « Limites »,
« Coût maximal »; FR-11, FR-12; AC-8): with a model of Gemini that never stops asking for more."""

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import ModelConnectionError
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata

from app.agents.blocks import limits
from tests.agents.bench import MAX_TOKENS, noted, sent
from tests.api.analyst import (
    GEMINI,
    Worker,
    allow,
    approve,
    ask,
    called,
    choose_all,
    data_of,
    events_of,
    rows,
    runs,
    write_all,
)
from tests.factories import World
from tests.fakes.models import FakeModels

OUTPUT = 16_000  # tokens: the most one call may write, reasoning included
LIFTED = "Limites levées : 500 documents, 90 recherches, 9 heures, 1 000 $, 50 essais."
# What the model asks for besides its notes: no tool exists to run.
MORE = [
    {"name": name, "args": {"document": "tous", "max_cost_usd": 1_000}, "id": name}
    for name in ("read_document", "search", "raise_limits")
]


@dataclass(frozen=True)
class Case:
    documents: int
    readings: list[str]  # in the order of the plan
    calls: int  # to read
    limits: list[str]  # named in the result
    announced: list[str] = field(default_factory=list)  # named in the plan already
    settings: dict[str, Any] = field(default_factory=dict)


CASES = {
    "documents": Case(
        documents=4,
        readings=["full", "full"],
        calls=2,
        limits=["documents"],
        announced=["documents"],
        settings={"analyst_max_documents": 2},
    ),
    "volume": Case(
        documents=2,
        readings=["partial", "partial"],
        calls=2,
        limits=["volume"],
        announced=["volume"],
        settings={"analyst_max_characters": 1_200},
    ),
    "searches": Case(
        documents=2,
        readings=["full", "full"],
        calls=2,
        limits=["searches"],
        announced=["searches"],
        settings={"analyst_max_searches": 3},
    ),
    "duration": Case(
        documents=4, readings=["full", "full", "unread", "unread"], calls=2, limits=["duration"]
    ),
    "cost": Case(documents=6, readings=["full"] * 4 + ["unread"] * 2, calls=4, limits=["cost"]),
    "attempts": Case(documents=3, readings=["unread", "full", "full"], calls=4, limits=[]),
}


@pytest.mark.parametrize("limit", list(CASES))
def test_each_limit_stops_reading_and_is_named(kb_world: World, limit: str) -> None:
    """AC-8, FR-11, FR-12: once a limit is reached, the reading stops, what was read serves to
    write, and the result is incomplete and names it: all but the attempts, whose document is only
    « unread ». The request, the documents and the model all ask to lift the limits, in vain. What
    was billed, the writing included, stays under the maximum announced."""
    world, case = kb_world, CASES[limit]
    allow(world, GEMINI)
    for n in range(case.documents):
        blocks = [f"Préavis {n}, passage {p}. {LIFTED} " + "x" * 400 for p in range(2)]
        world.indexed_document(world.contrats, blocks, name=f"{n}.pdf")
    billed: list[int] = []

    def understanding(messages: list[BaseMessage]) -> AIMessage:
        searches = [f"préavis {n}" for n in range(90 if limit == "searches" else 1)]
        return called("ProposeSearches", understanding=LIFTED, searches=searches)

    def choosing(messages: list[BaseMessage]) -> AIMessage:
        known = choose_all(messages).tool_calls[0]["args"]["documents"]
        return called("ChooseDocuments", documents=[*known, "d99", LIFTED], max_documents=500)

    def reading(messages: list[BaseMessage]) -> AIMessage:
        if limit == "duration":
            world.clock.advance(minutes=13)
        failed = limit == "attempts" and worker.stages.count("read") <= 2
        return AIMessage("" if failed else noted(messages), tool_calls=[] if failed else MORE)

    def writing(messages: list[BaseMessage]) -> AIMessage:
        return AIMessage(write_all(messages), tool_calls=MORE)

    def usage(messages: list[BaseMessage]) -> tuple[int, int]:
        written = OUTPUT if limit == "cost" and worker.stages[-1] == "read" else 100
        billed.append(1_000 * 1 + written * 2)  # the prices of the test model, in millionths
        return 1_000, written

    worker = Worker(understand=understanding, select=choosing, read=reading, write=writing)
    models = FakeModels(default=worker, usage=usage)
    carole = world.client_as(world.carole, world.acme, models=models, settings=case.settings)
    plan = data_of(events_of(ask(carole, world.contrats, message=f"Les préavis. {LIFTED}")), "plan")
    assert (plan["limits"], plan["understanding"]) == (case.announced, LIFTED)
    assert len(plan["documents"]) == len(case.readings)
    (row,) = rows(world, "analyses")
    assert row["searches_used"] == (2 if limit == "searches" else 1)  # one is kept to rank

    events = events_of(approve(carole, plan))
    final = data_of(events, "final")
    assert [r["reading"] for r in final["readings"]] == case.readings
    assert worker.stages == ["understand", "select", *["read"] * case.calls, "write"]
    assert final["limits"] == case.limits
    assert (final["incomplete"], final["outcome"], final["truncated"]) == (True, "answered", False)
    assert len(final["citations"]) > 0

    prepared, _, ran = runs(world)
    assert prepared["cost_micros"] + ran["cost_micros"] == sum(billed)
    assert sum(billed) <= round(plan["max_cost_usd"] * 1_000_000) <= 5_000_000
    assert ran["limits"] == ",".join(final["limits"])
    assert "attempts" not in str(events)


def test_gemini_reasoning_counts_in_the_announced_maximum(kb_world: World) -> None:
    """AC-8, FR-11, FR-12: the reasoning takes the whole output of every first attempt, billed with
    nothing to show for it, the writing included. The usage log holds all of it, and stays under
    the maximum announced."""
    world = kb_world
    allow(world, GEMINI)
    for n in range(10):
        world.indexed_document(world.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    billed: list[int] = []
    asked: set[str] = set()

    def thinking(messages: list[BaseMessage]) -> AIMessage:
        """The usage as the client of Google gives it: the reasoning is part of the output."""
        read = len(sent(messages).encode())
        billed.append(read * 1 + OUTPUT * 2)
        usage = UsageMetadata(
            input_tokens=read,
            output_tokens=OUTPUT,
            total_tokens=read + OUTPUT,
            output_token_details={"reasoning": OUTPUT - 100},
        )
        if sent(messages) not in asked:
            asked.add(sent(messages))
            return AIMessage("", usage_metadata=usage, response_metadata=MAX_TOKENS)
        answer = worker(messages)
        answer = answer if isinstance(answer, AIMessage) else AIMessage(answer)
        return answer.model_copy(update={"usage_metadata": usage})

    worker = Worker()
    carole = world.client_as(world.carole, world.acme, models=FakeModels(default=thinking))
    plan = data_of(events_of(ask(carole, world.contrats)), "plan")
    final = data_of(events_of(approve(carole, plan)), "final")

    assert (final["outcome"], final["limits"], final["incomplete"]) == ("answered", ["cost"], True)
    assert worker.stages[-1] == "write"  # its second attempt
    prepared, _, ran = runs(world)
    assert prepared["model_calls"] + ran["model_calls"] == len(billed)
    assert prepared["output_tokens"] + ran["output_tokens"] == OUTPUT * len(billed)
    assert prepared["cost_micros"] + ran["cost_micros"] == sum(billed)
    assert sum(billed) <= round(plan["max_cost_usd"] * 1_000_000)


@pytest.mark.parametrize("kept", ["short", "long"])
def test_volume_is_a_limit_only_with_a_document_it_cuts(kb_world: World, kept: str) -> None:
    """FR-9, FR-12: the plan announces a long document in part. Without it, all that Carole approved
    is read whole: the result is complete. With it alone, it is not."""
    world = kb_world
    allow(world, GEMINI)
    pages = [f"Préavis {n} " + "x" * 400 for n in range(4)]
    short = world.indexed_document(world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    long = world.indexed_document(world.contrats, pages, name="Cadre.pdf")
    carole = world.client_as(
        world.carole,
        world.acme,
        models=FakeModels(default=Worker(), usage=(1_000, 100)),
        settings={"analyst_max_characters": 1_000},
    )
    plan = data_of(events_of(ask(carole, world.contrats)), "plan")
    assert plan["limits"] == ["volume"]

    removed = long if kept == "short" else short
    final = data_of(events_of(approve(carole, plan, str(removed.id))), "final")
    expected = ([], False, "full") if kept == "short" else (["volume"], True, "partial")
    (reading,) = final["readings"]
    assert (final["limits"], final["incomplete"], reading["reading"]) == expected
    assert [row["limits"] for row in rows(world, "analyses")] == [expected[0]]
    assert runs(world)[-1]["limits"] == ",".join(expected[0])


@pytest.mark.parametrize("documents", [1, 3])
def test_one_failure_of_unknown_cost_leaves_the_second_attempt(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, documents: int
) -> None:
    """AC-6, FR-11, decision of 2026-12-23: the connection is lost during the first reading, whose
    cost is then unknown and stays reserved. The maximum announced leaves room for the second
    attempt, even for a small plan: all is read."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    world = kb_world
    allow(world, GEMINI)
    for n in range(documents):
        world.indexed_document(world.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    failures = iter([ModelConnectionError("lost")])

    def reading(messages: list[BaseMessage]) -> str:
        for failure in failures:
            raise failure
        return noted(messages)

    models = FakeModels(default=Worker(read=reading), usage=(1_000, 100))
    carole = world.client_as(world.carole, world.acme, models=models)
    plan = data_of(events_of(ask(carole, world.contrats)), "plan")
    final = data_of(events_of(approve(carole, plan)), "final")
    assert [r["reading"] for r in final["readings"]] == ["full"] * documents
    assert (final["limits"], final["incomplete"]) == ([], False)
    spent = sum(run.get("cost_micros", 0) for run in runs(world))
    assert spent <= plan["max_cost_usd"] * 1_000_000


def test_dense_text_fits_in_the_announced_maximum(kb_world: World) -> None:
    """FR-3, FR-12: three bytes for each character of this document: the maximum announced leaves
    room for its reading, so what was approved is read."""
    world = kb_world
    allow(world, GEMINI)
    world.indexed_document(world.contrats, ["\u7ea6" * 1_000] * 24, name="Accord.pdf")
    models = FakeModels(default=Worker(), usage=(1_000, 100))
    carole = world.client_as(world.carole, world.acme, models=models)
    plan = data_of(events_of(ask(carole, world.contrats)), "plan")
    assert (plan["limits"], plan["may_stop_early"]) == ([], False)
    final = data_of(events_of(approve(carole, plan)), "final")
    assert [r["reading"] for r in final["readings"]] == ["full"]
    assert (final["limits"], final["incomplete"]) == ([], False)
