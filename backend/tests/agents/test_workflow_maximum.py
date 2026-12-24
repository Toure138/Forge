"""What the launch of a workflow announces, reserves and refuses (spec 018, T010; plan « Coût
maximal »; FR-11, FR-22; AC-6). The amounts are worked out here, from prices written here."""

import dataclasses
import inspect
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from app.agents.blocks.limits import ApprovedRun, LimitReached, Limits
from app.agents.workflow import prompts
from app.agents.workflow.context import request_of
from app.agents.workflow.cost import check_answers, maximum_micros, writing_reserve
from app.core.errors import ApiError
from app.core.llm import ModelEntry
from app.core.llm.catalog import ModelCost
from app.schemas.workflows import WorkflowInput, WorkflowStep
from tests.agents.bench import GEMINI, Bench, model_of, permitted, sent
from tests.conftest import settings_for_tests
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import (
    CONTRACTS,
    LETTER,
    NEWS,
    approve,
    ask,
    body,
    read,
    search,
    write,
)

EXAMPLES = pytest.mark.parametrize("steps", [CONTRACTS, NEWS, LETTER], ids=["A", "B", "C"])


def steps_of(steps: list[dict[str, Any]]) -> list[WorkflowStep]:
    return WorkflowInput.model_validate(body(steps)).steps


def priced(read: float, written: float) -> ModelEntry:
    """A model at these prices, in dollars per million tokens; its own maximum is above ours."""
    return dataclasses.replace(GEMINI, cost=ModelCost(read, written), max_output_tokens=64_000)


def limits(**given: Any) -> Limits:
    return dataclasses.replace(Limits.from_settings(settings_for_tests()), **given)


CHEAP, DEAR = priced(1.5, 7.5), priced(4, 20)
# One call at its most: 95 000 bytes and the margin, 16 000 tokens written.
CHEAP_CALL = 145_500 + 120_000  # 97 000 x 1.5, 16 000 x 7.5
DEAR_CALL = 388_000 + 320_000
# One document of 20 pages: 60 000 characters, 72 000 bytes, 36 000 tokens; 4 000 written.
CHEAP_DOCUMENT = 54_000 + 30_000


@pytest.mark.parametrize(
    ("steps", "entry", "given", "expected"),
    [
        # A: 12 documents, two failed readings, one « Rédiger » and its second attempt.
        pytest.param(CONTRACTS, CHEAP, {}, 12 * CHEAP_DOCUMENT + 4 * CHEAP_CALL, id="A"),
        pytest.param(NEWS, CHEAP, {}, 20 * CHEAP_DOCUMENT + 4 * CHEAP_CALL, id="B"),
        # C reads nothing: two « Rédiger » only.
        pytest.param(LETTER, CHEAP, {}, 4 * CHEAP_CALL, id="C"),
        pytest.param(LETTER, DEAR, {}, 4 * DEAR_CALL, id="C, dearer model"),
        # 5.52 dollars wanted: 5 at most, even when the operator allows more, or less if they say.
        pytest.param(CONTRACTS, DEAR, {}, 5_000_000, id="cap"),
        pytest.param(CONTRACTS, DEAR, {"cost_micros": 9_000_000}, 5_000_000, id="higher limit"),
        pytest.param(CONTRACTS, CHEAP, {"cost_micros": 900_000}, 900_000, id="lower limit"),
        # No more documents than the operator allows.
        pytest.param(
            NEWS, CHEAP, {"documents": 5}, 5 * CHEAP_DOCUMENT + 4 * CHEAP_CALL, id="fewer documents"
        ),
    ],
)
def test_maximum_follows_the_formula(
    steps: list[dict[str, Any]], entry: ModelEntry, given: dict[str, Any], expected: int
) -> None:
    """AC-6 (FR-11): the lower of the cap and of what the readings, their two failures, and every
    « Rédiger » tried twice can cost."""
    assert maximum_micros(entry, steps_of(steps), limits(**given)) == expected


