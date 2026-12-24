"""What the steps of a workflow hand to one another (spec 018; plan « Le graphe », « Ce qui est
gardé pendant une validation »).

Identifiers and sizes only, where a run may wait for an approval: the names and the passages are
read again each time, with the rights of the moment.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.schemas.workflows import AskStep, ReadStep, WorkflowStep, WriteStep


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
    (FR-25)."""

    documents: tuple[FoundDocument, ...]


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
