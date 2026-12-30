"""What a Mission can cost: its preparation, then the tasks of its plan (spec 033, plan P3; FR-11,
FR-14, FR-16), its revisions and the opinion on its result (spec 034, plan P10). Known before
anything runs, from the plan, the models and the limits, never from a document. `Meter` then refuses
any call that would exceed it. Each work counts at the price of its model, and a task that may be
done again by the rank above counts that as well (spec 038, FR-8 and FR-10).
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Final

from app.agents.blocks.limits import CALL_TIME, OUTPUT_TOKENS, Limits, largest_call
from app.agents.blocks.write import WRITING_ATTEMPTS
from app.agents.capabilities.registry import CAPABILITIES
from app.agents.mission.crew import MAY_BE_REDONE, Crew, strength_of
from app.agents.mission.emails import ATTEMPTS, WriteEmails
from app.agents.mission.plan import PrepareServicesMission
from app.agents.mission.prompts import EMAILS_BYTES, OPINION_BYTES, PREPARE_BYTES, REVISE_BYTES
from app.agents.mission.revision import Opinion, RevisePlanWithWeb
from app.core.llm import ModelEntry, bounded, input_bytes, reserved_micros
from app.schemas.missions import MAX_REVISIONS, MissionTask
from app.schemas.workflows import MAX_WORKFLOW_COST_USD, MAX_WORKFLOW_DOCUMENTS

PREPARATION_CALLS: Final = 2
CAP_MICROS: Final = int(MAX_WORKFLOW_COST_USD * 1_000_000)


def first_call_bytes() -> int:
    """The most one call of a preparation can send, its tool included."""
    return PREPARE_BYTES + input_bytes([], [PrepareServicesMission])


def preparation_micros(entry: ModelEntry) -> int:
    """The most a preparation can cost, whatever is asked."""
    return PREPARATION_CALLS * reserved_micros(bounded(entry, OUTPUT_TOKENS), first_call_bytes())


def documents_at_most(tasks: Sequence[MissionTask], limits: Limits) -> int:
    asked = sum(task.max_documents or 0 for task in tasks)
    return max(1, min(asked, limits.documents, MAX_WORKFLOW_DOCUMENTS))


def tasks_micros(
    crew: Crew, tasks: Sequence[MissionTask], documents: int, *, items: int = 0, first: int = 0
) -> int:
    """The most the tasks from `first` on can cost: what each capability counts for the documents
    it may receive (`Declaration.cost`). `items`: how many the result must hold."""
    return sum(_task_micros(crew, tasks, n, documents, items) for n in range(first, len(tasks)))


def _task_micros(
    crew: Crew, tasks: Sequence[MissionTask], n: int, documents: int, items: int
) -> int:
    task, strength = tasks[n], strength_of(tasks, n, items=items)
    if task.tool is not None and task.tool.calls:
        return 0  # written in the plan: nothing is asked of a model
    received = min(documents, sum(tasks[waited].max_documents or 0 for waited in task.after))
    micros = CAPABILITIES[task.capability].cost(crew.of(strength), received)
    above = crew.above(strength)
    return micros if above is None else micros + again_micros(above, task)


def again_micros(above: ModelEntry, task: MissionTask) -> int:
    """The most that doing `task` again with `above` can cost; 0 if it never is."""
    if task.capability not in MAY_BE_REDONE:
        return 0
    return CAPABILITIES[task.capability].cost(above, 0)


def opinion_micros(entry: ModelEntry) -> int:
    size = OPINION_BYTES + input_bytes([], [Opinion])
    return reserved_micros(bounded(entry, OUTPUT_TOKENS), size)


def revision_micros(entry: ModelEntry) -> int:
    """Of the call that asks for one; its tasks have what those of the plan did not spend."""
    size = REVISE_BYTES + input_bytes([], [RevisePlanWithWeb])
    return reserved_micros(bounded(entry, OUTPUT_TOKENS), size)


def emails_micros(entry: ModelEntry) -> int:
    """Of the text of the emails, asked twice at most."""
    size = EMAILS_BYTES + input_bytes([], [WriteEmails])
    return ATTEMPTS * reserved_micros(bounded(entry, OUTPUT_TOKENS), size)


def maximum_micros(
    crew: Crew,
    tasks: Sequence[MissionTask],
    limits: Limits,
    *,
    items: int = 0,
    verifying: bool = True,
    emails: bool = False,
) -> int:
    """The most a Mission can cost, its revisions, the opinion on its result and the text of its
    emails included, within the cap, and the limit of the operator if it is lower."""
    wanted = tasks_micros(crew, tasks, documents_at_most(tasks, limits), items=items)
    if verifying:
        wanted += MAX_REVISIONS * revision_micros(crew.strong) + opinion_micros(crew.balanced)
    if emails:
        wanted += emails_micros(crew.strong)
    return min(wanted, CAP_MICROS, limits.cost_micros)


def writing_reserve(
    crew: Crew, tasks: Sequence[MissionTask], left: Sequence[int], limits: Limits, *, items: int = 0
) -> tuple[int, timedelta]:
    """What a reading leaves for the tasks `left`, by their positions (`Meter.keep`): both attempts
    of each writing, the last one first, but never so many that nothing is left to read; and five
    minutes for each, half of the whole time at most."""
    writings = [n for n in left if tasks[n].capability == "write"]
    calls = [
        largest_call(crew.of(strength_of(tasks, n, items=items)))
        for n in reversed(writings)
        for _ in range(WRITING_ATTEMPTS)
    ]
    room = limits.cost_micros - largest_call(crew.balanced)  # one call is for the reading
    kept, *others = calls or [largest_call(crew.balanced)]
    for micros in others:
        if kept + micros > room:
            break
        kept += micros
    return kept, min(len(writings) * CALL_TIME, limits.duration / 2)
