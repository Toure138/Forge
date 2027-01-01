"""An approved Mission through the API (spec 033, T011 to T013; plan P4 to P6; AC-6 to AC-9): what
is shown, recorded, paid and logged, whatever its end."""

import uuid
from datetime import timedelta
from typing import Any

import anyio
import pytest
from fastapi import FastAPI
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.agents.mission.prompts import WRITE_PROMPT
from app.schemas.missions import MissionFinal
from tests.agents.bench import sent
from tests.agents.missions import answer, called, prepared, task, writer
from tests.api import analyst
from tests.api.analyst import GEMINI, Page, Worker, allow, data_of, events_of, names, rows, runs
from tests.api.missions import (
    REQUEST,
    SETTINGS,
    MissionWorker,
    approve,
    ask,
    code,
    desk_of,
    plan_of,
    working,
)
from tests.api.test_analyst_runs import Blocked
from tests.conftest import create_test_app
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.models import FakeModels

# Two texts of the same notes, then one of both: a failure of one branch leaves the other.
FORK = [
    task("t1", "search") | {"instructions": "préavis"},
    task("t2", "read", "t1"),
    task("t3", "write", "t2"),
    task("t4", "write", "t2"),
    task("t5", "write", "t3", "t4"),
]


def draft(messages: list[BaseMessage]) -> str:
    """A text that says of no expected item that it answers it."""
    return writer(messages).split("\n@")[0]


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return kb_world


def spent(world: World) -> int:
    """What the month counts for Carole."""
    return world.spending(world.acme)[world.carole.id]


def mission_run(world: World) -> dict[str, Any]:
    """The only entry of a run in the usage log, preparations aside."""
    (entry,) = [e for e in runs(world) if e.get("stage") == "mission"]
    return entry


def test_mission_runs_task_by_task_then_shows_a_verified_result(desk: World) -> None:
    """AC-6, AC-7, AC-9: each task is announced, the exchange is recorded before the result is
    shown, and an invented source is taken out. The cost is less than what was announced, the rest
    is given back, and the usage log holds identifiers and numbers."""
    document = desk.indexed_document(desk.contrats, ["Préavis de trois mois"], name="Bail.pdf")

    def writing(messages: list[BaseMessage]) -> str:
        assert rows(desk, "conversation_messages") == []
        return f"{writer(messages)}\nUn an [deadbeef]"

    models = working(write=writing)
    carole = desk_of(desk, models)
    shown = plan_of(carole, desk.contrats)
    events = events_of(approve(carole, shown))

    assert names([(name, {"step": ""} | data) for name, data in events])[-2:] == ["final", "done"]
    moves = [(d["task"], d["state"]) for name, d in events if name == "step"]
    assert [m for m in dict.fromkeys(moves)] == [
        (n, state) for n in range(3) for state in ("running", "done")
    ]
    final = data_of(events, "final")
    MissionFinal.model_validate(final)
    assert (final["outcome"], final["states"]) == ("answered", ["done"] * 3)
    assert (final["incomplete"], final["limits"], final["truncated"]) == (False, [], False)
    assert (final["ending"], final["findings"]) == ("complete", [])
    assert "deadbeef" not in final["text"]
    assert [c["document_id"] for c in final["citations"]] == [str(document.id)]
    assert final["readings"] == [
        {"document_id": str(document.id), "name": "Bail.pdf", "reading": "full"}
    ]

    (row,) = rows(desk, "missions")
    messages = {m["role"]: m for m in rows(desk, "conversation_messages")}
    assert (row["status"], row["label"]) == ("completed", "private_standard")
    assert str(row["message_id"]) == final["message_id"] == str(messages["assistant"]["id"])
    assert messages["user"]["content"] == REQUEST
    assert row["readings"] == [
        {
            "document_id": str(document.id),
            "knowledge_base_id": str(desk.contrats.id),
            "reading": "full",
        }
    ]
    entry = mission_run(desk)
    announced = shown["offer"]["max_cost_usd"] * 1_000_000
    assert 0 < entry["cost_micros"] <= announced
    assert entry | {"cost_micros": 0} == {
        "action": "agent.run",
        "outcome": "success",
        "by": desk.carole.id,
        "stage": "mission",
        "model_id": GEMINI,
        "provider": "google_genai",
        "mode": "stream",
        "result": "completed",
        "knowledge_base_ids": str(desk.contrats.id),
        "model_calls": 3,  # the reading, the writing and the opinion
        "input_tokens": 3_000,
        "output_tokens": 300,
        "cost_micros": 0,
        "limits": "",
        "document_ids": str(document.id),
        "citations_kept": 1,
        "citations_removed": 1,
        "capabilities": "read,search,write",
        "tasks": 3,
        "dependencies": 2,
        "tasks_failed": 0,
        "tasks_avoided": 0,
        "revisions": 0,
        "ending": "complete",
    }
    prepared_cost = runs(desk)[0]["cost_micros"]
    assert spent(desk) == prepared_cost + entry["cost_micros"]
    path = f"/api/missions/{shown['mission_id']}"
    assert [t["state"] for t in carole.get(path).json()["tasks"]] == ["done"] * 3


