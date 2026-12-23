"""An approved analysis through the API (spec 012, T018 and T019; plan « Lecture et rédaction »,
« Arrêt et déconnexion », « Événements SSE », « Journal d'usage »): what is read, shown, recorded
and logged, whatever its end."""

import asyncio
import json
import re
import threading
import time
import uuid
from datetime import timedelta
from typing import Any

import anyio
import pytest
from fastapi import FastAPI
from langchain_core.exceptions import ModelAuthenticationError
from langchain_core.messages import BaseMessage

from app.agents.blocks import limits
from app.schemas.analyses import AnalysisFinal
from tests.agents.bench import noted, sent
from tests.api.analyst import (
    CLAUDE,
    GEMINI,
    GEMINI_REF,
    REQUEST,
    Page,
    Step,
    Worker,
    allow,
    approve,
    ask,
    data_of,
    events_of,
    leave,
    names,
    rows,
    runs,
    write_all,
)
from tests.api.test_model_usage_log import WAIT_SECONDS
from tests.conftest import create_test_app
from tests.factories import World
from tests.fakes.models import FakeModels, gemini_refusal

CANARY = "canari-zorglub"


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """`kb_world` with Gemini as the model of Acme, Claude allowed too, and no pause before a second
    attempt."""
    allow(kb_world, GEMINI, CLAUDE)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return kb_world


def short(chunk_id: Any) -> str:
    return f"[{chunk_id.hex[:8]}]"


def analysis(world: World, result: str = "completed", **details: Any) -> dict[str, Any]:
    """The entry of an analysis; its calls and its usage are given by each test."""
    outcome = {"completed": "success", "stopped": "denied"}.get(result, "error")
    return {
        "action": "agent.run",
        "outcome": outcome,
        "by": world.carole.id,
        "stage": "analysis",
        "model_id": GEMINI,
        "provider": "google_genai",
        "mode": "stream",
        "result": result,
        "knowledge_base_ids": str(world.contrats.id),
        "limits": "",
        **details,
    }


# --- T018: the approval and the analysis ---


def test_removed_document_never_reaches_the_model(desk: World) -> None:
    """AC-2, FR-4, FR-5, FR-7, FR-24: Carole removes a document and approves: the three others are
    read, in the order of the plan, nothing of the one removed is sent, even though the model asks
    for it and cites it; the exchange is recorded before the result is shown, and logged."""
    documents = {
        name: desk.indexed_document(desk.contrats, [f"Préavis {name} FIN-{name}"], name=name)
        for name in ("Un.pdf", "Deux.pdf", "Trois.pdf", "Retiré.pdf")
    }
    removed = documents["Retiré.pdf"]
    held: list[int] = []

    def reading(messages: list[BaseMessage]) -> str:
        held.append(carole.app.state.engine.pool.checkedout())  # type: ignore[attr-defined]
        wanted = f"Lis {removed.id} {short(removed.chunks[0])}"
        return f"{noted(messages)}\n{wanted}\n{noted(messages)} {short(removed.chunks[0])}"

    def writing(messages: list[BaseMessage]) -> str:
        assert rows(desk, "conversation_messages") == []
        return f"{write_all(messages)}\n- Retiré {short(removed.chunks[0])}"

    models = FakeModels(default=Worker(read=reading, write=writing), usage=(1_000, 100))
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    plan_events = events_of(ask(carole, desk.contrats))
    plan = data_of(plan_events, "plan")
    prepared = len(models.received)
    events = events_of(approve(carole, plan, str(removed.id)))

    kept = [d["document_id"] for d in plan["documents"] if d["document_id"] != str(removed.id)]
    assert names(events) == ["metadata", "read", "read", "read", "write", "verify", "final", "done"]
    assert data_of(events, "metadata") == {
        "thread_id": data_of(plan_events, "metadata")["thread_id"],
        "model": GEMINI_REF,
    }
    given = [sent(messages) for messages in models.received[prepared:]]
    names_by_id = {str(document.id): name for name, document in documents.items()}
    assert [f"FIN-{names_by_id[i]}" in text for i, text in zip(kept, given[:3], strict=True)] == [
        True
    ] * 3
    assert len(given) == 4
    assert "Retiré.pdf" not in "".join(given)
    assert held == [0, 0, 0]

    final = data_of(events, "final")
    AnalysisFinal.model_validate(final)
    assert final["outcome"] == "answered"
    assert final["readings"] == [{"document_id": i, "reading": "full"} for i in kept]
    assert (final["limits"], final["incomplete"], final["truncated"]) == ([], False, False)
    assert {citation["document_id"] for citation in final["citations"]} == set(kept)
    messages = {m["role"]: m for m in rows(desk, "conversation_messages")}
    assert final["message_id"] == str(messages["assistant"]["id"])
    assert messages["user"]["content"] == REQUEST
    assert messages["assistant"]["content"] == final["text"]
    (row,) = rows(desk, "analyses")
    assert (row["status"], row["message_id"]) == ("completed", messages["assistant"]["id"])
    readings = {str(r["document_id"]): r["reading"] for r in rows(desk, "analysis_documents")}
    assert readings == {str(removed.id): "removed", **dict.fromkeys(kept, "full")}

    _, decided, ran = runs(desk)
    assert decided == {
        "action": "agent.plan_decided",
        "outcome": "success",
        "by": desk.carole.id,
        "decision": "approved",
        "model_id": GEMINI,
        "provider": "google_genai",
        "documents_kept": 3,
        "documents_removed": 1,
    }
    assert ran == analysis(
        desk,
        model_calls=4,
        input_tokens=4_000,
        output_tokens=400,
        cost_micros=4_800,
        document_ids=",".join(kept),
        citations_kept=3,
        citations_removed=4,  # noted three times, then cited once more
    )


