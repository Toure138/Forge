"""What a run of a Mission receives, what its tasks hand to one another, and how it ends (spec 033,
plan P2 and P4; spec 034, plan P1, P4 and P9).

The route builds one context per run: `Preparing` for a plan, `Executing` for the plan approved. The
request, the plan, the bases and the rights are in it: neither the model nor a document can change
them.
"""

import asyncio
from collections.abc import Awaitable, Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from app.agents.blocks.limits import Meter
from app.agents.blocks.read import DocumentNotes
from app.agents.blocks.search import Found
from app.agents.blocks.write import WrittenText
from app.agents.capabilities.labels import Label
from app.agents.mission.crew import Team
from app.agents.mission.offered import NOTHING, Offered
from app.agents.rag.citations import VerifiedAnswer
from app.core.authz import OrganizationPermission
from app.outgoing.batch import Batch
from app.outgoing.rule import ApprovedRule
from app.schemas.analyses import DocumentReading
from app.schemas.calendar import ApprovalEvent
from app.schemas.emails import NoEmails
from app.schemas.mail import ApprovalEmail
from app.schemas.missions import (
    Finding,
    MissionEnding,
    MissionLimit,
    MissionPlan,
    MissionProblem,
    MissionRevision,
    MissionTool,
    TaskState,
)
from app.services.calculations import Calculated, Calculations, NotCalculable, OpenedTable
from app.services.document_access import DocumentAccess
from app.services.outside import Outside
from app.web.engine import Link
from app.web.session import WebSession


class PlanRejected(Exception):
    """Two answers of the model, none of which Forge can propose. `problems`: closed words."""

    def __init__(self, problems: Sequence[MissionProblem]) -> None:
        super().__init__("the model proposed no plan that follows the rules")
        self.problems = tuple(problems)


@dataclass(frozen=True)
class Preparing:
    """`request`: all that the person wrote for this Mission. `bases`: those they chose and can
    read, with their names. `files`: the names of some uploaded files that they can read there, each
    with its base (spec 058). `earlier`: the requests before, without
    their results. `previous`: the plan they correct."""

    meter: Meter
    request: str
    bases: Sequence[tuple[UUID, str]]
    earlier: Sequence[str] = ()
    previous: MissionPlan | None = None
    may_ask: bool = True
    web: bool = False  # may the plan use it (spec 037)
    offered: Offered = NOTHING  # the services that it may use (spec 044)
    today: date | None = None
    files: Sequence[tuple[UUID, str]] = field(default=(), repr=False)


# Another access of the same person: to these bases only, or to all of the Mission when None.
OpenAccess = Callable[[Sequence[UUID] | None], DocumentAccess]


async def _ignore(states: Sequence[TaskState], revisions: Sequence[MissionRevision]) -> None:
    return None


async def _untold(task: int) -> None:
    return None


def _forget(*_: object) -> None:
    return None


class SendingNotAgreed(Exception):
    """FR-22; spec 037, FR-6 and FR-7: a text that comes from private data does not leave."""


@dataclass(frozen=True)
class Proposed:
    """What would leave for the web, exactly: the words of a search, or addresses."""

    kind: Literal["search", "pages"]
    texts: tuple[str, ...]


@dataclass(frozen=True)
class Listed:
    """What the person approves line by line (spec 044, FR-4, FR-9): the emails or the events found,
    or the calls of `tool`, each in its canonical form."""

    kind: Literal["mail", "calendar", "calls"]
    emails: tuple[ApprovalEmail, ...] = ()
    events: tuple[ApprovalEvent, ...] = ()
    tool: MissionTool | None = None

    @property
    def lines(self) -> int:
        calls = self.tool.calls if self.tool is not None else ()
        return len(self.emails) + len(self.events) + len(calls)


async def _nobody_agrees(proposed: Proposed) -> tuple[str, ...] | None:
    return None


async def _no_email() -> int | None:
    return None


async def _nobody_keeps(listed: Listed) -> frozenset[int] | None:
    return None


class Kept:
    """What a Mission already has, so that nothing is paid twice (FR-5): a document read, a search.
    Two tasks that want the same thing at the same time: the second one waits for the first."""

    def __init__(self) -> None:
        self._made: dict[Hashable, Any] = {}
        self._locks: dict[Hashable, asyncio.Lock] = {}

    async def once[T](
        self,
        key: Hashable,
        make: Callable[[], Awaitable[T]],
        *,
        again: Callable[[T], Awaitable[T]],
        worth: Callable[[T], bool],
    ) -> T:
        """What `make` gives, kept if it is `worth` it; then `again` with it, for the rights of the
        moment."""
        async with self._locks.setdefault(key, asyncio.Lock()):
            if key not in self._made:
                found = await make()
                if worth(found):
                    self._made[key] = found
                return found
        kept: T = self._made[key]
        return await again(kept)