def test_failed_task_leaves_a_partial_result(desk: World) -> None:
    """AC-8, FR-17, FR-18: one branch fails twice, the other goes on; the result says it is
    incomplete, and the failure is counted."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"], name="Bail.pdf")

    def writing(messages: list[BaseMessage]) -> str:
        if "consigne t4" in sent(messages):
            raise RuntimeError("panne")
        return writer(messages) if "consigne t5" in sent(messages) else draft(messages)

    models = working(prepare=lambda _: prepared(answer(tasks=FORK)), write=writing)
    carole = desk_of(desk, models)
    final = data_of(events_of(approve(carole, plan_of(carole, desk.contrats))), "final")
    assert final["states"] == ["done", "done", "done", "failed", "done"]
    assert (final["incomplete"], final["outcome"]) == (True, "answered")
    assert models.default.stages.count("write") == 4  # type: ignore[union-attr]
    entry = mission_run(desk)
    assert (entry["tasks_failed"], entry["ending"]) == (1, "incomplete")


def test_mission_without_a_result_says_why(desk: World) -> None:
    """Nothing is recorded, the tasks not done are said so, and what was set aside is given back."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])

    def failing(_: list[BaseMessage]) -> str:
        raise RuntimeError("panne")

    models = working(write=failing)
    carole = desk_of(desk, models)
    shown = plan_of(carole, desk.contrats)
    events = events_of(approve(carole, shown))
    assert data_of(events, "error")["code"] == "agent_error"
    assert "panne" not in str(events)
    assert rows(desk, "conversation_messages") == []
    seen = carole.get(f"/api/missions/{shown['mission_id']}").json()
    assert (seen["status"], [t["state"] for t in seen["tasks"]]) == (
        "failed",
        ["done", "done", "failed"],
    )
    assert spent(desk) == sum(e["cost_micros"] for e in runs(desk) if "cost_micros" in e)


