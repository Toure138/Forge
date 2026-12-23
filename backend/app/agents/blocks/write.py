"""« Rédiger »: the result, from the notes, then its citations (spec 012; plan « Lecture et
rédaction », « Limites »; FR-8, FR-10, FR-12, FR-16, FR-20, FR-25).

`write` asks again for the rights on every document that was read, drops what was noted of those
lost, then makes the call: the notes are its only source. `verify` asks once more, and keeps only
the citations of passages noted during this analysis and still readable (`rag.citations`). A draft
is never shown before `verify`.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agents.blocks.limits import MAX_INPUT_BYTES, CallFailed, LimitReached, Meter
from app.agents.blocks.prompts import write_messages
from app.agents.blocks.read import NOTES_BYTES, DocumentNotes, note_size
from app.agents.rag.citations import NOT_FOUND, VerifiedAnswer, verify_citations
from app.core.llm import input_bytes, output_problem
from app.services.document_access import DocumentAccess


class AccessLost(Exception):
    """FR-16: this person can read none of the documents any more. No result."""


class NothingRead(Exception):
    """Not one document of the plan was read, whatever the reason: no result, not even « not
    found », which would say that something was looked at."""

    def __init__(self) -> None:
        super().__init__("no document of the plan could be read")


class WritingFailed(Exception):
    """C2: the model wrote nothing, and may not try again."""

    def __init__(self) -> None:
        super().__init__("the writing of the analysis is empty")


@dataclass(frozen=True)
class Draft:
    """What the model wrote, not verified; `documents` as they were just before."""

    text: str
    documents: list[DocumentNotes]
    truncated: bool = False


@dataclass(frozen=True)
class Result:
    answer: VerifiedAnswer
    documents: list[DocumentNotes]
    truncated: bool


async def write(
    model: BaseChatModel,
    access: DocumentAccess,
    meter: Meter,
    *,
    request: str,
    understanding: str,
    documents: Sequence[DocumentNotes],
) -> Draft:
    """The draft of the result from the notes of `documents`, those of the plan, read or not.
    Nothing noted: « not found », without a call. An empty text or an error is tried again once,
    if the limits allow it, with the rights of that moment."""
    failure: Exception = WritingFailed()
    for first in (True, False):
        try:
            if isinstance(failure, CallFailed):
                await meter.pause(failure, "write")
            documents = await _still_readable(access, documents)
            if not any(document.lines for document in documents):
                return Draft(NOT_FOUND, list(documents))
            fitted = _fitted(request, understanding, documents)
            messages = _messages(request, understanding, fitted)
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
            return Draft(text, fitted, truncated)
        failure = WritingFailed()
    raise failure


async def verify(access: DocumentAccess, draft: Draft) -> Result:
    """What may be shown of `draft`, with the rights of the moment."""
    documents = await _still_readable(access, draft.documents)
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


def _messages(
    request: str, understanding: str, documents: Sequence[DocumentNotes]
) -> list[BaseMessage]:
    notes = [(document.name, document.lines) for document in documents if document.lines]
    return write_messages(request, understanding, notes)


def _fitted(
    request: str, understanding: str, documents: Sequence[DocumentNotes]
) -> list[DocumentNotes]:
    """`documents`, their notes cut to equal shares, on whole lines, if they do not fit in one
    call beside the request and the names, all escaped."""
    names = [(document.name, ()) for document in documents if document.lines]
    around = input_bytes(write_messages(request, understanding, names))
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
