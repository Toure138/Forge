"""« Réviser »: a few more tasks, inside what was approved, and the opinion of a model on the result
(spec 034, plan P8 and P9; FR-9, FR-11 to FR-14).

`RevisePlan` and `Opinion` are tools that are only described to the model. Neither has a field for
an expected item, a model, a base that was not approved or a cost, and an unknown field makes the
whole answer unreadable. What the model read may come from a document: `revised` holds its answer
to the approved plan, and keeps nothing of one that breaks a rule. An opinion only names items.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, create_model

from app.agents.capabilities.registry import APPROVED_ONLY
from app.agents.mission.plan import Problems, ProposedTask, Room, WebTask, tasks_of
from app.schemas.missions import (
    MAX_ADDED_TASKS,
    MAX_ITEMS,
    Finding,
    MissionCause,
    MissionPlan,
    MissionTask,
)

# What new tasks may put right.
MAY_BE_REVISED: Final[frozenset[MissionCause]] = frozenset(
    {"not_found", "no_source", "wrong_number", "form", "task_failed"}
)


class AddedTask(ProposedTask):
    """One more task. Fill only the settings of its capability."""

    model_config = ConfigDict(extra="forbid")


class RevisePlan(BaseModel):
    """Add the few tasks that can give what is missing."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[AddedTask] = Field(description=f"1 to {MAX_ADDED_TASKS} tasks.")


class AddedWebTask(AddedTask):
    """One more task. Fill only the settings of its capability."""

    capability: str = Field(description=WebTask.model_fields["capability"].description)
    instructions: str = Field(description=WebTask.model_fields["instructions"].description)
    max_documents: int | None = Field(
        default=None, description=WebTask.model_fields["max_documents"].description
    )


# When the approved plan uses the web (spec 037). The addresses of the person were all shown in it.
RevisePlanWithWeb: Final = create_model(
    "RevisePlan",
    __base__=RevisePlan,
    __doc__=RevisePlan.__doc__,
    tasks=(
        list[AddedWebTask],
        Field(description=RevisePlan.model_fields["tasks"].description),
    ),
)


class Opinion(BaseModel):
    """Name the expected items that the result does not really answer."""

    model_config = ConfigDict(extra="ignore")

    doubts: list[int] | None = Field(
        default=None, description="The numbers of the items in doubt; empty if there is none."
    )

    def positions(self, items: int) -> list[int]:
        return sorted({n - 1 for n in self.doubts or [] if 1 <= n <= min(items, MAX_ITEMS)})


def revised(
    answer: RevisePlan | None,
    plan: MissionPlan,
    bases: Sequence[UUID],
    tasks: Sequence[MissionTask],
    done: Mapping[int, object],
    *,
    documents: int,
    pages: int = 0,
    affordable: Callable[[Sequence[MissionTask]], bool],
) -> list[MissionTask] | Problems:
    """The new tasks, to run after `tasks`, or what is wrong with them. `bases`: those of the plan,
    as they were shown. `done`: the positions of the tasks that gave a result. `documents`: how many
    may still be found, `pages` of them on the web. `affordable`: whether the tasks, the new ones
    last, fit in what is left."""
    if answer is None:
        return ("unreadable_answer",)
    found = tasks_of(
        answer.tasks,
        bases,
        Room(
            fewest=1,
            most=MAX_ADDED_TASKS,
            documents=documents,
            pages=pages,
            capabilities={task.capability for task in plan.tasks} - APPROVED_ONLY,
            given={f"t{n + 1}": (tasks[n].capability, n) for n in done},
            first=len(tasks),
        ),
    )
    if isinstance(found, list) and not affordable([*tasks, *found]):
        return ("too_costly",)
    return found


def worth_revising(findings: Sequence[Finding], *, revisions: int, something_read: bool) -> bool:
    """Whether a revision may put right what is missing. What the documents that were read do not
    hold is searched for once more, then told (FR-11)."""
    causes = {f.cause for f in findings if f.item is not None and f.cause in MAY_BE_REVISED}
    if causes == {"not_found"}:
        return revisions == 0 or not something_read
    return bool(causes)
