"""What a launch announces, then reserves, and the answers it refuses (spec 018, plan « Coût
maximal »; FR-11, FR-22).

The maximum is known before anything is searched: it depends on the steps, on the model and on the
limits, never on a document. It is the limit of cost of the run (`Limits.cost_micros`), so `Meter`
refuses any call that would exceed it: longer documents than supposed are read in part, and what is
spent stays below.
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Final

from app.agents.blocks.limits import (
    CALL_TIME,
    MAX_FAILURES,
    MAX_INPUT_BYTES,
    OUTPUT_TOKENS,
    PAGE_CHARACTERS,
    Limits,
    estimated_readings,
)
from app.agents.workflow.context import request_of
from app.agents.workflow.prompts import REQUEST_BYTES, request_bytes
from app.core.errors import ApiError
from app.core.llm import ModelEntry, bounded, reserved_micros
from app.schemas.workflows import (
    MAX_WORKFLOW_COST_USD,
    ApproveStep,
    ReadStep,
    SearchStep,
    WorkflowStep,
    WriteStep,
)

SUPPOSED_PAGES: Final = 20  # of each document, whose size is not known yet
WRITING_ATTEMPTS: Final = 2  # of each « Rédiger », both paid in advance (`blocks.write`)
CAP_MICROS: Final = int(MAX_WORKFLOW_COST_USD * 1_000_000)


def maximum_micros(entry: ModelEntry, steps: Sequence[WorkflowStep], limits: Limits) -> int:
    """The most a run of `steps` can cost, on a model of known price: the documents it may find,
    each supposed `SUPPOSED_PAGES` long, and two readings at their most, if it reads; every writing
    twice, at its most; within the cap, and the limit of the operator if it is lower."""
    call = _largest_call(entry)
    wanted = WRITING_ATTEMPTS * sum(isinstance(step, WriteStep) for step in steps) * call
    if any(isinstance(step, ReadStep) for step in steps):
        shares = [SUPPOSED_PAGES * PAGE_CHARACTERS] * documents_at_most(steps, limits)
        wanted += estimated_readings(entry, shares) + MAX_FAILURES * call
    return min(wanted, CAP_MICROS, limits.cost_micros)


def writing_reserve(
    entry: ModelEntry, steps: Sequence[WorkflowStep], start: int, limits: Limits
) -> tuple[int, timedelta]:
    """`writings` and `writing_time` of the `Meter` of the segment that starts at the step `start`:
    what « Lire » leaves. Both attempts of each writing of this segment, and one of each writing
    after an approval, since the cost of `limits`, the maximum announced, and the time are those of
    the whole run; at least one writing, and never so many that nothing is left to read. Five
    minutes for each."""
    stop = next(
        (n for n in range(start, len(steps)) if isinstance(steps[n], ApproveStep)), len(steps)
    )
    here = sum(isinstance(step, WriteStep) for step in steps[start:stop])
    later = sum(isinstance(step, WriteStep) for step in steps[stop:])
    affordable = limits.cost_micros // _largest_call(entry) - 1  # one is for the reading
    writings = max(1, min(WRITING_ATTEMPTS * here + later, affordable))
    return writings, (here + later) * CALL_TIME


def _largest_call(entry: ModelEntry) -> int:
    return reserved_micros(bounded(entry, OUTPUT_TOKENS), MAX_INPUT_BYTES)


def documents_at_most(steps: Sequence[WorkflowStep], limits: Limits) -> int:
    """How many documents « Chercher » may give (`search.find`)."""
    asked = sum(step.max_documents for step in steps if isinstance(step, SearchStep))  # only one
    return min(asked, limits.documents)


def check_answers(steps: Sequence[WorkflowStep], answers: Sequence[str]) -> None:
    """422 when what a person asks of one paid step would not leave its call the room that the
    documents are promised. `answers`: one for each question of `steps`, checked before."""
    for step in steps:
        if (
            isinstance(step, ReadStep | WriteStep)
            and request_bytes(request_of(step, steps, answers)) > REQUEST_BYTES
        ):
            raise ApiError(422, "answers_too_long", "The answers are too long. Shorten them.")
