"""Which model does which work of a Mission, and what it can cost (spec 038, plan P4 and P5; FR-7,
FR-8, FR-10; AC-4, AC-5)."""

import dataclasses
from typing import Any

import pytest
from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks.limits import OUTPUT_TOKENS, Limits, largest_call
from app.agents.mission.cost import (
    CAP_MICROS,
    documents_at_most,
    maximum_micros,
    opinion_micros,
    revision_micros,
    tasks_micros,
    writing_reserve,
)
from app.agents.mission.crew import Crew, Team, strength_of
from app.core.llm import MeteredModel, ModelEntry, bounded
from app.schemas.missions import MissionPlan, MissionTask
from tests.agents.bench import CLAUDE, GEMINI, Bench
from tests.agents.missions import approved, called, executing, meter_of, run, writer
from tests.conftest import settings_for_tests
from tests.fakes.models import FakeModels, Script
from tests.fakes.spending import FakeAccount

CREW = Crew(GEMINI, CLAUDE)
ALONE = Crew.alone(GEMINI)
SEARCH_READ_WRITE = (("search", []), ("read", [0]), ("write", [1]))
THREE_ITEMS = ("Le préavis", "La durée", "Le prix")


def limits() -> Limits:
    return Limits.from_settings(settings_for_tests())


def one_document(plan: MissionPlan) -> tuple[MissionTask, ...]:
    return tuple(
        task.model_copy(update={"max_documents": 1 if task.max_documents else None})
        for task in plan.tasks
    )


def test_the_last_writing_of_a_comparison_is_for_the_strong_model() -> None:
    """AC-4: a rule on the plan alone."""
    plan = approved(("search", []), ("write", [0]), ("read", [0]), ("write", [1, 2]))
    three = [strength_of(plan.tasks, n, items=3) for n in range(4)]

    assert three == ["balanced", "balanced", "balanced", "strong"]
    assert strength_of(plan.tasks, 3, items=2) == "balanced"
    assert strength_of(one_document(plan), 3, items=3) == "balanced"
    assert CREW.for_tasks(plan.tasks, items=3) == (None, GEMINI, GEMINI, CLAUDE)
    assert ALONE.for_tasks(plan.tasks, items=3) == (None, GEMINI, GEMINI, GEMINI)


def test_the_most_it_can_cost_counts_each_model_and_a_second_try() -> None:
    """AC-5, FR-10."""
    tasks = approved(*SEARCH_READ_WRITE).tasks
    given = dataclasses.replace(limits(), cost_micros=10**9)
    documents = documents_at_most(tasks, given)
    writing = tasks_micros(ALONE, tasks, documents, first=2)

    # A balanced writing, then the same by the strong model.
    simple = tasks_micros(CREW, tasks, documents, first=2)
    assert simple == writing + tasks_micros(Crew.alone(CLAUDE), tasks, documents, first=2)
    # A strong one has no rank above.
    comparison = tasks_micros(CREW, tasks, documents, items=3, first=2)
    assert comparison == tasks_micros(Crew.alone(CLAUDE), tasks, documents, first=2)

    wanted = tasks_micros(CREW, tasks, documents) + opinion_micros(GEMINI)
    wanted += 2 * revision_micros(CLAUDE)
    assert maximum_micros(CREW, tasks, given) == min(wanted, CAP_MICROS)


def test_readings_leave_enough_for_the_writings_to_come() -> None:
    tasks = approved(*SEARCH_READ_WRITE).tasks
    rich = dataclasses.replace(limits(), cost_micros=10**9)
    strong, balanced = largest_call(CLAUDE), largest_call(GEMINI)

    assert writing_reserve(CREW, tasks, [1, 2], rich, items=3)[0] == 2 * strong
    assert writing_reserve(CREW, tasks, [1, 2], rich)[0] == 2 * balanced
    # One attempt at least, and one call to read.
    poor = dataclasses.replace(limits(), cost_micros=balanced * 2)
    assert writing_reserve(ALONE, tasks, [1, 2], poor)[0] == balanced