@pytest.mark.parametrize("valid", [True, False], ids=["one valid", "none valid"])
def test_only_read_and_readable_passages_are_cited(desk: World, valid: bool) -> None:
    """AC-5, FR-8, FR-24: a passage read, one never read and one that became unreadable while the
    model was writing: only the first citation remains, and opens. Without any, the usual outcome
    takes the place of the text."""
    other = desk.kb("Autre", desk.acme, "standard", members={desk.carole: "owner"})
    read = desk.indexed_document(desk.contrats, ["Préavis de trois mois"], name="Lu.pdf")
    never = desk.indexed_document(desk.contrats, ["Préavis jamais lu"], name="Jamais.pdf")
    lost = desk.indexed_document(other, ["Préavis de deux mois"], name="Perdu.pdf")

    def writing(messages: list[BaseMessage]) -> str:
        leave(desk, other, desk.carole)
        cited = [never, lost, *([read] if valid else [])]
        return "\n".join(f"- Affirmation {short(document.chunks[0])}" for document in cited)

    models = FakeModels(default=Worker(write=writing), usage=(1_000, 100))
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    asked = events_of(ask(carole, desk.contrats, other))
    plan = data_of(asked, "plan")
    final = data_of(events_of(approve(carole, plan, str(never.id))), "final")

    readings = {r["document_id"]: r["reading"] for r in final["readings"]}
    assert readings == {str(read.id): "full", str(lost.id): "unread"}
    assert final["incomplete"] is True
    entry = runs(desk)[-1]
    assert (entry["citations_kept"], entry["citations_removed"]) == (int(valid), 2)
    if not valid:
        assert (final["outcome"], final["text"], final["citations"]) == ("no_source", "", [])
        return
    (citation,) = final["citations"]
    assert (citation["n"], citation["document_id"]) == (1, str(read.id))
    assert final["text"] == "- Affirmation\n- Affirmation\n- Affirmation [1]"
    thread_id = data_of(asked, "metadata")["thread_id"]
    path = f"/api/conversations/{thread_id}/messages/{final['message_id']}/citations"
    opened = carole.get(f"{path}/1").json()
    assert (opened["status"], opened["citation"]["text"]) == ("available", "Préavis de trois mois")
    assert carole.get(f"{path}/2").json()["code"] == "citation_not_found"


def test_long_and_failing_documents_are_reported(desk: World) -> None:
    """AC-6, FR-9, FR-11: a document too long is « partial » in the plan and in the result, one
    whose reading fails twice is « unread » without a reason, and the others are used."""
    good = desk.indexed_document(desk.contrats, ["Préavis de trois mois"], name="Bon.pdf")
    failing = desk.indexed_document(desk.contrats, ["Préavis illisible"], name="Panne.pdf")
    pages = [f"Préavis {n} " + "x" * 1_480 for n in range(8)]
    long = desk.indexed_document(desk.contrats, pages, name="Long.pdf")
    attempts: list[str] = []

    def reading(messages: list[BaseMessage]) -> str:
        if "Panne.pdf" in sent(messages):
            attempts.append("Panne.pdf")
            return ""
        return noted(messages)

    models = FakeModels(default=Worker(read=reading), usage=(1_000, 100))
    settings = {"analyst_max_characters": 5_000}
    carole = desk.client_as(desk.carole, desk.acme, models=models, settings=settings)
    plan = data_of(events_of(ask(carole, desk.contrats)), "plan")
    assert {d["document_id"]: d["partial"] for d in plan["documents"]} == {
        str(good.id): False,
        str(failing.id): False,
        str(long.id): True,
    }
    final = data_of(events_of(approve(carole, plan)), "final")

    expected = {str(good.id): "full", str(failing.id): "unread", str(long.id): "partial"}
    order = [d["document_id"] for d in plan["documents"]]
    assert final["readings"] == [{"document_id": i, "reading": expected[i]} for i in order]
    assert (final["limits"], final["incomplete"]) == (["volume"], True)
    cited = {citation["document_id"] for citation in final["citations"]}
    assert cited == {str(good.id), str(long.id)}
    assert len(attempts) == 2
    entry = runs(desk)[-1]
    assert entry["limits"] == "volume"
    assert set(entry["document_ids"].split(",")) == {str(good.id), str(long.id)}
    assert entry["model_calls"] == len(models.received) - 2