@EXAMPLES
async def test_maximum_does_not_depend_on_documents(
    bench: Bench, steps: list[dict[str, Any]]
) -> None:
    """FR-11, FR-22: it is known before anything is searched, and only the steps, the model and the
    limits make it. Whatever is found then, a run whose every call costs the most it can, read until
    it is refused, still writes each text twice, and never costs more."""
    assert set(inspect.signature(maximum_micros).parameters) == {"entry", "steps", "limits"}
    accepted = steps_of(steps)
    maximum = maximum_micros(CHEAP, accepted, limits())
    attempts = 2 * sum(step.block == "write" for step in accepted)
    start = next((n for n, s in enumerate(accepted) if s.block == "read"), 0)
    writings, _ = writing_reserve(CHEAP, accepted, start, limits(cost_micros=maximum))
    meter = bench.meter(
        ApprovedRun(bench.world.now, permitted),
        entry=CHEAP,
        cost_micros=maximum,
        writings=writings,
    )
    model = model_of(FakeModels(default="Trois mois"), CHEAP)  # never tells its usage
    largest = [HumanMessage("a" * 95_000)]

    if any(step.block == "read" for step in accepted):
        with pytest.raises(LimitReached):
            while True:
                await meter.call(model, largest, stage="read")
        assert meter.calls >= 2
    for _ in range(attempts):
        await meter.call(model, largest, stage="write")
    assert meter.spent_micros <= maximum


@pytest.mark.parametrize(
    ("steps", "start", "entry", "expected"),
    [
        # Both attempts of each writing before the next approval, five minutes for each.
        pytest.param([search(), read(), write()], 0, CHEAP, (2, 5), id="one"),
        pytest.param([search(), read(), write(), write()], 0, CHEAP, (4, 10), id="two"),
        # After an approval the budget is what is left of the same one: one attempt is kept.
        pytest.param([search(), read(), write(), approve(), write()], 0, CHEAP, (3, 10), id="late"),
        pytest.param([search(), read(), write(), approve(), write()], 4, CHEAP, (2, 5), id="last"),
        # Three calls at 1.416 dollar fit under the cap: one is left to read.
        pytest.param([search(), read(), write(), write()], 0, priced(8, 40), (2, 10), id="dear"),
        pytest.param([search(), read(), write()], 0, priced(30, 150), (1, 5), id="dearest"),
    ],
)
def test_reading_reserve_counts_the_writings_to_come(
    steps: list[dict[str, Any]], start: int, entry: ModelEntry, expected: tuple[int, int]
) -> None:
    """T011: what a reading leaves to write, without ever keeping everything from it."""
    writings, minutes = expected
    reserve = writing_reserve(entry, steps_of(steps), start, limits())
    assert reserve == (writings, timedelta(minutes=minutes))


def test_too_long_answers_are_refused() -> None:
    """Plan « Demander » : what a person asks of one paid step, instructions and answers, takes
    40 000 bytes at most in its call, escaped: at the byte. The steps are not added together."""
    steps = steps_of(
        [
            ask(*["long"] * 4),
            search(),
            write(),
            write(instructions="é" * 2_500),
        ]
    )
    answers = ["'" * 4_000, "é" * 4_000, "", ""]

    def asked(answers: list[str]) -> int:
        content = sent(prompts.rewrite_messages(request_of(steps[-1], steps, answers), ""))
        return len(content[content.index("<instructions>\né") :].split("\nReminder")[0].encode())

    answers[2] = "a"
    room = 40_000 - asked(answers) + 1
    assert 0 < room < 4_000
    answers[2] = "a" * room
    assert asked(answers) == 40_000
    check_answers(steps, answers)

    answers[2] += "a"
    assert len("".join([*answers, steps[-1].instructions]).encode()) < 25_000  # before escaping
    with pytest.raises(ApiError) as refused:
        check_answers(steps, answers)
    assert (refused.value.status_code, refused.value.code) == (422, "answers_too_long")
    check_answers(steps[:-1], answers)  # the shorter instructions of the other step