def team_of(gemini: Script, claude: Script) -> tuple[FakeModels, Team, FakeAccount]:
    models, account = FakeModels(by_model={GEMINI.id: gemini, CLAUDE.id: claude}), FakeAccount()

    def client(entry: ModelEntry) -> MeteredModel:
        capped = bounded(entry, OUTPUT_TOKENS)
        return MeteredModel(models(capped), capped, account, retries=0)

    return models, Team(CREW, {e.id: client(e) for e in CREW.entries}), account


async def work(
    bench: Bench, team: Team, plan: MissionPlan, *, cost_micros: int | None = None
) -> tuple[Any, list[dict[str, Any]], list[int], Any]:
    redone: list[int] = []

    async def told(n: int) -> None:
        redone.append(n)

    most = maximum_micros(CREW, plan.tasks, limits(), items=len(plan.expected_items))
    meter = meter_of(bench, plan, cost_micros=cost_micros or most)
    context = executing(bench, plan, meter=meter, team=team, redone=told)
    done, steps = await run(FakeModels(), context)
    return done, steps, redone, meter


async def test_each_task_goes_to_its_model(bench: Bench) -> None:
    """AC-4: the notes by one, the comparison by the other, the opinion by the first."""
    plan = approved(*SEARCH_READ_WRITE, bases=[bench.world.contrats], items=THREE_ITEMS)
    bench.world.indexed_document(bench.world.contrats, ["préavis de trois mois"])
    asked: list[tuple[str, str]] = []

    def by(name: str) -> Any:
        def reply(messages: list[BaseMessage]) -> AIMessage | str:
            asked.append((name, str(messages[0].content)[:20]))
            if "Opinion" in str(messages) or not str(messages[1].content).count("<request>"):
                return called("Opinion", doubts=[])
            return writer(messages)

        return reply

    models, team, _ = team_of(by("gemini"), by("claude"))
    done, steps, redone, meter = await work(bench, team, plan)

    assert done.answer.outcome == "answered"
    assert models.calls.count(CLAUDE.id) == 1
    assert models.calls[0] == GEMINI.id
    assert meter.models == {GEMINI.id, CLAUDE.id}
    assert redone == [] and not any(step.get("redone") for step in steps)


async def test_a_writing_of_no_use_is_done_again_one_rank_above(bench: Bench) -> None:
    """AC-5."""
    plan = approved(*SEARCH_READ_WRITE, bases=[bench.world.contrats])
    bench.world.indexed_document(bench.world.contrats, ["préavis de trois mois"])

    def silent(messages: list[BaseMessage]) -> AIMessage | str:
        text = writer(messages)
        return "" if text.startswith("Texte") else text

    models, team, account = team_of(silent, writer)
    done, steps, redone, meter = await work(bench, team, plan)

    assert done.answer.outcome == "answered" and done.states == ("done",) * 3
    assert models.calls == [GEMINI.id] * 3 + [CLAUDE.id]
    assert redone == [2]
    assert [step["task"] for step in steps if step.get("redone")] == [2]
    assert account.open == set()
    assert meter.spent_micros <= meter.limits.cost_micros


@pytest.mark.parametrize("case", ["no_room", "failure"])
async def test_nothing_is_done_again_without_the_money_or_after_a_failure(
    bench: Bench, case: str
) -> None:
    """AC-5, AC-6: a provider that fails never sends the work to another one."""
    plan = approved(*SEARCH_READ_WRITE, bases=[bench.world.contrats])
    bench.world.indexed_document(bench.world.contrats, ["préavis de trois mois"])

    def reply(messages: list[BaseMessage]) -> AIMessage | str:
        text = writer(messages)
        if not text.startswith("Texte"):
            return text
        if case == "failure":
            raise ModelAPIError("panne")
        return ""

    models, team, _ = team_of(reply, writer)
    alone = maximum_micros(ALONE, plan.tasks, limits(), verifying=False)
    with pytest.raises(Exception, match=r"empty|failed"):
        await work(bench, team, plan, cost_micros=alone if case == "no_room" else None)

    assert set(models.calls) == {GEMINI.id}
