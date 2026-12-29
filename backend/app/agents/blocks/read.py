"""« Lire »: the notes of one document of the approved plan, or of a list (spec 012; plan « Lire un
document », « Limites »; FR-7, FR-9, FR-11, FR-15, FR-16, FR-20, FR-25; spec 018).

The passages are read through the access of the person, up to the document's share, then sent
part by part, each in a call of its own. Before each call, the rights on the passages it holds are
read again, Drive included: once lost, what was noted is dropped and the document is « unread »,
like one that failed, without a reason. Two failures at most per document; an empty or cut output
is one of them, and a busy provider is given a moment before the second attempt. Notes live in
memory only (FR-22).
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Final, Protocol
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agents.blocks.access import SourceAccess
from app.agents.blocks.limits import (
    MAX_INPUT_BYTES,
    PART_BYTES,
    CallFailed,
    LimitReached,
    Meter,
)
from app.agents.blocks.prompts import passage_element, read_messages
from app.agents.rag.citations import cited_chunk_ids
from app.agents.rag.prompts import escape_text
from app.core.llm import input_bytes, output_problem
from app.schemas.analyses import AnalysisLimit, DocumentReading
from app.services.document_access import READING, PlannedReading
from app.services.search import Passage

# The notes, measured as they are sent to write: escaped.
NOTES_BYTES: Final = 80_000  # of the whole analysis
DOCUMENT_NOTES_BYTES: Final = 20_000


class ReadingMessages(Protocol):
    """Writes the call that reads `passages`, one part of the document `name`: everything escaped,
    each passage as a `prompts.passage_element`, by which the parts are measured. `characters`: the
    length the notes should stay under."""

    def __call__(
        self, understanding: str, name: str, passages: Sequence[Passage], /, *, characters: int
    ) -> list[BaseMessage]: ...


@dataclass(frozen=True)
class DocumentNotes:
    """What was drawn from a document: lines that each cite one of `passages`. Untrusted."""

    document_id: UUID
    reading: DocumentReading = "unread"
    name: str = ""
    lines: tuple[str, ...] = ()
    passages: tuple[Passage, ...] = ()  # those the lines cite
    first_read: UUID | None = None
    limits: tuple[AnalysisLimit, ...] = ()  # that cut this reading

    @property
    def to_check(self) -> list[UUID]:
        """The passages whose rights stand for the document's: those noted, else one it read."""
        noted = [passage.chunk_id for passage in self.passages]
        return noted or ([] if self.first_read is None else [self.first_read])