@dataclass(frozen=True)
class Executing:
    """`plan`: the one that was approved. `levels`: the level of each base now, by identifier.
    `allowed`: whether the person still has a permission. `record`: told of the state of the tasks,
    and of the revisions, each time one changes. `note`: of what each task read and the limits it
    reached, for the usage log, whatever comes of the Mission; `calculated`: of each calculation, or
    why there is none. `names`: those of the bases, for a
    revision. `parallel`: how many tasks may work together. `verifying`: whether the result is
    checked against what is expected, and the plan revised. `calculations`: what reads tables and
    calculates (spec 035). `web`: the web of this run (spec 037), whose pages `open_access` serves;
    `agree`: asks the person whether these exact texts may leave, and gives what may, None when they
    refuse or do not answer. `team`: the models of an automatic choice (spec 038), None for the one
    the graph was built with; `redone`: told of a task about to be done again by the rank above.
    `outside`: what this run takes from the mail, the calendar and a tool (spec 044), that
    `open_access` serves; `approve`: shows a list to the person, and gives the positions that they
    keep, None when they refuse or do not answer. `emails`: how many emails a batch may have
    now, for a plan that wants some; None once it may not (spec 041). `rule`: the one by which these
    emails may leave (spec 045): its calculation and its text take the place of the model's."""

    meter: Meter
    plan: MissionPlan
    request: str
    now: datetime
    open_access: OpenAccess
    levels: Callable[[], Awaitable[Mapping[UUID, str]]]
    allowed: Callable[[OrganizationPermission], Awaitable[bool]]
    record: Callable[[Sequence[TaskState], Sequence[MissionRevision]], Awaitable[None]] = _ignore
    note: Callable[[Sequence["DocumentRead"], Sequence[MissionLimit]], None] = _forget
    calculated: Callable[[Calculated | NotCalculable], None] = _forget
    names: Mapping[UUID, str] = field(default_factory=dict)
    parallel: int = 3
    verifying: bool = True
    fixed_shares: bool = False  # of the material of a writing (spec 038, FR-11)
    calculations: Calculations | None = field(default=None, repr=False, compare=False)
    web: WebSession | None = field(default=None, repr=False, compare=False)
    agree: Callable[[Proposed], Awaitable[tuple[str, ...] | None]] = _nobody_agrees
    outside: Outside | None = field(default=None, repr=False, compare=False)
    approve: Callable[[Listed], Awaitable[frozenset[int] | None]] = _nobody_keeps
    emails: Callable[[], Awaitable[int | None]] = _no_email
    rule: ApprovedRule | None = field(default=None, repr=False, compare=False)
    kept: Kept = field(default_factory=Kept, repr=False, compare=False)
    team: Team | None = field(default=None, repr=False, compare=False)
    redone: Callable[[int], Awaitable[None]] = _untold


@dataclass(frozen=True)
class NamedCalculation:
    """The calculation of the task `place`, that a text cites as `C3`, from 1."""

    place: int
    made: Calculated

    @property
    def id(self) -> str:
        return f"C{self.place + 1}"


@dataclass(frozen=True)
class Handed:
    """The result of a task, for those that wait for it: documents, notes, tables, a calculation or
    a text; and its label, never less strict than those of what it received. It lives in memory only
    (FR-25). `calculations`: this one or, with a text, those it was written from."""

    label: Label
    found: Found | None = None
    notes: tuple[DocumentNotes, ...] = ()
    text: WrittenText | None = None
    tables: tuple[OpenedTable, ...] = ()
    links: tuple[Link, ...] = ()
    calculations: tuple[NamedCalculation, ...] = ()


@dataclass(frozen=True)
class DocumentRead:
    document_id: UUID
    knowledge_base_id: UUID
    reading: DocumentReading


@dataclass(frozen=True)
class Done:
    """The end of a Mission: a verified text, that of its last task or, if that one failed, the last
    text finished before it (`failures`, to log their class and never their text). `states`: of the
    tasks of the plan, then of those of its `revisions`. `calculations`: those that the text was
    written from, by the number it cites them with; `drawable`: those of which every number it shows
    in a table is right. `executed`: of a complete one, the plan that gave the text, when it is not
    the one approved (spec 039). `emails`: of a plan that wants some, those that wait for the
    person, or why there is none (spec 041)."""

    answer: VerifiedAnswer
    states: tuple[TaskState, ...]
    readings: tuple[DocumentRead, ...]
    limits: tuple[MissionLimit, ...]
    truncated: bool
    ending: MissionEnding
    label: Label
    findings: tuple[Finding, ...] = ()
    revisions: tuple[MissionRevision, ...] = ()
    calculations: Mapping[int, NamedCalculation] = field(default_factory=dict)
    drawable: frozenset[int] = frozenset()
    executed: MissionPlan | None = field(default=None, repr=False)
    failures: tuple[Exception, ...] = field(default=(), repr=False, compare=False)
    emails: Batch | NoEmails | None = field(default=None, repr=False)

    @property
    def incomplete(self) -> bool:
        return self.ending != "complete"
