"""« Rédiger »: the result, from the notes, then its citations (spec 012; plan « Lecture et
rédaction », « Limites »; FR-8, FR-10, FR-12, FR-16, FR-20, FR-25).

`write` asks again for the rights on every document that was read, drops what was noted of those
lost, then makes the call: the notes are its only source. `verify` asks once more, and keeps only
the citations of passages noted during this analysis and still readable (`rag.citations`). A draft
is never shown before `verify`.

A workflow (spec 018; plan « Rédiger »; FR-4, FR-20, FR-28) also writes from passages, right after
a search (`write_from_passages`: the same rules), and takes up a text already written (`rewrite`).
Such a text (`to_keep`) carries its sources by identifier, and one passage of every document its
writing was given, even never cited: nobody can tell what it owes to each. So here a single one
out of reach stops everything (`read_again`), where a note is merely dropped.
"""

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from itertools import zip_longest
from typing import Final, Protocol
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agents.blocks.limits import MAX_INPUT_BYTES, CallFailed, LimitReached, Meter
from app.agents.blocks.prompts import passage_element, write_messages
from app.agents.blocks.read import NOTES_BYTES, DocumentNotes, note_size
from app.agents.rag.citations import NOT_FOUND, VerifiedAnswer, short_id, verify_citations
from app.agents.rag.zones import read_zones
from app.core.llm import input_bytes, output_problem
from app.services.document_access import DocumentAccess
from app.services.search import Passage

# Of one writing, measured as they are sent: escaped.
PASSAGES_BYTES: Final = 40_000
PREVIOUS_TEXT_BYTES: Final = 50_000
_NUMBER: Final = re.compile(r"\[([0-9]{1,3})\]")


class AccessLost(Exception):
    """FR-16: this person can read none of the documents any more; or not every one that a text
    taken up relies on (spec 018, FR-28). No result."""


class NothingRead(Exception):
    """Not one document of the plan was read, whatever the reason: no result, not even « not
    found », which would say that something was looked at."""

    def __init__(self) -> None:
        super().__init__("no document of the plan could be read")


class WritingFailed(Exception):
    """C2: the model wrote nothing, and may not try again."""

    def __init__(self) -> None:
        super().__init__("the writing of the analysis is empty")


class WritingMessages(Protocol):
    """Writes the call that gives the result, from the `notes` of each document, its name and its
    lines: everything escaped."""

    def __call__(
        self, request: str, understanding: str, notes: Sequence[tuple[str, Sequence[str]]], /
    ) -> list[BaseMessage]: ...


# The same from the passages of each document, its name and those given of it, each written as a
# `prompts.passage_element`; then from the text taken up, whose sources are cited by short id.
PassagesMessages = Callable[[Sequence[tuple[str, Sequence[Passage]]]], list[BaseMessage]]
RewritingMessages = Callable[[str], list[BaseMessage]]


@dataclass(frozen=True)
class Draft:
    """What the model wrote, not verified; `documents` as they were just before. `supports`: those
    of the text it takes up, if any."""

    text: str
    documents: list[DocumentNotes]
    truncated: bool = False
    supports: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class Result:
    answer: VerifiedAnswer
    documents: list[DocumentNotes]
    truncated: bool


@dataclass(frozen=True)
class WrittenText:
    """A verified text that another writing takes up, or that waits for an approval. Neither name
    nor passage: `text` cites `sources` by short id; `supports` holds one passage for each document
    that was given to a writing it comes from."""

    text: str
    sources: tuple[UUID, ...]
    supports: tuple[UUID, ...]


async def write(
    model: BaseChatModel,
    access: DocumentAccess,
    meter: Meter,
    *,
    request: str,
    understanding: str,
    documents: Sequence[DocumentNotes],
    messages_of: WritingMessages = write_messages,
) -> Draft:
    """The draft of the result from the notes of `documents`, those of the plan, read or not.
    Nothing noted: « not found », without a call. An empty text or an error is tried again once,
    if the limits allow it, with the rights of that moment. `messages_of` writes the call, from
    `request` and `understanding` as they are: by default, that of the Analyst."""

    fitted: list[DocumentNotes] = []

    def messages(notes: Sequence[tuple[str, Sequence[str]]]) -> list[BaseMessage]:
        return messages_of(request, understanding, notes)

    async def prepare() -> list[BaseMessage] | None:
        nonlocal documents, fitted
        documents = await _still_readable(access, documents)
        fitted = list(documents)
        if not any(document.lines for document in documents):
            return None
        fitted = _fitted(messages, documents)
        return messages([(document.name, document.lines) for document in fitted if document.lines])

    text, truncated = await _attempts(model, meter, prepare)
    return Draft(text, fitted, truncated)


