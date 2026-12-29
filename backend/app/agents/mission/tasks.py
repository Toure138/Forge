"""The work of each capability inside a Mission (spec 033, plan P4; FR-15, FR-18 to FR-21, FR-24):
what the function of the registry (`Declaration.run`) is given, and what it hands on.

A task receives the request, its own instructions, and the results of the tasks it waits for,
nothing else. A text already written may owe something to any document given to its writing: before
it serves again, all of them must still be readable, or it is left out whole.
"""

import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Final
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agents.blocks.limits import LimitReached
from app.agents.blocks.read import DocumentNotes, read_document
from app.agents.blocks.search import Found, FoundDocument, passages_of, ranking_vector
from app.agents.blocks.write import (
    PASSAGES_BYTES,
    AccessLost,
    Draft,
    Material,
    NothingRead,
    WrittenText,
    first_lines,
    read_again,
    to_keep,
    verify,
)
from app.agents.capabilities.labels import Label, label_of, strictest
from app.agents.capabilities.registry import READ, SEARCH, WRITE
from app.agents.mission.context import DocumentRead, Executing, Handed
from app.agents.mission.prompts import TaskRequest, read_messages, write_messages
from app.agents.rag.citations import NOT_FOUND, VerifiedAnswer
from app.schemas.analyses import AnalysisLimit
from app.schemas.missions import MissionTask
from app.schemas.workflows import MAX_SEARCH_TEXT_LENGTH
from app.services.document_access import DocumentAccess, PlannedReading
from app.services.search import Passage

# Of the texts that a reading receives, all together: the rest of the call is for the document.
RESULTS_BYTES: Final = 8_000
_MARKER: Final = re.compile(r"\s*\[[0-9a-f]{8}\]")
_SHAPE: Final = re.compile(r"[#*|_\s]+")


@dataclass(frozen=True)
class Work:
    """One task at work. `given`: the results it receives, each with the name of its task;
    `missing`: the names of those that gave nothing. `documents_left`: how many the Mission may
    still take. `on_limits` and `on_read` are told at once."""

    model: BaseChatModel
    context: Executing
    task: MissionTask
    given: Sequence[tuple[str, Handed]]
    missing: Sequence[str]
    documents_left: int
    on_limits: Callable[[Sequence[AnalysisLimit]], None]
    on_read: Callable[[int, int], None]

    @property
    def request(self) -> TaskRequest:
        return TaskRequest(self.context.request, self.task)

    @property
    def texts(self) -> list[tuple[str, WrittenText]]:
        return [(name, handed.text) for name, handed in self.given if handed.text is not None]

    @property
    def found(self) -> Found:
        """The documents received, each one once."""
        documents: dict[UUID, FoundDocument] = {}
        for _, handed in self.given:
            for document in handed.found.documents if handed.found is not None else ():
                documents.setdefault(document.document_id, document)
        return Found(tuple(documents.values()))


@dataclass(frozen=True)
class Outcome:
    """`handed`: for the next tasks. `readings`: how documents were read. `answer`: the verified
    text of a writing, to show if it is the last one."""

    handed: Handed
    readings: tuple[DocumentRead, ...] = ()
    answer: VerifiedAnswer | None = None
    truncated: bool = False
    left_out: bool = False  # a text received could not serve


Runner = Callable[[Work], Awaitable[Outcome]]


async def _twice[Given](
    context: Executing,
    bases: Sequence[UUID] | None,
    attempt: Callable[[DocumentAccess], Awaitable[Given]],
) -> Given:
    """What the search service gives, for free: a second attempt has an access of its own. The
    limits, and the end of the run, are no failure of the service."""
    try:
        return await attempt(context.open_access(bases))
    except (LimitReached, AccessLost):
        raise
    except Exception:
        await context.meter.check()
        return await attempt(context.open_access(bases))


async def search(work: Work) -> Outcome:
    """« Chercher », in the bases of the task. After a text, for what it says as well."""
    context, task = work.context, work.task
    words = " ".join(task.instructions.split())
    for _, text in await _readable_texts(work):
        plain = _SHAPE.sub(" ", _MARKER.sub("", text or "")).strip()
        words = f"{words} {plain[:MAX_SEARCH_TEXT_LENGTH]}".strip()
    found = await _twice(
        context,
        task.knowledge_base_ids,
        lambda access: SEARCH.run(
            access,
            context.meter,
            text=words,
            recent_days=task.recent_days,
            max_documents=task.max_documents or work.documents_left,
            now=context.now,
        ),
    )
    if len(found.documents) > work.documents_left:
        found = Found(found.documents[: work.documents_left], limited=True)
    if found.limited:
        work.on_limits(["documents"])
    return Outcome(Handed(await _label(context, found.documents), found=found))


