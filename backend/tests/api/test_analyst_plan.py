"""The plan of the Analyst through the API (spec 012, T017 to T019; plan « Préparation »,
« Accord », « Événements SSE », « Journal d'usage »): how it is prepared and shown, then approved
or refused."""

import json
import re
import threading
import uuid
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelRateLimitError
from langchain_core.messages import BaseMessage

from app.agents.blocks import limits
from app.schemas.analyses import AnalysisFinal, AnalysisPlan
from tests.agents.bench import noted, sent
from tests.api.analyst import (
    CLAUDE,
    GEMINI,
    GEMINI_REF,
    REQUEST,
    UNDERSTANDING,
    Worker,
    allow,
    approve,
    ask,
    called,
    choose_all,
    data_of,
    events_of,
    leave,
    names,
    rows,
    runs,
)
from tests.api.test_model_usage_log import WAIT_SECONDS
from tests.api.test_rag_agent import stream_until_disconnect
from tests.conftest import create_test_app
from tests.factories import SeededFile, World
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels

PREPARATION = ["metadata", "understand", "search", "select"]
CANARY = "canari-zorglub"


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """`kb_world` with Gemini as the model of Acme, Claude allowed too, and no pause before a second
    attempt."""
    allow(kb_world, GEMINI, CLAUDE)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return kb_world


def preparation(world: World, result: str = "completed", **details: Any) -> dict[str, Any]:
    """The entry of a preparation of two calls."""
    return {
        "action": "agent.run",
        "outcome": "success" if result == "completed" else "error",
        "by": world.carole.id,
        "stage": "preparation",
        "model_id": GEMINI,
        "provider": "google_genai",
        "mode": "stream",
        "result": result,
        "knowledge_base_ids": str(world.contrats.id),
        "model_calls": 2,
        "input_tokens": 2_000,
        "output_tokens": 200,
        "cost_micros": 2_400,
        **details,
    }


# --- T017: the preparation ---


def test_plan_shows_everything_and_refusal_calls_nothing(desk: World) -> None:
    """AC-1, FR-3, FR-4, FR-14, FR-24: the plan holds what was understood, the documents, those read
    in part, the model and its provider, the maximum cost. Nothing but names and extracts was given
    to the model, the plan waits in the database as shown, and the usage is logged. Once Carole
    refuses it, no call to the model follows, and it can be answered no more."""
    short = [
        desk.indexed_document(desk.contrats, [f"Préavis du contrat {n}"], name=f"{n}.pdf")
        for n in range(3)
    ]
    pages = [f"Préavis {n} " + "x" * 1_480 + f" FIN{n}" for n in range(8)]
    long = desk.indexed_document(desk.contrats, pages, name="Long.pdf")
    desk.indexed_document(desk.rh, ["Préavis secret"], name="Salaires.pdf")
    held: list[int] = []

    def choose(messages: list[BaseMessage]) -> Any:
        held.append(carole.app.state.engine.pool.checkedout())  # type: ignore[attr-defined]
        return choose_all(messages)

    models = FakeModels(default=Worker(select=choose), usage=(1_000, 100))
    carole = desk.client_as(
        desk.carole, desk.acme, models=models, settings={"analyst_max_characters": 5_000}
    )
    events = events_of(ask(carole, desk.contrats))

    assert names(events) == [*PREPARATION, "plan", "done"]
    metadata, plan = data_of(events, "metadata"), data_of(events, "plan")
    assert metadata["model"] == GEMINI_REF
    AnalysisPlan.model_validate(plan)
    documents = {
        document["document_id"]: {k: v for k, v in document.items() if k != "document_id"}
        for document in plan["documents"]
    }
    assert documents == {
        str(long.id): {"name": "Long.pdf", "pages": 4, "planned_pages": 2, "partial": True},
        **{
            str(document.id): {
                "name": f"{n}.pdf",
                "pages": 1,
                "planned_pages": 1,
                "partial": False,
            }
            for n, document in enumerate(short)
        },
    }
    (row,) = rows(desk, "analyses")
    assert plan == {
        "analysis_id": str(row["id"]),
        "understanding": UNDERSTANDING,
        "documents": plan["documents"],
        "model": GEMINI_REF,
        "max_cost_usd": row["max_cost_micros"] / 1_000_000,
        "limits": ["volume"],
        "may_stop_early": False,
        "listing_incomplete": False,
        "expires_at": plan["expires_at"],
    }
    assert 0.1 < plan["max_cost_usd"] < 0.5
    assert (row["status"], row["request"], str(row["conversation_id"])) == (
        "pending",
        REQUEST,
        metadata["thread_id"],
    )
    assert rows(desk, "conversation_messages") == []

    assert models.default.stages == ["understand", "select"]  # type: ignore[union-attr]
    given = "".join(map(sent, models.received))
    assert "Long.pdf" in given and "FIN" not in given
    assert "Salaires" not in given + str(events) and "secret" not in given
    assert held == [0]
    assert runs(desk) == [preparation(desk)]

    path = f"/api/analyses/{plan['analysis_id']}/refuse"
    refusal = carole.post(path)
    assert (refusal.status_code, refusal.content) == (204, b"")
    assert len(models.received) == 2
    assert [row["status"] for row in rows(desk, "analyses")] == ["refused"]
    assert rows(desk, "conversation_messages") == []
    assert runs(desk)[1:] == [
        {
            "action": "agent.plan_decided",
            "outcome": "success",
            "by": desk.carole.id,
            "decision": "refused",
            "model_id": GEMINI,
            "provider": "google_genai",
            "documents_kept": 0,
            "documents_removed": 4,
        }
    ]
    for response in (carole.post(path), approve(carole, plan)):
        assert (response.status_code, response.json()["code"]) == (409, "plan_not_pending")
    unknown = carole.post(f"/api/analyses/{uuid.uuid4()}/refuse")
    assert (unknown.status_code, unknown.json()["code"]) == (404, "conversation_not_found")
    assert len(runs(desk)) == len(models.received) == 2


