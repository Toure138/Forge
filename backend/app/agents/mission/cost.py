"""What a Mission can cost: its preparation, then the tasks of its plan (spec 033, plan P3; FR-11,
FR-14, FR-16), its revisions and the opinion on its result (spec 034, plan P10). Known before
anything runs, from the plan, the model and the limits, never from a document. `Meter` then refuses
any call that would exceed it.
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Final

from app.agents.blocks.limits import CALL_TIME, OUTPUT_TOKENS, Limits, largest_call
from app.agents.blocks.write import WRITING_ATTEMPTS
from app.agents.capabilities.registry import CAPABILITIES
from app.agents.mission.plan import PrepareWebMission
from app.agents.mission.prompts import OPINION_BYTES, PREPARE_BYTES, REVISE_BYTES
from app.agents.mission.revision import Opinion, RevisePlanWithWeb
from app.core.llm import ModelEntry, bounded, input_bytes, reserved_micros
from app.schemas.missions import MAX_REVISIONS, MissionTask
from app.schemas.workflows import MAX_WORKFLOW_COST_USD, MAX_WORKFLOW_DOCUMENTS

PREPARATION_CALLS: Final = 2
CAP_MICROS: Final = int(MAX_WORKFLOW_COST_USD * 1_000_000)


def first_call_bytes() -> int:
    """The most one call of a preparation can send, its tool included."""
    return PREPARE_BYTES + input_bytes([], [PrepareWebMission])


def preparation_micros(entry: ModelEntry) -> int:
    """The most a preparation can cost, whatever is asked."""
    return PREPARATION_CALLS * reserved_micros(bounded(entry, OUTPUT_TOKENS), first_call_bytes())


def documents_at_most(tasks: Sequence[MissionTask], limits: Limits) -> int:
    asked = sum(task.max_documents or 0 for task in tasks)
    return max(1, min(asked, limits.documents, MAX_WORKFLOW_DOCUMENTS))


def tasks_micros(
    entry: ModelEntry, tasks: Sequence[MissionTask], documents: int, *, first: int = 0
) -> int:
    """The most the tasks from `first` on can cost: what each capability counts for the documents
    it may receive (`Declaration.cost`)."""
    return sum(
        CAPABILITIES[task.capability].cost(
            entry, min(documents, sum(tasks[n].max_documents or 0 for n in task.after))
        )
        for task in tasks[first:]
    )


def opinion_micros(entry: ModelEntry) -> int:
    size = OPINION_BYTES + input_bytes([], [Opinion])
    return reserved_micros(bounded(entry, OUTPUT_TOKENS), size)


def revision_micros(entry: ModelEntry) -> int:
    """Of the call that asks for one; its tasks have what those of the plan did not spend."""
    size = REVISE_BYTES + input_bytes([], [RevisePlanWithWeb])
    return reserved_micros(bounded(entry, OUTPUT_TOKENS), size)


def maximum_micros(
    entry: ModelEntry, tasks: Sequence[MissionTask], limits: Limits, *, verifying: bool = True
) -> int:
    """The most a Mission can cost, its revisions and the opinion on its result included, within
    the cap, and the limit of the operator if it is lower."""
    wanted = tasks_micros(entry, tasks, documents_at_most(tasks, limits))
    if verifying:
        wanted += MAX_REVISIONS * revision_micros(entry) + opinion_micros(entry)
    return min(wanted, CAP_MICROS, limits.cost_micros)


def writing_reserve(
    entry: ModelEntry, later: Sequence[MissionTask], limits: Limits
) -> tuple[int, timedelta]:
    """What a reading leaves for the tasks after it (`Meter.keep_for_writings`): both attempts of
    each writing, but never so many that nothing is left to read; and five minutes for each, half
    of the whole time at most."""
    writes = sum(task.capability == "write" for task in later)
    affordable = limits.cost_micros // largest_call(entry) - 1  # one is for the reading
    writings = max(1, min(WRITING_ATTEMPTS * writes, affordable))
    return writings, min(writes * CALL_TIME, limits.duration / 2)
