"""The plan that really gave a result (spec 039, plan P2; FR-2, AC-1)."""

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.agents.mission.frozen import checked_again, executed
from tests.agents.bench import Bench
from tests.agents.missions import approved, executing, meter_of, run, task
from tests.agents.test_mission_revision import Worker, desk, look_for, more, plan_of
from tests.fakes.models import FakeModels

__all__ = ["desk"]

ONE_BASE: Any = [SimpleNamespace(id=uuid4())]


async def test_a_revised_mission_keeps_what_gave_its_result(
    desk: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first writing, that a revision replaced, is not in it; the tasks added are."""
    monkeypatch.setattr("app.agents.mission.cost.MAX_REVISIONS", 2)
    plan = plan_of(desk)
    worker = Worker(lambda _: more(look_for("zeppelin"), task("n2", "write", "t2", "n1")))
    meter = meter_of(desk, plan, documents=5)
    done, _ = await run(FakeModels(default=worker), executing(desk, plan, meter=meter))
    assert done.ending == "complete" and done.executed is not None
    served = done.executed.tasks
    assert [(one.capability, one.after) for one in served] == [
        ("search", ()),
        ("read", (0,)),
        ("search", ()),
        ("write", (1, 2)),
    ]
    assert served[:2] == plan.tasks[:2] and served[2].instructions == "zeppelin"
    assert done.executed.expected_items == plan.expected_items
    assert checked_again(served) == list(served)


async def test_nothing_is_kept_when_the_approved_plan_is_what_ran(desk: Bench) -> None:
    done, _ = await run(
        FakeModels(default=Worker(lambda _: "Rien")),
        executing(desk, plan_of(desk, items=["Le préavis"])),
    )
    assert done.ending == "complete" and done.executed is None


def test_a_failed_task_is_left_out() -> None:
    plan = approved(("search", ()), ("search", ()), ("write", (0, 1)), bases=ONE_BASE)
    served = executed(plan, plan.tasks, {0, 2}, 2)
    assert served is not None
    assert [(one.name, one.after) for one in served.tasks] == [("T0", ()), ("T2", (0,))]
    # What is left is no plan any more, or not the text of a writing.
    assert executed(plan, plan.tasks, {2}, 2) is None
    assert executed(plan, plan.tasks, {0, 1, 2}, 1) is None


def test_too_many_tasks_make_no_plan() -> None:
    links: list[Any] = [("search", ()), *(("write", (n,)) for n in range(7))]
    plan = approved(*links, bases=ONE_BASE)
    last = plan.tasks[-1].model_copy(update={"after": (7,)})
    assert executed(plan, [*plan.tasks, last], set(range(9)), 8) is None