def notes_share(documents: int) -> int:
    """The bytes of notes each document of the analysis may leave."""
    return min(DOCUMENT_NOTES_BYTES, NOTES_BYTES // documents)


def shares(sizes: Sequence[int], volume: int) -> list[int]:
    """How many characters to read of documents of `sizes`: the shortest ones whole, the long ones
    sharing the rest equally (plan « Répartition du volume »)."""
    given = [0] * len(sizes)
    for n, place in enumerate(sorted(range(len(sizes)), key=lambda place: sizes[place])):
        given[place] = min(sizes[place], volume // (len(sizes) - n))
        volume -= given[place]
    return given


async def read_document(
    model: BaseChatModel,
    access: SourceAccess,
    meter: Meter,
    document: PlannedReading,
    *,
    understanding: str,
    near: Sequence[float] | None,
    notes_bytes: int,
    messages_of: ReadingMessages = read_messages,
) -> DocumentNotes:
    """Read `document` once. `near` (`search.ranking_vector`, the same for the whole analysis)
    chooses the passages of a document longer than its share; None: its beginning. `messages_of`
    writes each call, from `understanding` as it is: by default, that of the Analyst. A model no
    longer permitted, a stopped run and a refused key are raised: they concern them all."""
    unread = DocumentNotes(document.document_id)
    share = min(document.planned_characters, meter.characters_left)
    if share < document.planned_characters:
        unread = replace(unread, limits=("volume",))
    if share <= 0 or not meter.may_try(document.document_id):
        return unread
    text = await access.read(document.document_id, max_characters=share, near=near)
    if text is None:
        return unread
    found = replace(unread, name=text.name)
    empty = messages_of(understanding, text.name, [], characters=DOCUMENT_NOTES_BYTES)
    parts, complete = _parts(text.passages, min(PART_BYTES, MAX_INPUT_BYTES - input_bytes(empty)))
    complete = complete and text.complete
    left = min(notes_bytes, DOCUMENT_NOTES_BYTES)

    for n, part in enumerate(parts):
        room = left // (len(parts) - n)
        # Fewer characters than bytes: accents and quotes take several once escaped.
        messages = messages_of(understanding, text.name, part, characters=room * 2 // 3)
        chunk_ids = [passage.chunk_id for passage in part]
        meter.count_characters(sum(len(passage.text) for passage in part))
        answer: str | None = None
        failed: CallFailed | None = None
        while answer is None and meter.may_try(document.document_id):
            try:
                if failed is not None:
                    await meter.pause(failed, "read")
                if not await access.still_citable(chunk_ids, bounds=READING) >= set(chunk_ids):
                    return unread
                failed = None
                answer = await _answer(model, meter, messages)
            except LimitReached as reached:
                found = replace(found, limits=(*found.limits, reached.limit))
                break
            except CallFailed as error:
                if error.fatal:
                    raise
                failed = error
            if answer is None:
                meter.count_failure(document.document_id)
        if answer is None:
            complete = False
            break
        kept, cut = _notes(answer, part, room)
        complete = complete and not cut
        cited = {i for line in kept for i in cited_chunk_ids(line, part)}
        left -= sum(note_size(line) for line in kept)
        found = replace(
            found,
            reading="partial",
            lines=(*found.lines, *kept),
            passages=(*found.passages, *(p for p in part if p.chunk_id in cited)),
            first_read=found.first_read or chunk_ids[0],
        )
    if found.reading == "unread":
        return replace(unread, limits=found.limits)
    return replace(found, reading="full") if complete else found


class DocumentToRead(Protocol):
    """A document found (`blocks.search.FoundDocument`): `characters`, its length."""

    @property
    def document_id(self) -> UUID: ...
    @property
    def knowledge_base_id(self) -> UUID: ...
    @property
    def characters(self) -> int: ...


class ReadOne(Protocol):
    """Reads one document (`read_document`) with the messages of its caller."""

    async def __call__(
        self, document: PlannedReading, /, *, near: Sequence[float] | None, notes_bytes: int
    ) -> DocumentNotes: ...


async def read_documents(
    meter: Meter,
    documents: Sequence[DocumentToRead],
    *,
    read_one: ReadOne,
    near: Callable[[], Awaitable[Sequence[float] | None]],
    on_limits: Callable[[Sequence[AnalysisLimit]], None],
    on_read: Callable[[Sequence[DocumentNotes]], None],
) -> list[DocumentNotes]:
    """The notes of every document of a list, in order, up to the first limit: what was read then
    serves to write (spec 018, FR-23), the others are « unread ». `near`: what ranks the passages of
    the documents too long to be read whole, asked for only then. `on_limits` and `on_read` are
    told at once."""
    given = shares([document.characters for document in documents], meter.characters_left)
    ranking = None
    if any(share < d.characters for share, d in zip(given, documents, strict=True)):
        on_limits(["volume"])
        ranking = await near()
    notes: list[DocumentNotes] = []
    for document, share in zip(documents, given, strict=True):
        found = await read_one(
            PlannedReading(
                document.document_id, document.knowledge_base_id, share, document.characters
            ),
            near=ranking,
            notes_bytes=notes_share(len(documents)),
        )
        notes.append(found)
        on_read(notes)
        if found.limits:
            on_limits(found.limits)
            break
    return [*notes, *(DocumentNotes(d.document_id) for d in documents[len(notes) :])]


def _parts(passages: Sequence[Passage], room: int) -> tuple[list[list[Passage]], bool]:
    """The passages in parts of `room` bytes at most; False: one of them could not fit alone."""
    parts: list[list[Passage]] = []
    used, complete = room, True
    for passage in passages:
        size = len(passage_element(passage).encode()) + 1
        if size > room:
            complete = False
            continue
        if used + size > room:
            parts.append([])
            used = 0
        parts[-1].append(passage)
        used += size
    return parts, complete


async def _answer(model: BaseChatModel, meter: Meter, messages: list[BaseMessage]) -> str | None:
    """The text of one call; None when it cannot be used: an output that is empty or cut, or a tool
    call instead of notes."""
    answer = await meter.call(model, messages, stage="read")
    text = str(answer.text)
    return None if output_problem(answer) or not text.strip() else text


def _notes(answer: str, part: Sequence[Passage], room: int) -> tuple[list[str], bool]:
    """The lines of `answer` that cite a passage of this part, `room` bytes at most, and whether
    some were left out for lack of room."""
    kept: list[str] = []
    for line in map(str.strip, answer.splitlines()):
        if not cited_chunk_ids(line, part):
            continue
        room -= note_size(line)
        if room < 0:
            return kept, True
        kept.append(line)
    return kept, False


def note_size(line: str) -> int:
    """The bytes a line of notes takes once sent to write."""
    return len(escape_text(line).encode("utf-8", "surrogatepass")) + 1