def test_one_run_at_a_time(desk: World) -> None:
    """AC-6, FR-14: while a Mission is at work, neither another one nor an analysis starts, and the
    other plans go on waiting."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    refused: list[tuple[int, str]] = []

    def reading(messages: list[BaseMessage]) -> str:
        refused.append(code(approve(carole, waiting)))
        refused.append(code(analyst.approve(at_the_analyst, analysis)))
        return writer(messages)

    models = working(read=reading)
    carole = desk_of(desk, models)
    at_the_analyst = desk.client_as(
        desk.carole, desk.acme, models=FakeModels(default=Worker(), usage=(1_000, 100))
    )
    analysis = data_of(events_of(analyst.ask(at_the_analyst, desk.contrats)), "plan")
    waiting, first = plan_of(carole, desk.contrats), plan_of(carole, desk.contrats)
    assert "final" in dict(events_of(approve(carole, first)))
    assert refused == [(409, "run_in_progress")] * 2
    models.default.steps["read"] = writer  # type: ignore[union-attr]
    assert "final" in dict(events_of(approve(carole, waiting)))


def test_without_budget_nothing_starts(desk: World) -> None:
    """AC-6, FR-14: the most it can cost is set aside before anything runs; without that room, the
    plan waits and no call leaves."""
    models = working()
    shown = plan_of(desk_of(desk, models), desk.contrats)
    poor = desk_of(desk, models, organization_monthly_cap_usd=0.05)
    assert code(approve(poor, shown)) == (409, "spending_limit_reached")
    assert len(models.received) == 1
    assert [row["status"] for row in rows(desk, "missions")] == ["pending"]


def test_cost_stays_under_what_was_announced(desk: World) -> None:
    """AC-6: even with a model that always writes the most it can."""
    for n in range(4):
        desk.indexed_document(desk.contrats, [f"Préavis {n} " + "x" * 2_000], name=f"{n}.pdf")
    models = FakeModels(
        default=MissionWorker(), usage=lambda messages: (len(sent(messages).encode()), 16_000)
    )
    carole = desk_of(desk, models, analyst_max_cost_usd=0.6)
    shown = plan_of(carole, desk.contrats)
    events = events_of(approve(carole, shown))
    assert events[-1][0] == "done"
    assert mission_run(desk)["cost_micros"] <= shown["offer"]["max_cost_usd"] * 1_000_000


async def approval_page(app: FastAPI, world: World) -> tuple[str, Page]:
    """The path of a Mission waiting for its approval, and the page about to approve it."""
    body = {"message": REQUEST, "knowledge_base_ids": [str(world.contrats.id)]}
    page = await Page(app, world, "/api/agents/mission/stream", body).read()
    shown = data_of(page.events, "mission")
    path = f"/api/missions/{shown['mission_id']}"
    return path, Page(app, world, f"{path}/approve", {"offer": shown["offer"]["fingerprint"]})


@pytest.mark.parametrize(("stage", "page_is"), [("read", "open"), ("write", "closed")])
async def test_stop_ends_the_mission(desk: World, stage: str, page_is: str) -> None:
    """AC-8, FR-18 (spec 059, AC-2): Carole stops while the model works, before her page or once it
    is closed: the call is cut, none follows, nothing is recorded, and the end is logged once."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    worker = MissionWorker()
    blocked = worker.steps[stage] = Blocked(worker.steps[stage])
    models = FakeModels(default=worker, usage=(1_000, 100))
    app = create_test_app(
        desk.clock, desk.fake_google, models=models, embedder=desk.embedder, **SETTINGS
    )
    async with app.router.lifespan_context(app):
        path, page = await approval_page(app, desk)
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(page.read)
            try:
                await blocked.reached()
                if page_is == "closed":
                    page.closed.set()
                    await page.over.wait()
                # Before the model answers: nothing waits for it.
                assert (await Page(app, desk, f"{path}/stop").read()).status == 204
            finally:
                blocked.release.set()
        assert "event: final" not in page.text
        if page_is == "open":
            assert data_of(page.events, "error")["code"] == "mission_stopped"
            assert page.events[-1][0] == "done"
        assert (await Page(app, desk, f"{path}/stop").read()).status == 204
        assert (await Page(app, desk, f"/api/missions/{uuid.uuid4()}/stop").read()).status == 404
    (row,) = rows(desk, "missions")
    assert (row["status"], row["lease_expires_at"]) == ("interrupted", None)
    assert row["finished_at"] is not None and not row["unseen"]  # she knows
    assert rows(desk, "conversation_messages") == []
    assert mission_run(desk)["result"] == "interrupted"
    assert worker.stages == ["prepare", "read", "write"][: 2 if stage == "read" else 3]


def test_mission_cut_by_a_crash_is_ended_by_the_next_one(desk: World) -> None:
    """A run without a sign of life for a whole lease does not keep its person from working: the
    next approval ends it and logs its end."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    models = working()
    carole = desk_of(desk, models)
    lost, shown = plan_of(carole, desk.contrats), plan_of(carole, desk.contrats)
    set_context(desk.conn, org=desk.acme, user=desk.carole.id)
    desk.conn.execute(
        "UPDATE missions SET status = 'running', lease_expires_at = %s WHERE id = %s",
        (desk.now + timedelta(minutes=6), lost["mission_id"]),
    )
    desk.conn.commit()
    assert code(approve(carole, shown)) == (409, "run_in_progress")
    desk.clock.advance(minutes=7)
    assert "final" in dict(events_of(approve(carole, shown)))
    ended = [e for e in runs(desk) if e.get("stage") == "mission"]
    assert [e["result"] for e in ended] == ["interrupted", "completed"]


def test_only_the_text_of_a_task_that_was_awaited_is_handed_on(desk: World) -> None:
    """AC-7: five tasks; the last text receives those it waits for and nothing else."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    tasks = [
        task("t1", "search") | {"instructions": "préavis"},
        task("t2", "write", "t1") | {"name": "Seul"},
        task("t3", "search", "t2") | {"instructions": "préavis"},
        task("t4", "read", "t3"),
        task("t5", "write", "t4") | {"name": "Final"},
    ]

    def writing(messages: list[BaseMessage]) -> AIMessage | str:
        text = writer(messages)
        return f"KIWI {draft(messages)}" if "Texte de Seul" in text else text

    models = working(prepare=lambda _: prepared(answer(tasks=tasks)), write=writing)
    carole = desk_of(desk, models)
    final = data_of(events_of(approve(carole, plan_of(carole, desk.contrats))), "final")
    assert final["states"] == ["done"] * 5
    last = [m for m in models.received if m[0].content == WRITE_PROMPT][-1]
    assert "KIWI" not in str(last[1].content) and "KIWI" not in final["text"]
    assert ask(carole, desk.contrats).status_code == 200


