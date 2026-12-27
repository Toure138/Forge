"""What a run of a workflow receives, what its steps hand to one another, and how it ends (spec
018; plan « Le graphe », « Ce qui est gardé pendant une validation »).

Identifiers and sizes only, where a run may wait for an approval: the names and the passages are
read again each time, with the rights of the moment.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.agents.blocks.limits import Meter
from app.agents.blocks.write import WrittenText
from app.agents.rag.citations import VerifiedAnswer
from app.agents.workflow.mail import FoundEmails
from app.schemas.analyses import DocumentReading
from app.schemas.workflows import AskStep, ReadStep, WorkflowLimit, WorkflowStep, WriteStep
from app.services.document_access import DocumentAccess
from app.services.mail_access import FoundEmail, MailAccess


@dataclass(frozen=True)
class FoundDocument:
    """`characters`: its length. `passages`: those that are useful, the most relevant first; none
    for a recent document, which is taken from its beginning."""

    document_id: UUID
    knowledge_base_id: UUID
    characters: int
    passages: tuple[UUID, ...]


@dataclass(frozen=True)
class Found:
    """What « Chercher » gives, in the order the documents will be read. Empty: nothing found
    (FR-25). `limited`: the limit of the operator, lower than what the step asks, left some out."""

    documents: tuple[FoundDocument, ...]
    limited: bool = False


@dataclass(frozen=True)
class DocumentRead:
    """How a document was read, never why (FR-29); its name is read again when it is shown."""

    document_id: UUID
    reading: DocumentReading


@dataclass(frozen=True)
class Held:
    """What the run holds between two steps, and all that an approval may keep: `material`, what
    was found then the last text written, and what the end will tell of the whole run. Never the
    notes of « Lire »: no approval follows it (FR-5)."""

    material: Found | FoundEmails | WrittenText = Found(())
    readings: tuple[DocumentRead, ...] = ()
    limits: tuple[WorkflowLimit, ...] = ()
    truncated: bool = False  # a text, this one or one it takes up, was cut by its maximum
    emails: tuple[FoundEmail, ...] = ()


@dataclass(frozen=True)
class WorkflowContext:
    """One segment of a run. `steps`, `answers` and `now` are those of the launch; the access and
    the meter are new for each segment. `renew_access` gives another access of the same person,
    for a second attempt: this one no longer asks a Google that gave no answer. `start`: 0 at the
    launch; after an approval, the step that follows it, with what was held, less the documents
    removed."""

    access: DocumentAccess | MailAccess
    renew_access: Callable[[], DocumentAccess | MailAccess]
    meter: Meter
    steps: Sequence[WorkflowStep]
    answers: Sequence[str]
    now: datetime
    start: int = 0
    held: Held = Held()


@dataclass(frozen=True)
class Waiting:
    """The segment reached an approval, the step `step_index`."""

    step_index: int
    held: Held


@dataclass(frozen=True)
class Finished:
    """The end of the run, its result verified with the rights of the moment. `answer`: None when no
    document was found (FR-25). `failed_step`: the step that failed after this text was finished
    (FR-24), and `failure`, to log its class and never its text."""

    answer: VerifiedAnswer | None
    readings: tuple[DocumentRead, ...]
    limits: tuple[WorkflowLimit, ...]
    truncated: bool
    incomplete: bool
    failed_step: int | None = None
    failure: Exception | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class StepRequest:
    """What a person asks of a paid step: its name, its instructions, and the answers given at the
    launch with their questions (FR-4). Untrusted, like a document (FR-31)."""

    name: str
    instructions: str
    answers: tuple[tuple[str, str], ...]  # question, answer; those left empty are absent


def request_of(
    step: ReadStep | WriteStep, steps: Sequence[WorkflowStep], answers: Sequence[str]
) -> StepRequest:
    """`answers`: those of the launch of `steps`, one for each question, in order."""
    questions = [q.text for s in steps if isinstance(s, AskStep) for q in s.questions]
    given = zip(questions, answers, strict=True)
    return StepRequest(
        step.name, step.instructions, tuple((q, answer) for q, answer in given if answer.strip())
    )