@pytest.mark.parametrize("case", ["empty_base", "none_chosen"])
def test_nothing_matching_gives_no_plan(desk: World, case: str) -> None:
    """AC-4, FR-6: the answer says so, without a plan nor a reading; it stays in the conversation,
    and the plan that waited there can no longer be approved."""
    models = FakeModels(default=Worker(), usage=(1_000, 100))
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    thread: dict[str, Any] = {}
    calls = 1
    if case == "none_chosen":
        desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
        thread["thread_id"] = data_of(events_of(ask(carole, desk.contrats)), "metadata")[
            "thread_id"
        ]
        models.default.steps["select"] = lambda _: called(  # type: ignore[union-attr]
            "ChooseDocuments", documents=[]
        )
        calls = 2
    events = events_of(ask(carole, desk.contrats, message="Et le loyer ?", **thread))

    assert names(events) == [*PREPARATION, "final", "done"]
    final = data_of(events, "final")
    AnalysisFinal.model_validate(final)
    messages = {m["role"]: m for m in rows(desk, "conversation_messages")}
    assert final == {
        "text": "",
        "outcome": "no_documents",
        "citations": [],
        "message_id": str(messages["assistant"]["id"]),
        "readings": [],
        "limits": [],
        "incomplete": False,
        "truncated": False,
        "blocks": [],
    }
    assert messages["user"]["content"] == "Et le loyer ?"
    statuses = [row["status"] for row in rows(desk, "analyses")]
    assert sorted(statuses) == (["empty"] if calls == 1 else ["abandoned", "empty"])
    assert rows(desk, "analysis_documents") == [] or calls == 2
    assert runs(desk)[-1] == preparation(
        desk,
        model_calls=calls,
        input_tokens=1_000 * calls,
        output_tokens=100 * calls,
        cost_micros=1_200 * calls,
    )


def test_guest_is_refused_and_logged(desk: World) -> None:
    """AC-10, FR-1: Dave (Guest) neither sees the Analyst nor uses it; each refusal is logged.
    Carole (Member) sees it."""
    dave = desk.client_as(desk.dave, desk.acme)
    base = {"knowledge_base_ids": str(desk.contrats.id)}
    for response in (
        dave.get("/api/agents"),
        dave.get("/api/agents/analyst/models", params=base),
        ask(dave, desk.contrats),
        ask(dave, desk.contrats, path="invoke"),
    ):
        assert (response.status_code, response.json()["code"]) == (403, "permission_denied")
    refused = [(e["actor_user_id"], e["action"], e["details"]) for e in desk.audit(desk.acme)]
    assert refused == [(desk.dave.id, "permission.denied", {"permission": "agents:use"})] * 4
    assert rows(desk, "conversations", desk.dave) == []

    carole = desk.client_as(desk.carole, desk.acme)
    assert "analyst" in [agent["name"] for agent in carole.get("/api/agents").json()]