def test_calls_refused_by_the_provider_are_not_counted(desk: World) -> None:
    """AC-6, FR-11, decision of 2026-12-23: Gemini refuses twice (HTTP 429) to read the first
    document: it is « unread », the others are read and the result comes. What was refused is not
    billed: it neither uses up the maximum announced nor hides the usage of the other calls."""
    for name in ("1.pdf", "2.pdf", "3.pdf"):
        desk.indexed_document(desk.contrats, [f"Préavis {name}"], name=name)
    refused: list[str] = []

    def reading(messages: list[BaseMessage]) -> str:
        (name,) = re.findall(r'<document name="([^"]+)"', sent(messages))
        if not refused or name == refused[0]:
            refused.append(name)
            raise gemini_refusal(429)
        return noted(messages)

    models = FakeModels(default=Worker(read=reading), usage=(1_000, 100))
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    plan = data_of(events_of(ask(carole, desk.contrats)), "plan")
    final = data_of(events_of(approve(carole, plan)), "final")

    assert [r["reading"] for r in final["readings"]] == ["unread", "full", "full"]
    assert (final["outcome"], final["limits"], final["incomplete"]) == ("answered", [], True)
    assert refused == [plan["documents"][0]["name"]] * 2
    entry = runs(desk)[-1]
    billed = {"input_tokens": 3_000, "output_tokens": 300, "cost_micros": 3_600}
    assert {key: entry[key] for key in billed} == billed
    assert (entry["model_calls"], entry["limits"]) == (5, "")


def eventually(condition: Any) -> bool:
    """`condition` met soon, seen from the thread of a fake model."""
    until = time.monotonic() + WAIT_SECONDS / 3
    while not condition() and time.monotonic() < until:
        time.sleep(0.01)
    return bool(condition())