def test_a_revision_is_shown_paid_and_logged(desk: World) -> None:
    """AC-7, AC-9, FR-15: what is missing is asked for once more, inside what was approved; the
    page is told for what and why, the Mission keeps it, and the cost stays under the offer."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])

    def revising(_: list[BaseMessage]) -> AIMessage:
        added = task("n1", "write", "t2") | {"instructions": "consigne n1"}
        return called("RevisePlan", tasks=[added])

    def writing(messages: list[BaseMessage]) -> str:
        return writer(messages) if "consigne n1" in sent(messages) else draft(messages)

    carole = desk_of(desk, working(write=writing, revise=revising))
    shown = plan_of(carole, desk.contrats)
    events = events_of(approve(carole, shown))
    change = {"items": [0], "causes": ["not_found"], "added": ["write"]}
    assert [data for name, data in events if name == "revision"] == [change]
    final = data_of(events, "final")
    assert (final["ending"], final["states"]) == ("complete", ["done"] * 4)
    view = carole.get(f"/api/missions/{shown['mission_id']}").json()
    assert (view["revisions"], view["added"], view["ending"]) == ([change], ["done"], "complete")
    entry = mission_run(desk)
    assert (entry["revisions"], entry["tasks"], entry["ending"]) == (1, 3, "complete")
    assert entry["cost_micros"] <= shown["offer"]["max_cost_usd"] * 1_000_000
    executed = rows(desk, "missions")[0]["executed"]  # spec 039, AC-1
    assert [one["capability"] for one in executed["tasks"]] == ["search", "read", "write"]
    assert executed["tasks"][2]["instructions"] == "consigne n1"


def test_what_is_still_missing_is_told(desk: World) -> None:
    """FR-10: the model could not revise; the result says which item has no answer, and why."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    carole = desk_of(desk, working(write=draft))
    shown = plan_of(carole, desk.contrats)
    final = data_of(events_of(approve(carole, shown)), "final")
    missing = [{"item": 0, "cause": "not_found"}]
    assert (final["ending"], final["findings"], final["incomplete"]) == ("failed", missing, True)
    view = carole.get(f"/api/missions/{shown['mission_id']}").json()
    assert (view["ending"], view["findings"], view["revisions"]) == ("failed", missing, [])


def test_tasks_that_became_useless_are_not_paid(desk: World) -> None:
    """AC-4, FR-6: the first text answers everything; the last task is « avoided »."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    tasks = [*FORK[:3], task("t4", "write", "t3")]
    models = working(prepare=lambda _: prepared(answer(tasks=tasks)))
    carole = desk_of(desk, models)
    final = data_of(events_of(approve(carole, plan_of(carole, desk.contrats))), "final")
    assert (final["states"], final["ending"]) == (["done"] * 3 + ["avoided"], "complete")
    assert models.default.stages.count("write") == 1  # type: ignore[union-attr]
    entry = mission_run(desk)
    assert (entry["tasks_avoided"], entry["tasks_failed"]) == (1, 0)
    assert spent(desk) == sum(e["cost_micros"] for e in runs(desk) if "cost_micros" in e)


def test_without_verification_nothing_is_checked(desk: World) -> None:
    """P12: `missions_verify` off, neither an opinion nor a revision; nothing is said of the items,
    and the offer is lower."""
    desk.indexed_document(desk.contrats, ["Préavis de trois mois"])
    models = working(write=draft)
    carole = desk_of(desk, models, missions_verify=False, missions_parallel=1)
    shown = plan_of(carole, desk.contrats)
    final = data_of(events_of(approve(carole, shown)), "final")
    assert (final["ending"], final["findings"]) == ("complete", [])
    assert models.default.stages == ["prepare", "read", "write"]  # type: ignore[union-attr]
    verified = plan_of(desk_of(desk, models), desk.contrats)
    assert shown["offer"]["max_cost_usd"] < verified["offer"]["max_cost_usd"]