def test_follow_up_is_understood_and_needs_a_new_plan(desk: World) -> None:
    """AC-19, FR-23: the next message is understood from the previous request, although it had no
    result; its own plan waits, the previous one does not any more, and the bases are the same."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois, pénalités de 5 %"])
    models = FakeModels(default=Worker(), usage=(1_000, 100))
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    first = events_of(ask(carole, desk.contrats))
    thread_id = data_of(first, "metadata")["thread_id"]
    second = events_of(ask(carole, message="Et pour les pénalités ?", thread_id=thread_id))

    assert data_of(second, "metadata") == data_of(first, "metadata")
    asked_first, _, asked_second, chosen = map(sent, models.received)
    assert "<exchange>" not in asked_first
    assert REQUEST in asked_second and "Et pour les pénalités ?" in asked_second
    assert REQUEST not in chosen  # the history only helps to understand
    waiting = {str(row["id"]): row["status"] for row in rows(desk, "analyses")}
    assert waiting == {
        data_of(first, "plan")["analysis_id"]: "abandoned",
        data_of(second, "plan")["analysis_id"]: "pending",
    }
    abandoned = {
        "action": "agent.plan_decided",
        "outcome": "success",
        "by": desk.carole.id,
        "decision": "abandoned",
        "model_id": GEMINI,
        "provider": "google_genai",
        "documents_kept": 0,
        "documents_removed": 1,
    }
    assert runs(desk) == [preparation(desk), abandoned, preparation(desk)]

    other = ask(carole, desk.rh, message="Et RH ?", thread_id=thread_id)
    assert (other.status_code, other.json()["code"]) == (409, "conversation_knowledge_bases_fixed")


def test_invoke_requires_approval(desk: World) -> None:
    """The Analyst has no full answer to give at once: nothing is created nor called."""
    models = FakeModels(default=Worker())
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    response = ask(carole, desk.contrats, path="invoke")
    assert (response.status_code, response.json()["code"]) == (422, "agent_requires_approval")
    assert models.built == rows(desk, "conversations") == runs(desk) == []


async def test_interrupted_preparation_records_nothing(desk: World) -> None:
    """Plan « Statuts »: Carole goes away while the model prepares: no plan; the run is logged,
    once, with what is known of its cost: the call that was cut keeps its reservation."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    entered, release = threading.Event(), threading.Event()

    def hanging(messages: list[BaseMessage]) -> Any:
        entered.set()
        release.wait(timeout=WAIT_SECONDS)
        return choose_all(messages)

    models = FakeModels(default=Worker(select=hanging), usage=(1_000, 100))
    app = create_test_app(desk.clock, desk.fake_google, models=models, embedder=desk.embedder)
    body = json.dumps({"message": REQUEST, "knowledge_base_ids": [str(desk.contrats.id)]})
    path = "/api/agents/analyst/stream"
    try:
        sent_back = await stream_until_disconnect(
            app, desk, desk.carole, path, body.encode(), entered
        )
    finally:
        release.set()

    streamed = b"".join(m.get("body", b"") for m in sent_back)
    assert b"select" in streamed and b"event: plan" not in streamed
    assert rows(desk, "analyses") == []
    (entry,) = runs(desk)
    assert entry.pop("cost_micros") > 32_000  # the output of the second call, at its most
    expected = preparation(desk, "interrupted", input_tokens=None, output_tokens=None)
    expected.pop("cost_micros")
    assert entry == expected


FAILURES = {
    "key_refused": ("model_unavailable", "provider_error"),
    "rate_limit": ("model_unavailable", "provider_error"),
    "unusable_answer": ("agent_error", "agent_error"),
    "embeddings_down": ("agent_error", "agent_error"),
    "too_expensive": ("agent_error", "agent_error"),
    "unexpected": ("agent_error", "agent_error"),
    "model_forbidden": ("analysis_model_not_allowed", "stopped"),
    "bases_lost": ("analysis_access_lost", "stopped"),
}


