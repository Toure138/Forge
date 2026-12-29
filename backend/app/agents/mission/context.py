"""What a run of a Mission receives, what its tasks hand to one another, and how it ends (spec 033,
plan P2 and P4).

The route builds one context per run: `Preparing` for a plan, `Executing` for the plan approved. The
request, the plan, the bases and the rights are in it: neither the model nor a document can change
them.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.agents.blocks.limits import Meter
from app.agents.blocks.read import DocumentNotes
from app.agents.blocks.search import Found
from app.agents.blocks.write import WrittenText
from app.agents.capabilities.labels import Label
from app.agents.rag.citations import VerifiedAnswer
from app.core.authz import OrganizationPermission
from app.schemas.analyses import DocumentReading
from app.schemas.missions import MissionLimit, MissionPlan, MissionProblem, TaskState
from app.services.document_access import DocumentAccess


class PlanRejected(Exception):
    """Two answers of the model, none of which Forge can propose. `problems`: closed words."""

    def __init__(self, problems: Sequence[MissionProblem]) -> None:
        super().__init__("the model proposed no plan that follows the rules")
        self.problems = tuple(problems)


@dataclass(frozen=True)
class Preparing:
    """`request`: all that the person wrote for this Mission. `bases`: those they chose and can
    read, with their names, and nothing else of them. `earlier`: the requests before, without
    their results. `previous`: the plan they correct."""

    meter: Meter
    request: str
    bases: Sequence[tuple[UUID, str]]
    earlier: Sequence[str] = ()
    previous: MissionPlan | None = None
    may_ask: bool = True


# Another access of the same person: to these bases only, or to all of the Mission when None.
OpenAccess = Callable[[Sequence[UUID] | None], DocumentAccess]


async def _ignore(states: Sequence[TaskState]) -> None:
    return None


def _forget(readings: Sequence["DocumentRead"], limits: Sequence[MissionLimit]) -> None:
    return None


@dataclass(frozen=True)
class Executing:
    """`plan`: the one that was approved. `levels`: the level of each base now, by identifier.
    `allowed`: whether the person still has a permission. `record`: told of the state of the tasks
    each time one changes. `note`: of what each task read and the limits it reached, for the usage
    log, whatever comes of the Mission."""

    meter: Meter
    plan: MissionPlan
    request: str
    now: datetime
    open_access: OpenAccess
    levels: Callable[[], Awaitable[Mapping[UUID, str]]]
    allowed: Callable[[OrganizationPermission], Awaitable[bool]]
    record: Callable[[Sequence[TaskState]], Awaitable[None]] = _ignore
    note: Callable[[Sequence["DocumentRead"], Sequence[MissionLimit]], None] = _forget


@dataclass(frozen=True)
class Handed:
    """The result of a task, for those that wait for it: documents, notes or a text; and its label,
    never less strict than those of what it received. It lives in memory only (FR-25)."""

    label: Label
    found: Found | None = None
    notes: tuple[DocumentNotes, ...] = ()
    text: WrittenText | None = None


@dataclass(frozen=True)
class DocumentRead:
    document_id: UUID
    knowledge_base_id: UUID
    reading: DocumentReading


@dataclass(frozen=True)
class Done:
    """The end of a Mission: a verified text, that of its last task or, if that one failed, the last
    text finished before it (`failures`, to log their class and never their text)."""

    answer: VerifiedAnswer
    states: tuple[TaskState, ...]
    readings: tuple[DocumentRead, ...]
    limits: tuple[MissionLimit, ...]
    truncated: bool
    incomplete: bool
    label: Label
    failures: tuple[Exception, ...] = field(default=(), repr=False, compare=False)
