"""What a run of the Analyst receives, and what it gives back (spec 012; plan « Conception de
l'agent »; ADR-0014).

The route builds one context per run: `Preparing` for a plan, `Analyzing` for the plan approved.
The access to the documents, the meter, the request and the plan are in it, never in the state.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.agents.blocks.limits import Meter
from app.agents.rag.citations import VerifiedAnswer
from app.schemas.analyses import AnalysisLimit, DocumentReading, PlannedDocument
from app.services.analyses import Analysis, NewPlan
from app.services.document_access import DocumentAccess
from app.services.search import Passage


class PreparationFailed(Exception):
    """C1: the model proposed nothing that can be used, twice. No plan."""

    def __init__(self) -> None:
        super().__init__("the model gave no usable answer while preparing")


def _ignore(document_id: UUID, reading: DocumentReading, limits: Sequence[AnalysisLimit]) -> None:
    return None


@dataclass(frozen=True)
class AnalystContext:
    access: DocumentAccess
    meter: Meter


@dataclass(frozen=True)
class Preparing(AnalystContext):
    """`history`: `services.analyses.history`, oldest first. Its results come from documents."""

    request: str
    history: Sequence[tuple[str, str | None]] = ()


@dataclass(frozen=True)
class Analyzing(AnalystContext):
    """`plan`: the analysis as approved, without the documents removed. `record_reading` is told
    of each document once its reading is over, for the usage log, whatever comes next."""

    plan: Analysis
    record_reading: Callable[[UUID, DocumentReading, Sequence[AnalysisLimit]], None] = _ignore


@dataclass(frozen=True)
class Candidate:
    """A document the model may choose, with the passages the searches found in it, best first."""

    document_id: UUID
    name: str
    passages: tuple[Passage, ...]


@dataclass(frozen=True)
class Proposal:
    """The end of a preparation. No document in `plan`: nothing to approve (FR-6)."""

    plan: NewPlan
    documents: list[PlannedDocument]  # those of `plan`, as shown
    may_stop_early: bool
    listing_incomplete: bool


@dataclass(frozen=True)
class Analyzed:
    """The end of an analysis: the verified result, and how each document of the plan was read.
    No note nor draft."""

    answer: VerifiedAnswer
    readings: Mapping[UUID, DocumentReading]
    limits: list[AnalysisLimit]  # those of the preparation included
    truncated: bool
    incomplete: bool