async def write_from_passages(
    model: BaseChatModel,
    access: DocumentAccess,
    meter: Meter,
    *,
    documents: Sequence[DocumentNotes],
    messages_of: PassagesMessages,
) -> Draft:
    """The draft of a text from the `passages` of `documents`, the best of each first (they have no
    notes): `PASSAGES_BYTES` at most, shared between them. Otherwise like `write`. A document of
    which nothing was given is « unread »."""
    fitted: list[DocumentNotes] = []

    async def prepare() -> list[BaseMessage] | None:
        nonlocal documents, fitted
        documents = await _still_readable(access, documents)
        names: list[tuple[str, Sequence[Passage]]] = [(d.name, ()) for d in documents if d.passages]
        around = input_bytes(messages_of(names))
        fitted = _shared(documents, min(PASSAGES_BYTES, MAX_INPUT_BYTES - around))
        given = [(document.name, document.passages) for document in fitted if document.passages]
        return messages_of(given) if given else None

    text, truncated = await _attempts(model, meter, prepare)
    return Draft(text, fitted, truncated)


async def rewrite(
    model: BaseChatModel,
    access: DocumentAccess,
    meter: Meter,
    *,
    previous: WrittenText,
    messages_of: RewritingMessages,
) -> Draft:
    """The draft of a text from `previous` alone, `PREVIOUS_TEXT_BYTES` at most: only its sources
    may be cited. `AccessLost`: nothing is sent once one of its documents is out of reach
    (`read_again`, before each attempt). A text without any source gives none: no call. The
    `documents` of the draft are those of its sources, and say nothing of how they were read."""
    if not previous.sources:
        return Draft(NOT_FOUND, [], supports=previous.supports)
    room = min(PREVIOUS_TEXT_BYTES, MAX_INPUT_BYTES - input_bytes(messages_of("")))
    given = _first_lines(previous.text, room)
    sources: list[Passage] = []

    async def prepare() -> list[BaseMessage]:
        nonlocal sources
        sources = await read_again(access, previous)
        return messages_of(given)

    text, truncated = await _attempts(model, meter, prepare)
    by_document: dict[UUID, list[Passage]] = {}
    for passage in sources:
        by_document.setdefault(passage.document_id, []).append(passage)
    documents = [
        DocumentNotes(document_id, "partial", passages[0].document_name, passages=tuple(passages))
        for document_id, passages in by_document.items()
    ]
    return Draft(text, documents, truncated or given != previous.text, previous.supports)


async def read_again(access: DocumentAccess, text: WrittenText) -> list[Passage]:
    """The sources of `text`, in their order, to write it again or to show it
    (`verify_citations`), with the rights of the moment. `AccessLost` if a single one of them, or
    of its supports, is missing, for whatever reason."""
    wanted = list(dict.fromkeys([*text.sources, *text.supports]))
    found = {passage.chunk_id: passage for passage in await access.passages(wanted)}
    if len(found) != len(wanted):
        raise AccessLost
    return [found[chunk_id] for chunk_id in text.sources]


def to_keep(draft: Draft, result: Result) -> WrittenText:
    """`result`, the verified `draft`, as the next step takes it up. Its supports come from the
    draft: a document lost since then has already served to write."""
    sources = tuple(citation.chunk_id for citation in result.answer.citations)

    def by_identifier(marker: re.Match[str]) -> str:
        n = int(marker.group(1))
        return f"[{short_id(sources[n - 1])}]" if 1 <= n <= len(sources) else ""

    text, written, at = result.answer.answer, "", 0
    for zone in read_zones(text):  # a number there is no source: it stays
        written += _NUMBER.sub(by_identifier, text[at : zone.start]) + text[zone.start : zone.end]
        at = zone.end
    written += _NUMBER.sub(by_identifier, text[at:])
    given = tuple(d.passages[0].chunk_id for d in draft.documents if d.passages)
    return WrittenText(written, sources, draft.supports or given)