@pytest.mark.parametrize("case", list(FAILURES))
def test_failed_preparation_is_explained_without_a_plan(
    desk: World, case: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-6, FR-18, FR-24: one `error` event with a closed code, no plan, one entry in the usage
    log, and the text of the exception nowhere."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    settings: dict[str, Any] = {}

    def understanding(messages: list[BaseMessage]) -> Any:
        match case:
            case "key_refused":
                raise ModelAuthenticationError(CANARY)
            case "rate_limit":
                raise ModelRateLimitError(CANARY)
            case "unusable_answer":
                return CANARY
            case "model_forbidden":
                allow(desk, CLAUDE)
            case "bases_lost":
                leave(desk, desk.contrats, desk.carole)
        return called("ProposeSearches", understanding=UNDERSTANDING, searches=["préavis"])

    if case == "embeddings_down":
        desk.embedder = FakeEmbedder(available=False)
    if case == "too_expensive":
        settings["analyst_max_cost_usd"] = 0.05
    if case == "unexpected":

        async def broken(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError(CANARY) from ValueError(CANARY)

        monkeypatch.setattr("app.services.document_access.search.list_documents", broken)
    models = FakeModels(default=Worker(understand=understanding))
    carole = desk.client_as(desk.carole, desk.acme, models=models, settings=settings)
    response = ask(carole, desk.contrats)

    code, result = FAILURES[case]
    events = events_of(response)
    assert names(events)[-2:] == ["error", "done"]
    assert "plan" not in names(events) and "final" not in names(events)
    assert data_of(events, "error")["code"] == code
    assert rows(desk, "analyses") == rows(desk, "conversation_messages") == []
    (entry,) = runs(desk)
    assert (entry["result"], entry["stage"]) == (result, "preparation")
    assert entry["outcome"] == ("denied" if result == "stopped" else "error")
    assert entry.get("reason") == (code if result == "stopped" else None)
    category = {"key_refused": "authentication", "rate_limit": "rate_limit"}.get(case)
    assert entry.get("category") == category
    assert CANARY not in response.text + caplog.text + str(desk.audit(desk.acme))
    assert UNDERSTANDING not in caplog.text


@pytest.mark.parametrize("excluded", [False, True], ids=["empty folder", "excluded file"])
def test_drive_notice_depends_on_the_mount_alone(
    drive_world: World, excluded: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-17: a folder is mounted on the base: the same fixed notice, whether or not one of its
    documents was left out. Without a folder, or for a base of someone else's, none."""
    world = drive_world
    allow(world, GEMINI)
    world.indexed_document(world.contrats, ["Préavis de trois mois"])
    other = world.kb("Autre", world.acme, "standard", members={world.carole: "owner"})
    world.indexed_document(other, ["Préavis de deux mois"])
    carole = world.client_as(world.carole, world.acme, models=FakeModels(default=Worker()))
    assert "notice" not in names(events_of(ask(carole, other)))

    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    if excluded:
        file = world.drive.amendment
        world.seed_drive_documents(mount, SeededFile("Avenant.pdf", blocks=("Préavis",), file=file))
    events = events_of(ask(carole, world.contrats))
    assert names(events) == ["metadata", "notice", *PREPARATION[1:], "plan", "done"]
    assert data_of(events, "notice") == {"code": "drive_may_be_missing"}
    assert "Avenant" not in str(events)
    assert "notice" not in names(events_of(ask(carole, other)))


def test_unknown_conversation_is_not_found(desk: World) -> None:
    carole = desk.client_as(desk.carole, desk.acme)
    response = ask(carole, thread_id=str(uuid.uuid4()))
    assert (response.status_code, response.json()["code"]) == (404, "conversation_not_found")


# --- T018: the approval ---


def test_approval_is_single_use_and_bound_to_the_plan(desk: World) -> None:
    """AC-3, FR-5: approved with a document added, twice, after a new message or once expired: the
    refusal is JSON, nothing more is read, and a refusal of the documents leaves the plan waiting.
    The request names nothing else than documents."""
    first = desk.indexed_document(desk.contrats, ["Préavis de trois mois"], name="1.pdf")
    outside = desk.indexed_document(desk.contrats, ["Préavis de deux mois"], name="2.pdf")

    def choose(messages: list[BaseMessage]) -> Any:
        number = re.findall(r'<document number="(d\d+)" name="1\.pdf"', sent(messages))
        return called("ChooseDocuments", documents=number)

    worker = Worker(select=choose)
    models = FakeModels(default=worker)
    carole = desk.client_as(desk.carole, desk.acme, models=models)

    def refused(plan: dict[str, Any], **body: Any) -> tuple[int, str]:
        body = {"document_ids": [str(first.id)], **body}
        response = carole.post(f"/api/analyses/{plan['analysis_id']}/approve", json=body)
        assert response.headers["content-type"] == "application/json"
        return response.status_code, response.json().get("code")

    asked = events_of(ask(carole, desk.contrats))
    plan, thread_id = data_of(asked, "plan"), data_of(asked, "metadata")["thread_id"]
    assert [d["document_id"] for d in plan["documents"]] == [str(first.id)]
    both = [str(first.id), str(outside.id)]
    assert refused(plan, document_ids=both) == (422, "documents_not_in_plan")
    assert refused(plan, document_ids=both[1:]) == (422, "documents_not_in_plan")
    for invalid in (
        {"document_ids": []},
        {"document_ids": both[:1] * 2},
        {"model_id": CLAUDE},
        {"max_cost_usd": 5},
    ):
        assert refused(plan, **invalid)[0] == 422
    assert [row["status"] for row in rows(desk, "analyses")] == ["pending"]
    assert worker.stages == ["understand", "select"]

    assert names(events_of(approve(carole, plan)))[-2:] == ["final", "done"]
    read = [*worker.stages]
    assert read == ["understand", "select", "read", "write"]
    assert refused(plan) == (409, "plan_not_pending")

    replaced = data_of(events_of(ask(carole, thread_id=thread_id)), "plan")
    late = data_of(events_of(ask(carole, message="Autre chose", thread_id=thread_id)), "plan")
    assert refused(replaced) == (409, "plan_not_pending")
    desk.clock.advance(hours=1)
    assert refused(late) == (409, "plan_not_pending")
    unknown = {"analysis_id": str(uuid.uuid4())}
    assert refused(unknown) == (404, "conversation_not_found")
    assert worker.stages == read + ["understand", "select"] * 2


def test_second_analysis_is_refused(desk: World) -> None:
    """AC-10, FR-13: while an analysis of Carole reads, she approves another plan: refused with an
    explanation; that plan still waits, and can be approved once the first analysis is over."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    refusals: list[tuple[int, str]] = []

    def reading(messages: list[BaseMessage]) -> str:
        if not refusals:
            response = approve(carole, second)
            refusals.append((response.status_code, response.json()["code"]))
        return noted(messages)

    models = FakeModels(default=Worker(read=reading))
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    first = data_of(events_of(ask(carole, desk.contrats)), "plan")
    second = data_of(events_of(ask(carole, desk.contrats)), "plan")

    assert names(events_of(approve(carole, first)))[-2:] == ["final", "done"]
    assert refusals == [(409, "analysis_already_running")]
    assert names(events_of(approve(carole, second)))[-2:] == ["final", "done"]


@pytest.mark.parametrize(
    ("case", "status", "code"),
    [
        ("base_lost", 409, "no_readable_knowledge_base"),
        ("base_confidential", 409, "conversation_model_not_confidential"),
        ("model_removed", 409, "conversation_model_unavailable"),
    ],
)
def test_approval_checks_the_bases_and_the_model_again(
    desk: World, case: str, status: int, code: str
) -> None:
    """FR-15, FR-18 (plan « Accord », step 4): a right lost since the plan: a JSON refusal,
    logged, no text read, no other model, and the plan still waits."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    worker = Worker()
    models = FakeModels(default=worker)
    carole = desk.client_as(desk.carole, desk.acme, models=models)
    plan = data_of(events_of(ask(carole, desk.contrats)), "plan")
    match case:
        case "base_lost":
            leave(desk, desk.contrats, desk.carole)
        case "base_confidential":
            desk.execute(
                desk.acme,
                "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
                desk.contrats.id,
            )
        case _:
            allow(desk, CLAUDE)
    response = approve(carole, plan)

    assert (response.status_code, response.json()["code"]) == (status, code)
    assert worker.stages == ["understand", "select"]
    assert [row["status"] for row in rows(desk, "analyses")] == ["pending"]
    assert models.built == [GEMINI]
    refusal = runs(desk)[-1]
    assert refusal == {
        "action": "agent.run",
        "outcome": "denied",
        "by": desk.carole.id,
        "model_id": GEMINI,
        "provider": "google_genai",
        "mode": "stream",
        "result": "refused",
        "reason": code,
    }
