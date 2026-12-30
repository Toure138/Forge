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

A task of a Mission (spec 033, plan P4) writes from all of these together (`write_from`): there, a
text with a source or a support out of reach is left out whole, and the rest still serves.
"""

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from itertools import zip_longest
from typing import Final, Protocol
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agents.blocks.access import SourceAccess
from app.agents.blocks.limits import MAX_INPUT_BYTES, CallFailed, LimitReached, Meter
from app.agents.blocks.prompts import passage_element, write_messages
from app.agents.blocks.read import NOTES_BYTES, DocumentNotes, note_size, shares
from app.agents.blocks.useful import useful_lines
from app.agents.rag.citations import NOT_FOUND, VerifiedAnswer, short_id, verify_citations
from app.agents.rag.zones import read_zones
from app.core.llm import input_bytes, output_problem
from app.services.search import Passage

# Of one writing, measured as they are sent: escaped.
PASSAGES_BYTES: Final = 40_000
PREVIOUS_TEXT_BYTES: Final = 50_000
# The share of each sort of material in a call, whatever the others take (`write_from`, `shares`).
TEXTS_SHARE: Final = MAX_INPUT_BYTES * 30 // 100
NOTES_SHARE: Final = MAX_INPUT_BYTES * 40 // 100
PASSAGES_SHARE: Final = MAX_INPUT_BYTES * 30 // 100
WRITING_ATTEMPTS: Final = 2  # of each writing, both paid in advance (`_attempts`)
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
class Material:
    """What `write_from` gives to the model, cut to fit: documents with notes (`lines`) or, without
    any, with passages; and the texts, in the order they were given: None once left out."""

    documents: tuple[DocumentNotes, ...]
    texts: tuple[str | None, ...]


MaterialMessages = Callable[[Material], list[BaseMessage]]


@dataclass(frozen=True)
class Draft:
    """What the model wrote, not verified; `documents` as they were just before. `supports`: those
    of the text it takes up, if any. `left_out`: a text it was to take up was not (`write_from`)."""

    text: str
    documents: list[DocumentNotes]
    truncated: bool = False
    supports: tuple[UUID, ...] = ()
    left_out: bool = False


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
    access: SourceAccess,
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
    access: SourceAccess,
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
    access: SourceAccess,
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
    given = first_lines(previous.text, room)
    sources: list[Passage] = []

    async def prepare() -> list[BaseMessage]:
        nonlocal sources
        sources = await read_again(access, previous)
        return messages_of(given)

    text, truncated = await _attempts(model, meter, prepare)
    cut = truncated or given != previous.text
    return Draft(text, _by_document(sources), cut, previous.supports)


def _by_document(sources: Sequence[Passage]) -> list[DocumentNotes]:
    """The documents of the sources of a text: this says nothing of how they were read."""
    by_document: dict[UUID, list[Passage]] = {}
    for passage in sources:
        by_document.setdefault(passage.document_id, []).append(passage)
    return [
        DocumentNotes(document_id, "partial", passages[0].document_name, passages=tuple(passages))
        for document_id, passages in by_document.items()
    ]


@dataclass(frozen=True)
class Gathered:
    """What a call may be made from now. `material`: None when nothing of it can be given.
    `documents`: all of them, those out of reach « unread »; `sources`: the passages of the texts
    `used`, those that can still serve."""

    documents: list[DocumentNotes]
    sources: list[Passage]
    used: list[WrittenText]
    material: Material | None


async def gathered(
    access: SourceAccess,
    documents: Sequence[DocumentNotes],
    texts: Sequence[WrittenText],
    messages_of: MaterialMessages,
    wanted: frozenset[str],
    *,
    fixed: bool = False,
    most: int = MAX_INPUT_BYTES,
) -> Gathered:
    """The documents and the texts with the rights of the moment, cut to fit in a call of `most`
    bytes. `AccessLost` or `NothingRead`: nothing of them can be used any more."""
    readable = await _readable_now(access, documents)
    shown: list[WrittenText | None] = []
    sources: list[Passage] = []
    for text in texts:
        try:
            sources += await read_again(access, text)
            shown.append(text)
        except AccessLost:
            shown.append(None)
    used = [text for text in shown if text is not None and text.sources]
    material = None
    if not used and all(document.reading == "unread" for document in readable):
        if readable:
            raise await _why_nothing(access, readable)
        if None in shown or not shown:
            raise AccessLost
    if used or any(d.lines or d.passages for d in readable):
        material = _material(messages_of, readable, shown, wanted, fixed=fixed, most=most)
    return Gathered(readable, sources, used, material)


async def write_from(
    model: BaseChatModel,
    access: SourceAccess,
    meter: Meter,
    *,
    documents: Sequence[DocumentNotes],
    texts: Sequence[WrittenText],
    messages_of: MaterialMessages,
    wanted: frozenset[str] = frozenset(),
    fixed_shares: bool = False,
) -> Draft:
    """The draft of a text from notes, passages and texts already written, with the rights of the
    moment, read again before each attempt. `AccessLost` or `NothingRead` when nothing of them can
    be used any more; « not found », without a call, when they hold nothing. The `documents` of the
    draft are those given, then those of the texts taken up. `wanted`: the words by which to choose
    what to give of what is too long (`useful`); none: its beginning. `fixed_shares`: each sort of
    material has its own share, even when the others leave room (spec 038, FR-11)."""
    now = Gathered(list(documents), [], [], None)

    async def prepare() -> list[BaseMessage] | None:
        nonlocal now
        now = await gathered(access, now.documents, texts, messages_of, wanted, fixed=fixed_shares)
        return None if now.material is None else messages_of(now.material)

    text, truncated = await _attempts(model, meter, prepare)
    material = now.material or Material((), ())
    given = [document for document in material.documents if document.passages]
    supports = [d.passages[0].chunk_id for d in given]
    supports += [chunk_id for taken in now.used for chunk_id in taken.supports]
    cut = any(
        shown is not None and shown != whole.text
        for shown, whole in zip(material.texts, texts, strict=False)
    )
    return Draft(
        text,
        [*(material.documents or now.documents), *_by_document(now.sources)],
        truncated or cut,
        tuple(dict.fromkeys(supports)),
        left_out=None in material.texts,
    )


async def read_again(access: SourceAccess, text: WrittenText) -> list[Passage]:
    """The sources of `text`, in their order, to write it again or to show it
    (`verify_citations`), with the rights of the moment. `AccessLost` if a single one of them, or
    of its supports, is missing, for whatever reason."""
    wanted = list(dict.fromkeys([*text.sources, *text.supports]))
    found = {passage.chunk_id: passage for passage in await access.passages(wanted)}
    if len(found) != len(wanted):
        raise AccessLost
    return [found[chunk_id] for chunk_id in text.sources]


async def show_again(access: SourceAccess, text: WrittenText) -> VerifiedAnswer:
    """A finished text, to show it with the rights of the moment. `AccessLost`: a single document
    that it relies on is out of reach, or in doubt, and nothing of it is shown (spec 018, FR-28)."""
    sources = await read_again(access, text)
    return verify_citations(text.text, sources, {passage.chunk_id for passage in sources})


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


async def verify(access: SourceAccess, draft: Draft) -> Result:
    """What may be shown of `draft`, with the rights of the moment."""
    documents = await _still_readable(access, draft.documents) if draft.documents else []
    noted = [passage for document in draft.documents for passage in document.passages]
    citable = {passage.chunk_id for document in documents for passage in document.passages}
    return Result(verify_citations(draft.text, noted, citable), documents, draft.truncated)


async def _still_readable(
    access: SourceAccess, documents: Sequence[DocumentNotes]
) -> list[DocumentNotes]:
    """`documents`, those whose rights were lost being « unread », without their notes. At least
    one of them was read."""
    kept = await _readable_now(access, documents)
    if all(document.reading == "unread" for document in kept):
        raise await _why_nothing(access, documents)
    return kept


async def _readable_now(
    access: SourceAccess, documents: Sequence[DocumentNotes]
) -> list[DocumentNotes]:
    """`documents`, those whose rights were lost being « unread », without their notes."""
    chunk_ids = [chunk_id for document in documents for chunk_id in document.to_check]
    citable = await access.still_citable(chunk_ids) if chunk_ids else set()
    return [
        document
        if citable.issuperset(document.to_check)
        else DocumentNotes(document.document_id, limits=document.limits)
        for document in documents
    ]


async def _why_nothing(
    access: SourceAccess, documents: Sequence[DocumentNotes]
) -> AccessLost | NothingRead:
    """Why not one of `documents` can be used: out of reach, or not read."""
    listing = await access.list_documents([document.document_id for document in documents])
    return NothingRead() if listing.documents else AccessLost()


def _fitted(
    messages: Callable[[Sequence[tuple[str, Sequence[str]]]], list[BaseMessage]],
    documents: Sequence[DocumentNotes],
) -> list[DocumentNotes]:
    """`documents`, their notes cut to equal shares, on whole lines, if they do not fit in one
    call beside the request and the names, all escaped."""
    names = [(document.name, ()) for document in documents if document.lines]
    around = input_bytes(messages(names))
    return _notes_within(documents, min(NOTES_BYTES, MAX_INPUT_BYTES - around))


def _notes_within(
    documents: Sequence[DocumentNotes], room: int, wanted: frozenset[str] = frozenset()
) -> list[DocumentNotes]:
    if sum(note_size(line) for document in documents for line in document.lines) <= room:
        return list(documents)
    if wanted:
        sizes = [sum(map(note_size, document.lines)) for document in documents]
        return [
            _useful(document, share, wanted)
            for document, share in zip(documents, shares(sizes, room), strict=True)
        ]
    share = room // sum(bool(document.lines) for document in documents)
    return [_cut(document, share) for document in documents]


def _material(
    messages_of: MaterialMessages,
    documents: Sequence[DocumentNotes],
    texts: Sequence[WrittenText | None],
    wanted: frozenset[str],
    *,
    fixed: bool,
    most: int,
) -> Material:
    """What fits in one call: the texts first, half of the room at most when there are documents,
    then the notes and the passages, half of the rest each when there are both. `fixed`: no sort
    takes more than its share."""
    most_texts, most_notes, most_passages = PREVIOUS_TEXT_BYTES, NOTES_BYTES, PASSAGES_BYTES
    if fixed:
        most_texts, most_notes, most_passages = TEXTS_SHARE, NOTES_SHARE, PASSAGES_SHARE
    noted = [document for document in documents if document.lines]
    found = [document for document in documents if document.passages and not document.lines]
    bare = [replace(document, lines=(), passages=()) for document in [*noted, *found]]
    written = [text for text in texts if text is not None]
    around = messages_of(Material(tuple(bare), tuple(None if t is None else "" for t in texts)))
    room = most - input_bytes(around)

    for_texts = min(most_texts, room // 2 if bare else room)
    shown = [
        None if text is None else shortened(text.text, for_texts // len(written), wanted)
        for text in texts
    ]
    room -= sum(note_size(line) for text in shown if text for line in text.split("\n"))
    if noted:
        for_notes = min(most_notes, room // 2 if found else room)
        noted = _notes_within(noted, for_notes, wanted)
    if found:
        found = _shared(found, min(most_passages, room // 2 if noted else room))
    return Material((*noted, *found), tuple(shown))


def _cut(document: DocumentNotes, share: int) -> DocumentNotes:
    """`document` with its first notes only, `share` bytes at most: it is then read in part."""
    used = 0
    for n, line in enumerate(document.lines):
        used += note_size(line)
        if used > share:
            return replace(document, reading="partial", lines=document.lines[:n])
    return document


def _useful(document: DocumentNotes, share: int, wanted: frozenset[str]) -> DocumentNotes:
    """`document` with its useful notes only: it is then read in part."""
    lines = tuple(useful_lines(document.lines, share, wanted))
    if lines == document.lines:
        return document
    return replace(document, reading="partial", lines=lines)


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


def first_lines(text: str, room: int) -> str:
    """`text`, or its first whole lines that take `room` bytes at most once escaped; the start of
    its first line when that one alone does not fit."""
    lines = text.split("\n")
    for n, line in enumerate(lines):
        room -= note_size(line)
        if room < 0:
            return "\n".join(lines[:n]) if n else line[: (room + note_size(line)) // 6]
    return text


def shortened(text: str, room: int, wanted: frozenset[str]) -> str:
    """`text`, or what to give of it in `room` bytes: its useful lines, else its first ones."""
    kept = "\n".join(useful_lines(text.split("\n"), room, wanted)) if wanted else ""
    return kept or first_lines(text, room)