async def _attempts(
    model: BaseChatModel, meter: Meter, prepare: Callable[[], Awaitable[list[BaseMessage] | None]]
) -> tuple[str, bool]:
    """What the model writes, and whether its maximum cut it: two attempts, each with the messages
    that `prepare` gives with the rights of that moment. None: nothing to write from, no call."""
    failure: Exception = WritingFailed()
    for first in (True, False):
        try:
            if isinstance(failure, CallFailed):
                await meter.pause(failure, "write")
            messages = await prepare()
            if messages is None:
                return NOT_FOUND, False
            answer = await meter.call(model, messages, stage="write")
        except LimitReached:
            if first:
                raise
            break
        except CallFailed as failed:
            if failed.fatal:
                raise
            failure = failed
            continue
        text, truncated = str(answer.text), output_problem(answer) == "cut"
        if truncated:  # up to its last whole line
            text = text.rpartition("\n")[0]
        if text.strip():
            return text, truncated
        failure = WritingFailed()
    raise failure


async def verify(access: DocumentAccess, draft: Draft) -> Result:
    """What may be shown of `draft`, with the rights of the moment."""
    documents = await _still_readable(access, draft.documents) if draft.documents else []
    noted = [passage for document in draft.documents for passage in document.passages]
    citable = {passage.chunk_id for document in documents for passage in document.passages}
    return Result(verify_citations(draft.text, noted, citable), documents, draft.truncated)


async def _still_readable(
    access: DocumentAccess, documents: Sequence[DocumentNotes]
) -> list[DocumentNotes]:
    """`documents`, those whose rights were lost being « unread », without their notes. At least
    one of them was read."""
    chunk_ids = [chunk_id for document in documents for chunk_id in document.to_check]
    citable = await access.still_citable(chunk_ids) if chunk_ids else set()
    kept = [
        document
        if citable.issuperset(document.to_check)
        else DocumentNotes(document.document_id, limits=document.limits)
        for document in documents
    ]
    if all(document.reading == "unread" for document in kept):
        listing = await access.list_documents([document.document_id for document in documents])
        raise NothingRead if listing.documents else AccessLost
    return kept


def _fitted(
    messages: Callable[[Sequence[tuple[str, Sequence[str]]]], list[BaseMessage]],
    documents: Sequence[DocumentNotes],
) -> list[DocumentNotes]:
    """`documents`, their notes cut to equal shares, on whole lines, if they do not fit in one
    call beside the request and the names, all escaped."""
    names = [(document.name, ()) for document in documents if document.lines]
    around = input_bytes(messages(names))
    room = min(NOTES_BYTES, MAX_INPUT_BYTES - around)
    if sum(note_size(line) for document in documents for line in document.lines) <= room:
        return list(documents)
    share = room // len(names)
    return [_cut(document, share) for document in documents]


def _cut(document: DocumentNotes, share: int) -> DocumentNotes:
    """`document` with its first notes only, `share` bytes at most: it is then read in part."""
    used = 0
    for n, line in enumerate(document.lines):
        used += note_size(line)
        if used > share:
            return replace(document, reading="partial", lines=document.lines[:n])
    return document


def _shared(documents: Sequence[DocumentNotes], room: int) -> list[DocumentNotes]:
    """`documents` with the passages that fit in `room` bytes, whole: the first one of each, then
    the second ones, and so on. A document stops at the first one that does not fit."""
    kept: list[list[Passage]] = [[] for _ in documents]
    full = [False] * len(documents)
    for rank in zip_longest(*(document.passages for document in documents)):
        for place, passage in enumerate(rank):
            if passage is None or full[place]:
                continue
            size = len(passage_element(passage).encode("utf-8", "surrogatepass")) + 1
            full[place] = size > room
            if not full[place]:
                kept[place].append(passage)
                room -= size
    return [
        replace(
            document,
            reading="partial" if full[place] else document.reading,
            passages=tuple(kept[place]),
        )
        if kept[place]
        else DocumentNotes(document.document_id, limits=document.limits)
        for place, document in enumerate(documents)
    ]


def _first_lines(text: str, room: int) -> str:
    """`text`, or its first whole lines that take `room` bytes at most once escaped; the start of
    its first line when that one alone does not fit."""
    lines = text.split("\n")
    for n, line in enumerate(lines):
        room -= note_size(line)
        if room < 0:
            return "\n".join(lines[:n]) if n else line[: (room + note_size(line)) // 6]
    return text
