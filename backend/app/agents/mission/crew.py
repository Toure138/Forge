"""Which model does which work of a Mission (spec 038, plan P4 and P5; FR-7, FR-8, FR-10; ADR-0030).

Two models at most: the balanced one, which is that of the conversation, and the strong one of the
organization. Nothing in a Mission asks for the fast one. `strength_of` is a rule: it reads the
approved plan, never a document nor what a model answered.

| Work | Model |
|---|---|
| Prepare the plan, revise it | strong |
| Read, calculate, write, give an opinion | balanced |
| The last writing, of a comparison: 3 expected items or more, several documents | strong |

A model chosen by the person does everything (`Crew.alone`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from langchain_core.language_models import BaseChatModel

from app.core.llm import ModelEntry
from app.schemas.missions import MissionTask

MissionStrength = Literal["balanced", "strong"]
MANY_ITEMS: Final = 3
# The tasks that may be done again, one rank above, when the answers of their model are of no use.
MAY_BE_REDONE: Final = frozenset({"calculate", "write"})
ASKS_A_MODEL: Final = MAY_BE_REDONE | {"read"}
# Those that give documents to read, or what is read like them.
_SOURCES: Final = frozenset({"search", "web_read", "mail", "calendar", "tool"})


def asks_a_model(task: MissionTask) -> bool:
    """A tool too, when the plan does not hold its calls (spec 044)."""
    return task.capability in ASKS_A_MODEL or (task.tool is not None and not task.tool.calls)


@dataclass(frozen=True)
class Crew:
    balanced: ModelEntry
    strong: ModelEntry

    @classmethod
    def alone(cls, entry: ModelEntry) -> "Crew":
        return cls(entry, entry)

    @property
    def is_alone(self) -> bool:
        return self.balanced.id == self.strong.id

    @property
    def entries(self) -> tuple[ModelEntry, ...]:
        return (self.balanced,) if self.is_alone else (self.balanced, self.strong)

    def of(self, strength: MissionStrength) -> ModelEntry:
        return self.strong if strength == "strong" else self.balanced

    def above(self, strength: MissionStrength) -> ModelEntry | None:
        """The model of the rank above, if it is another one."""
        return None if strength == "strong" or self.is_alone else self.strong

    def for_tasks(
        self, tasks: Sequence[MissionTask], *, items: int
    ) -> tuple[ModelEntry | None, ...]:
        """The model of each task, what a person is shown before they approve; None: it asks
        nothing of one."""
        return tuple(
            self.of(strength_of(tasks, n, items=items)) if asks_a_model(task) else None
            for n, task in enumerate(tasks)
        )


@dataclass(frozen=True)
class Team:
    """The crew of a run, with the client of each model, by its id."""

    crew: Crew
    models: Mapping[str, BaseChatModel]

    @classmethod
    def alone(cls, model: BaseChatModel, entry: ModelEntry) -> "Team":
        return cls(Crew.alone(entry), {entry.id: model})

    def model(self, entry: ModelEntry) -> BaseChatModel:
        return self.models[entry.id]


def strength_of(tasks: Sequence[MissionTask], n: int, *, items: int) -> MissionStrength:
    """`items`: how many things the result must hold."""
    last = n == len(tasks) - 1 and tasks[n].capability == "write"
    return "strong" if last and items >= MANY_ITEMS and _several_documents(tasks, n) else "balanced"


def _several_documents(tasks: Sequence[MissionTask], n: int) -> bool:
    """Whether the tasks that `n` owes something to may read more than one document. A search
    without a maximum may."""
    owed, left = set[int](), list(tasks[n].after)
    while left:
        waited = left.pop()
        if waited not in owed:
            owed.add(waited)
            left += tasks[waited].after
    sources = [tasks[one] for one in owed if tasks[one].capability in _SOURCES]
    return any(one.max_documents is None for one in sources) or (
        sum(one.max_documents or 0 for one in sources) > 1
    )