async def read(work: Work) -> Outcome:
    """« Lire », every document received, up to the first limit. `NothingRead`: not one of them."""
    context, meter, asked = work.context, work.context.meter, work.request
    documents = work.found.documents
    if not documents:
        return Outcome(Handed("public"))
    access = context.open_access(None)

    async def read_one(
        document: PlannedReading, /, *, near: Sequence[float] | None, notes_bytes: int
    ) -> DocumentNotes:
        results = await _readable_texts(work)  # with the rights of the moment, for each document
        shown = _within(results, RESULTS_BYTES)

        def messages(
            _: str, name: str, passages: Sequence[Passage], /, *, characters: int
        ) -> list[BaseMessage]:
            return read_messages(asked, shown, name, passages, characters=characters)

        return await read_document(
            work.model,
            access,
            meter,
            document,
            understanding=work.task.instructions,
            near=near,
            notes_bytes=notes_bytes,
            messages_of=messages,
        )

    async def near() -> Sequence[float] | None:
        try:
            return await _twice(
                context, None, lambda again: ranking_vector(again, meter, work.task.instructions)
            )
        except LimitReached:  # the beginning of each document, then
            return None

    notes = await READ.run(
        meter,
        documents,
        read_one=read_one,
        near=near,
        on_limits=work.on_limits,
        on_read=lambda done: work.on_read(sum(d.reading != "unread" for d in done), len(documents)),
    )
    if all(document.reading == "unread" for document in notes):
        ids = [document.document_id for document in documents]
        listing = await context.open_access(None).list_documents(ids)
        raise NothingRead if listing.documents else AccessLost
    return Outcome(
        Handed(await _label(context, documents), notes=tuple(notes)),
        readings=_readings(documents, notes),
    )


async def write(work: Work) -> Outcome:
    """« Rédiger », from everything received; without anything, « not found » and no call."""
    context, asked = work.context, work.request
    access = context.open_access(None)
    noted = [document for _, handed in work.given for document in handed.notes]
    known = {document.document_id for document in noted}
    found = [d for d in work.found.documents if d.document_id not in known]
    passages = await passages_of(access, Found(tuple(found)), max_characters=PASSAGES_BYTES)
    texts = work.texts
    names = [*(name for name, _ in texts), *work.missing]

    def messages(material: Material) -> list[BaseMessage]:
        left = tuple(None for _ in work.missing)
        return write_messages(asked, names, replace(material, texts=(*material.texts, *left)))

    if noted or passages or texts:
        draft = await WRITE.run(
            work.model,
            access,
            context.meter,
            documents=[*noted, *passages],
            texts=[text for _, text in texts],
            messages_of=messages,
        )
    else:
        draft = Draft(NOT_FOUND, [])
    result = await verify(access, draft)
    return Outcome(
        Handed(await _label(context, found), text=to_keep(draft, result)),
        readings=_readings(found, result.documents),
        answer=result.answer,
        truncated=result.truncated,
        left_out=draft.left_out,
    )


RUNNERS: Final[Mapping[str, Runner]] = MappingProxyType(
    {"search": search, "read": read, "write": write}
)


def _readings(
    given: Sequence[FoundDocument], read: Iterable[DocumentNotes]
) -> tuple[DocumentRead, ...]:
    """How each document of `given` was read."""
    bases = {document.document_id: document.knowledge_base_id for document in given}
    return tuple(
        DocumentRead(d.document_id, bases[d.document_id], d.reading)
        for d in read
        if d.document_id in bases
    )


async def _readable_texts(work: Work) -> list[tuple[str, str | None]]:
    """The texts received that may still serve now, each with the name of its task; None for one
    that owes something to a document out of reach."""
    if not work.texts:
        return []
    access = work.context.open_access(None)
    shown: list[tuple[str, str | None]] = []
    for name, text in work.texts:
        try:
            await read_again(access, text)
            shown.append((name, text.text))
        except AccessLost:
            shown.append((name, None))
    return shown


def _within(texts: Sequence[tuple[str, str | None]], room: int) -> list[tuple[str, str | None]]:
    share = room // max(1, len(texts))
    return [(name, None if text is None else first_lines(text, share)) for name, text in texts]


async def _label(context: Executing, documents: Sequence[FoundDocument]) -> Label:
    """The label of what comes from `documents`: the strictest level of their bases now."""
    if not documents:
        return "public"
    levels = await context.levels()
    return strictest(label_of(levels.get(d.knowledge_base_id)) for d in documents)
