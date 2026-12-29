"""The Missions in the history of the conversations (spec 033, T016; plan P6; FR-25)."""

import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from tests.agents.missions import answer, prepared
from tests.api.analyst import GEMINI, allow, data_of, events_of, leave
from tests.api.missions import (
    REQUEST,
    MissionWorker,
    approve,
    ask,
    code,
    desk_of,
    plan_of,
    working,
)
from tests.factories import World
from tests.fakes.models import FakeModels


@pytest.fixture
def desk(kb_world: World) -> World:
    allow(kb_world, GEMINI)
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


def listed(client: Any) -> list[dict[str, Any]]:
    response = client.post("/api/conversations/list", json={})
    assert response.status_code == 200, response.text
    return response.json()["entries"]


def test_mission_is_found_again_as_it_was_left(desk: World) -> None:
    """The questions, the plan that waits and the result, one exchange each; the plan can still be
    approved. The conversation is titled by its first request."""

    def preparing(messages: list[BaseMessage]) -> AIMessage | str:
        if worker.stages == ["prepare"]:
            return prepared(answer("questions", questions=["Quels contrats ?"]))
        return MissionWorker().steps["prepare"](messages)

    worker = MissionWorker(prepare=preparing)
    eve = desk_of(desk, FakeModels(default=worker, usage=(1_000, 100)), desk.eve)
    thread = data_of(events_of(ask(eve, desk.contrats)), "metadata")["thread_id"]
    desk.clock.advance(minutes=1)
    waiting = plan_of(eve, message="Les baux", thread_id=thread)

    (entry,) = listed(eve)
    assert (entry["id"], entry["title"], entry["agent"]["kind"]) == (thread, REQUEST, "mission")
    view = eve.get(f"/api/conversations/{thread}").json()
    first, second = view["exchanges"]
    assert (first["question"], first["answer"]["status"]) == (REQUEST, "none")
    assert (first["mission"]["status"], first["mission"]["questions"]) == (
        "abandoned",
        ["Quels contrats ?"],
    )
    assert second["mission"] == waiting | {"offer": None}
    path = f"/api/missions/{second['mission']['mission_id']}"
    assert eve.get(path).json() == waiting
    assert view["continuation"] == {"possible": True, "reason": None}

    final = data_of(events_of(approve(eve, waiting)), "final")
    view = eve.get(f"/api/conversations/{thread}").json()
    last = view["exchanges"][-1]
    assert (last["answer"]["text"], last["answer"]["message_id"]) == (
        final["text"],
        final["message_id"],
    )
    assert [task["state"] for task in last["mission"]["tasks"]] == ["done"] * 3
    assert (last["mission"]["ending"], last["mission"]["findings"]) == ("complete", [])
    assert [one["text"] for one in last["mission"]["expected_items"]] == ["Les préavis"]

    leave(desk, desk.contrats, desk.eve)
    last = eve.get(f"/api/conversations/{thread}").json()["exchanges"][-1]
    assert (last["answer"], last["mission"]["tasks"][0]["knowledge_bases"]) == (
        {"status": "hidden"},
        [],
    )


def test_nothing_prepared_is_not_in_the_history(desk: World) -> None:
    models = working(prepare=lambda _: prepared(answer(tasks=[])))
    carole = desk_of(desk, models)
    assert "error" in dict(events_of(ask(carole, desk.contrats)))
    assert listed(carole) == []


def test_deleted_conversation_takes_its_mission(desk: World) -> None:
    """Deleted while it waits, or while it works: nothing of it is left, and it ends."""

    def reading(messages: list[BaseMessage]) -> AIMessage | str:
        assert carole.delete(f"/api/conversations/{thread}").status_code == 204
        return MissionWorker().steps["read"](messages)

    models = working(read=reading)
    carole = desk_of(desk, models)
    events = events_of(ask(carole, desk.contrats))
    thread, shown = data_of(events, "metadata")["thread_id"], data_of(events, "mission")
    ended = events_of(approve(carole, shown))
    assert data_of(ended, "error")["code"] == "conversation_deleted"
    assert len(models.received) == 2
    assert code(carole.get(f"/api/missions/{shown['mission_id']}")) == (
        404,
        "conversation_not_found",
    )
    assert uuid.UUID(thread) and listed(carole) == []
