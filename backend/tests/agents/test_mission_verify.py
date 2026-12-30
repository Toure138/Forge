"""A result held to what was expected, inside a run (spec 034, T009 and T010; plan P7 and P8; FR-6,
FR-9, FR-10; AC-4, AC-5, AC-6)."""

import re
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.mission import prompts
from app.agents.mission.cost import maximum_micros, opinion_micros, revision_micros, tasks_micros
from app.agents.mission.crew import Crew
from app.schemas.missions import ExpectedItem, Finding
from tests.agents.bench import GEMINI, PASSAGE_ID, Bench, sent
from tests.agents.missions import approved, called, executing, meter_of, run, writer
from tests.fakes.models import FakeModels

SEARCH_WRITE = [("search", ()), ("write", (0,))]


def judged(done: Any) -> list[tuple[int | None, str]]:
    return [(finding.item, finding.cause) for finding in done.findings]


def replies(write: Any = writer, opinion: Any = None, revise: Any = None) -> FakeModels:
    """A model that writes, gives `opinion` (the items it doubts of), and revises nothing."""

    def reply(messages: list[BaseMessage]) -> AIMessage | str:
        rules = str(messages[0].content)
        if rules == prompts.OPINION_PROMPT:
            return called("Opinion", doubts=opinion or [])
        if rules.startswith(prompts.REVISE_PROMPT[:200]):
            return revise(messages) if revise else "Rien"
        answer: AIMessage | str = write(messages)
        return answer

    return FakeModels(default=reply)


def asked_for(models: FakeModels, prompt: str) -> int:
    return sum(str(m[0].content).startswith(prompt[:200]) for m in models.received)


async def test_it_stops_once_everything_is_there(bench: Bench) -> None:
    """AC-4: the first text already holds what was expected: the tasks left do not start."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"])
    shape = [("search", ()), ("write", (0,)), ("write", (1,)), ("write", (2,))]
    plan = approved(*shape, bases=[world.contrats], items=["Le préavis"])
    models = replies()
    done, steps = await run(models, executing(bench, plan))
    assert done.states == ("done", "done", "avoided", "avoided")
    assert asked_for(models, prompts.WRITE_PROMPT) == 1
    assert "Texte de T1" in done.answer.answer
    assert done.ending == "complete" and not done.incomplete
    assert [s["task"] for s in steps if s["state"] == "avoided"] == [2, 3]

    # Without the checks (FR-16), or with something missing, everything runs.
    done, _ = await run(replies(), executing(bench, plan, verifying=False))
    assert done.states == ("done",) * 4 and done.ending == "complete" and not done.findings


async def test_an_item_that_is_missing_is_named(bench: Bench) -> None:
    """AC-5: what the documents do not hold is told, the rest is shown."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"])
    plan = approved(*SEARCH_WRITE, bases=[world.contrats], items=["Le préavis", "Les pénalités"])

    def first_only(messages: list[BaseMessage]) -> str:
        (found,) = PASSAGE_ID.findall(sent(messages))
        return f"Trois mois [{found}].\n@1 {found}\n@2 none"

    done, _ = await run(replies(first_only), executing(bench, plan))
    assert judged(done) == [(1, "not_found")] and done.ending == "incomplete"
    assert "@" not in done.answer.answer

    done, _ = await run(replies(lambda _: "[NOT_FOUND] Rien."), executing(bench, plan))
    assert judged(done) == [(0, "not_found"), (1, "not_found")] and done.ending == "failed"


async def test_a_lost_right_says_not_found(bench: Bench) -> None:
    """AC-5, FR-10: the same words as for something that does not exist."""
    world = bench.world
    world.add_kb_member(world.rh, world.carole, "reader")
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Contrat.pdf")
    world.indexed_document(world.rh, ["préavis salaire canari"], name="Paie.pdf")
    bases = (world.contrats, world.rh)
    plan = approved(*SEARCH_WRITE, bases=bases, items=["Le préavis", "Le salaire"])

    def then_lost(messages: list[BaseMessage]) -> str:
        parts = sent(messages).split('<document name="')
        ids = {p.split('"')[0]: PASSAGE_ID.findall(p)[0] for p in parts[1:] if "passage id" in p}
        bench.leave(world.rh)
        contract, pay = ids["Contrat.pdf"], ids["Paie.pdf"]
        return f"Trois mois [{contract}].\nSalaire [{pay}].\n@1 {contract}\n@2 {pay}"

    done, _ = await run(replies(then_lost), executing(bench, plan, *bases))
    assert judged(done) == [(1, "not_found")] and "Paie" not in str(done.readings)