async def test_progress_is_shown_before_each_document(desk: World) -> None:
    """AC-9, FR-14: the page shows how many documents are read out of the total BEFORE the model
    is given the next one; the writing too is announced first. The stream only opens once the
    approval is committed (plan « Accord »)."""
    for n in range(3):
        desk.indexed_document(desk.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    seen: list[bool] = []

    def reading(messages: list[BaseMessage]) -> str:
        step = f'"documents_read": {len(seen)}, "documents_total": 3'
        seen.append(eventually(lambda: step in page.text))
        return noted(messages)

    def writing(messages: list[BaseMessage]) -> str:
        seen.append(eventually(lambda: '{"step": "write"}' in page.text))
        return write_all(messages)

    committed: list[Any] = []

    def on_message(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            (row,) = rows(desk, "analyses")
            committed.append((row["status"], runs(desk)[-1].get("decision")))
            assert committed == [("running", "approved")]

    models = FakeModels(default=Worker(read=reading, write=writing), usage=(1_000, 100))
    app = create_test_app(desk.clock, desk.fake_google, models=models, embedder=desk.embedder)
    async with app.router.lifespan_context(app):
        body = {"message": REQUEST, "knowledge_base_ids": [str(desk.contrats.id)]}
        page = await Page(app, desk, "/api/agents/analyst/stream", body).read()
        plan = data_of(page.events, "plan")
        page = Page(
            app,
            desk,
            f"/api/analyses/{plan['analysis_id']}/approve",
            {"document_ids": [d["document_id"] for d in plan["documents"]]},
            on_message=on_message,
        )
        await page.read()

    assert seen == [True] * 4
    assert names(page.events)[-4:] == ["write", "verify", "final", "done"]
    assert committed == [("running", "approved")]


def test_announced_maximum_is_the_one_kept(desk: World) -> None:
    """FR-3, FR-11: far below the limit of the platform, the maximum shown with the plan stops the
    reading: here the model never tells what it used, so each call keeps its reservation. The two
    entries of the usage log add up to it at most."""
    for n in range(3):
        desk.indexed_document(desk.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    carole = desk.client_as(desk.carole, desk.acme, models=FakeModels(default=Worker()))
    plan = data_of(events_of(ask(carole, desk.contrats)), "plan")
    assert plan["max_cost_usd"] < 1
    final = data_of(events_of(approve(carole, plan)), "final")
    assert (final["limits"], final["incomplete"]) == (["cost"], True)
    prepared, _, ran = runs(desk)
    assert prepared["cost_micros"] + ran["cost_micros"] <= plan["max_cost_usd"] * 1_000_000
    assert (ran["limits"], ran["input_tokens"], ran["output_tokens"]) == ("cost", None, None)


FAILURES = {
    "key_refused": ("model_unavailable", "provider_error", 0),
    "nothing_read": ("agent_error", "agent_error", 0),
    "nothing_written": ("agent_error", "agent_error", 2),
    "too_late_to_write": ("agent_error", "agent_error", 2),
    "graph_broken": ("agent_error", "agent_error", 0),
    "model_forbidden": ("analysis_model_not_allowed", "stopped", 1),
    "bases_lost": ("analysis_access_lost", "stopped", 1),
}


@pytest.mark.parametrize("case", list(FAILURES))
def test_failed_analysis_is_explained_without_a_result(
    desk: World, case: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-16, FR-18, FR-24, C2: one `error` event with a closed code, no result, the analysis over,
    one entry in the usage log, and the text of the exception nowhere. Another one can start."""
    for n in range(2):
        desk.indexed_document(desk.contrats, [f"Préavis {n}"], name=f"{n}.pdf")

    def reading(messages: list[BaseMessage]) -> str:
        match case:
            case "key_refused":
                raise ModelAuthenticationError(CANARY)
            case "nothing_read":
                return ""
            case "model_forbidden":
                allow(desk, CLAUDE)
            case "bases_lost":
                leave(desk, desk.contrats, desk.carole)
            case "too_late_to_write" if worker.stages.count("read") == 2:
                desk.clock.advance(minutes=31)
        return noted(messages)

    worker = Worker(read=reading)
    if case == "nothing_written":
        worker.steps["write"] = lambda messages: ""
    models = FakeModels(default=worker, usage=(1_000, 100))
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    plan = data_of(events_of(ask(carole, desk.contrats)), "plan")
    if case == "graph_broken":

        def broken(*args: Any) -> Any:
            raise RuntimeError(CANARY) from ValueError(CANARY)

        monkeypatch.setattr(carole.app.state.registry, "get", broken)  # type: ignore[attr-defined]
    response = approve(carole, plan)

    code, result, read = FAILURES[case]
    events = events_of(response)
    assert names(events)[-2:] == ["error", "done"]
    assert "final" not in names(events)
    assert data_of(events, "error")["code"] == code
    (row,) = rows(desk, "analyses")
    assert (row["status"], row["lease_expires_at"], row["message_id"]) == ("failed", None, None)
    assert row["finished_at"] is not None
    assert rows(desk, "conversation_messages") == []
    _, decided, entry = runs(desk)
    assert decided["decision"] == "approved"
    assert (entry["result"], entry["stage"]) == (result, "analysis")
    assert entry["outcome"] == ("denied" if result == "stopped" else "error")
    assert entry.get("reason") == (code if result == "stopped" else None)
    assert len(list(filter(None, entry["document_ids"].split(",")))) == read
    assert entry["limits"] == ("duration" if case == "too_late_to_write" else "")
    assert "citations_kept" not in entry
    assert CANARY not in response.text + caplog.text + str(desk.audit(desk.acme))


# --- T019: the end decided by the person ---


class Blocked:
    """A step of the fake model that waits, once asked, until it is released."""

    def __init__(self, step: Step) -> None:
        self._step = step
        self.entered, self.release = threading.Event(), threading.Event()

    def __call__(self, messages: list[BaseMessage]) -> Any:
        self.entered.set()
        self.release.wait(timeout=WAIT_SECONDS)
        return self._step(messages)

    async def reached(self) -> None:
        assert await asyncio.to_thread(self.entered.wait, WAIT_SECONDS)


async def approval_page(app: FastAPI, world: World, **options: Any) -> tuple[str, Page]:
    """The path of an analysis waiting for its approval, and the page about to approve it."""
    body = {"message": REQUEST, "knowledge_base_ids": [str(world.contrats.id)]}
    plan = data_of(
        (await Page(app, world, "/api/agents/analyst/stream", body).read()).events, "plan"
    )
    path = f"/api/analyses/{plan['analysis_id']}"
    kept = {"document_ids": [d["document_id"] for d in plan["documents"]]}
    return path, Page(app, world, f"{path}/approve", kept, **options)


def assert_interrupted(world: World, **usage: Any) -> None:
    """The analysis is over without a result, and its end is logged once."""
    (row,) = rows(world, "analyses")
    assert (row["status"], row["lease_expires_at"], row["message_id"]) == (
        "interrupted",
        None,
        None,
    )
    assert row["finished_at"] is not None
    assert rows(world, "conversation_messages") == []
    (entry,) = runs(world)[2:]
    expected = analysis(world, "interrupted", **usage)
    assert {key: entry[key] for key in expected} == expected
    assert "citations_kept" not in entry


@pytest.mark.parametrize("stage", ["read", "write"])
@pytest.mark.parametrize("how", ["stop", "close", "stop and close", "cancel"])
async def test_stop_and_disconnect_end_the_analysis(desk: World, stage: str, how: str) -> None:
    """AC-9, FR-14, FR-24: Carole stops, closes the page, or both, while the model reads or writes;
    or the server cancels the whole request. No call to the model follows, nothing is recorded, and
    « interrupted » is logged, once. A stop works although the stream stays open, and closing it
    does not wait for the call in progress."""
    for n in range(2):
        desk.indexed_document(desk.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    worker = Worker()
    blocked = worker.steps[stage] = Blocked(worker.steps[stage])
    models = FakeModels(default=worker, usage=(1_000, 100))
    app = create_test_app(desk.clock, desk.fake_google, models=models, embedder=desk.embedder)
    async with app.router.lifespan_context(app):
        path, page = await approval_page(app, desk)
        with anyio.CancelScope() as server:
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(page.read)
                try:
                    await blocked.reached()
                    if "stop" in how:
                        stopped = await Page(app, desk, f"{path}/stop").read()
                        assert (stopped.status, stopped.text) == (204, "")
                    if "close" in how:
                        page.closed.set()
                        await page.over.wait()  # while the model still thinks
                    if how == "cancel":
                        server.cancel()
                finally:
                    blocked.release.set()

        assert "event: final" not in page.text
        if how == "stop":
            assert data_of(page.events, "error")["code"] == "analysis_stopped"
            assert names(page.events)[-1] == "done"
        known = how == "stop"  # the call that was cut never told what it used
        calls = 1 if stage == "read" else 3
        usage = {"input_tokens": 1_000 * calls, "output_tokens": 100 * calls} if known else {}
        assert_interrupted(desk, model_calls=calls, **usage)

        again = await Page(app, desk, f"{path}/stop").read()
        assert again.status == 204
    assert_interrupted(desk)
    prepared = ["understand", "select"]
    assert worker.stages == prepared + (["read"] if stage == "read" else ["read", "read", "write"])


async def test_stop_changes_nothing_once_the_analysis_is_over(desk: World) -> None:
    """Plan « Contrat API »: 204 all the same, and the result stays; 404 for an analysis that does
    not exist."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    models = FakeModels(default=Worker(), usage=(1_000, 100))
    app = create_test_app(desk.clock, desk.fake_google, models=models, embedder=desk.embedder)
    async with app.router.lifespan_context(app):
        path, page = await approval_page(app, desk)
        await page.read()
        logged = runs(desk)
        assert (await Page(app, desk, f"{path}/stop").read()).status == 204
        unknown = await Page(app, desk, f"/api/analyses/{uuid.uuid4()}/stop").read()
    assert (unknown.status, json.loads(unknown.text)["code"]) == (404, "conversation_not_found")
    assert [row["status"] for row in rows(desk, "analyses")] == ["completed"]
    assert runs(desk) == logged


async def test_analysis_cut_before_its_first_event_is_over(desk: World) -> None:
    """The person went away between the approval and the first event: the analysis does not stay
    « running », and nothing was read."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    worker = Worker()
    models = FakeModels(default=worker, usage=(1_000, 100))
    app = create_test_app(desk.clock, desk.fake_google, models=models, embedder=desk.embedder)

    def gone(message: dict[str, Any]) -> None:
        raise OSError("the client went away")

    async with app.router.lifespan_context(app):
        _, page = await approval_page(app, desk, on_message=gone)
        with pytest.raises(BaseException):  # noqa: B017 - whatever the server makes of it
            await page.read()
    assert_interrupted(desk, model_calls=0, input_tokens=0, output_tokens=0, document_ids="")
    assert worker.stages == ["understand", "select"]