@pytest.mark.parametrize(
    ("how", "cause"), [("failed", "not_read"), ("task", "task_failed"), ("time", "limit")]
)
async def test_why_it_is_missing(bench: Bench, how: str, cause: str) -> None:
    """FR-10: the cause comes from a closed list, by rules."""
    world = bench.world
    for name in ("Acme", "Globex"):
        world.indexed_document(world.contrats, [f"préavis {name}"], name=f"{name}.pdf")
    shape = [("search", ()), ("read", (0,)), ("write", (1,)), ("write", (1, 2))]
    plan = approved(*shape, bases=[world.contrats], items=["Le préavis", "Le reste"])

    def reply(messages: list[BaseMessage]) -> str:
        text = sent(messages)
        reads = messages[0].content == prompts.READ_PROMPT
        if how == "failed" and reads and "Globex" in text:
            return ""
        if how == "task" and '<task name="T2">' in text:
            return ""
        if how == "time" and '<task name="T2">' in text:
            world.clock.advance(minutes=31)
        written = writer(messages).split("@")[0]
        ids = PASSAGE_ID.findall(text) or re.findall(r"\[([0-9a-f]{8})\]", str(messages[1].content))
        return written if reads else f"{written}\n@1 {ids[0]}\n@2 none"

    done, _ = await run(replies(reply), executing(bench, plan, parallel=1))
    assert (1, cause) in judged(done) and done.ending in ("incomplete", "failed")


@pytest.mark.parametrize("doubts", [[], [1], [1, 2, 7]])
async def test_an_opinion_only_adds_doubts(bench: Bench, doubts: list[int]) -> None:
    """AC-6: always favourable, it makes nothing complete; a doubt is shown."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"])
    items = [ExpectedItem(text="Le préavis"), ExpectedItem(text="Un tableau", form="table")]
    plan = approved(*SEARCH_WRITE, bases=[world.contrats], items=items)
    done, _ = await run(replies(opinion=doubts), executing(bench, plan))
    assert judged(done) == [*([(0, "doubt")] if doubts else []), (1, "form")]
    assert done.ending == "incomplete"

    plan = approved(*SEARCH_WRITE, bases=[world.contrats], items=items[:1])
    done, _ = await run(replies(opinion=doubts), executing(bench, plan))
    assert done.ending == ("incomplete" if doubts else "complete")
    assert done.findings == ((Finding(item=0, cause="doubt"),) if doubts else ())


async def test_without_an_opinion_nothing_changes(bench: Bench) -> None:
    """FR-9: a model that fails, that answers something else, or a budget that is spent."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"])
    plan = approved(*SEARCH_WRITE, bases=[world.contrats], items=["Le préavis"])

    def reply(messages: list[BaseMessage]) -> str:
        if messages[0].content == prompts.OPINION_PROMPT:
            raise RuntimeError("canari")
        return writer(messages)

    done, _ = await run(FakeModels(default=reply), executing(bench, plan))
    assert done.ending == "complete"
    done, _ = await run(FakeModels(default=writer), executing(bench, plan))
    assert done.ending == "complete"


def test_the_most_it_can_cost_is_announced(bench: Bench) -> None:
    """Plan P10: the revisions and the opinion are in the maximum; what works together is not."""
    plan = approved(*SEARCH_WRITE, bases=[bench.world.contrats], items=["Le préavis"])
    tasks, given = plan.tasks, meter_of(bench, plan).limits
    crew = Crew.alone(GEMINI)
    checked = maximum_micros(crew, tasks, given)
    alone = maximum_micros(crew, tasks, given, verifying=False)
    assert alone == tasks_micros(crew, tasks, 5)
    assert checked == min(
        alone + 2 * revision_micros(GEMINI) + opinion_micros(GEMINI), given.cost_micros
    )
