"""A result as a file: Word, PowerPoint (spec 036, plan P1, P6, P8 and P10; FR-1 to FR-3, FR-10 to
FR-16).

Made again at each request, with the rights of the moment, and kept nowhere. No model is called. The
result of the Analyst or of a Mission is read again from the database, as when its conversation is
opened; that of a workflow, which is not kept, comes back from the browser with its seal, and its
rights are those of a sending to Google (`result_exports.py`), but for a confidential base: it can
be downloaded, and the file says so (FR-14).

The titles of the sources always come from the database. The file is opened again before it is given
(`result_files/check.py`): one that does not say all that the result says is not given.

The audit entry `result.file_made` (`success`, `denied`, `error`) has closed details only: neither
the title, the name of the file nor a text is ever stored, logged or put in an error.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal, NoReturn
from uuid import UUID

from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.authz import OrgContext
from app.core.errors import ApiError
from app.db.context import RequestDb, organization_transaction
from app.result_files import check, layout, slides, word
from app.result_files.content import Block, Content, Heading, Source, TableBlock, plain, read, seen
from app.result_files.names import file_name
from app.schemas.answer_blocks import AnswerBlock
from app.schemas.audit import AuditDetailValue, AuditOutcome, AuditTargetType
from app.schemas.conversations import ShownPastAnswer
from app.schemas.result_exports import MAX_TITLE_LENGTH
from app.schemas.result_files import (
    ResultFileCheck,
    ResultFileErrorCode,
    ResultFileFormat,
    ResultFileRequest,
    RunFileRequest,
)
from app.services import audit, conversation_reading, result_exports
from app.services.conversation_reading import PastResult
from app.services.documents import attachment_disposition
from app.services.drive_access import FileAccess
from app.services.export_content import without_sources

logger = logging.getLogger("forge.result_files")

FileKind = Literal["word", "slides", "excel"]
_PERSONAL: Final = {"mail": "Un courriel", "calendar": "Un événement de l'agenda"}
MAX_TEXT_LENGTH: Final = 200_000
_TYPES: Final[dict[ResultFileFormat, tuple[str, str]]] = {
    "word": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "slides": ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}
_REFUSALS: Final[dict[ResultFileErrorCode, tuple[int, str]]] = {
    "result_files_disabled": (403, "Files made from a result are turned off here."),
    "conversation_not_found": (404, "Conversation not found."),
    "workflow_run_not_found": (404, "This result is no longer available."),
    "result_not_recognized": (422, "This result was not recognized."),
    "result_not_a_presentation": (409, "This result is not a presentation."),
    "result_access_lost": (
        409,
        "Some of the information of this result is no longer available to you.",
    ),
    "result_too_large": (422, "This result is too large for a file."),
    "presentation_too_long": (422, "This presentation would have too many slides."),
    "result_file_failed": (500, "The file could not be made."),
}


def refusal(code: ResultFileErrorCode, *, slides: int | None = None) -> ApiError:
    status, message = _REFUSALS[code]
    return ApiError(status, code, message, slides=slides)


@dataclass(frozen=True)
class Result:
    """What a file is made of. `sources`: the title of each number of the text."""

    text: str = field(repr=False)
    blocks: Sequence[AnswerBlock] = field(repr=False)
    sources: Mapping[int, str] = field(repr=False)
    incomplete: bool
    confidential: bool


@dataclass(frozen=True)
class Made:
    data: bytes = field(repr=False)
    counts: Mapping[str, int]


class _Refused(Exception):
    def __init__(self, code: ResultFileErrorCode, *, slides: int | None = None) -> None:
        super().__init__(code)
        self.code: ResultFileErrorCode = code
        self.slides = slides


@dataclass(frozen=True)
class Journal:
    """The entry of one file, in a short transaction of its own: the request's is over by then."""

    engine: AsyncEngine
    ctx: OrgContext
    kind: FileKind
    target: AuditTargetType
    target_id: str
    now: datetime
    with_sources: bool = True

    async def write(
        self,
        outcome: AuditOutcome,
        reason: str | None = None,
        counts: Mapping[str, int] | None = None,
    ) -> None:
        details: dict[str, AuditDetailValue] = {
            "kind": self.kind,
            "with_sources": self.with_sources,
            **(counts or {}),
        }
        if reason is not None:
            details["reason"] = reason
        ctx = self.ctx
        async with organization_transaction(self.engine, ctx.principal, ctx.organization_id) as db:
            await audit.record(
                db,
                action="result.file_made",
                outcome=outcome,
                now=self.now,
                target_type=self.target,
                target_id=self.target_id,
                details=details,
            )

    async def deny(self, code: ResultFileErrorCode, *, slides: int | None = None) -> NoReturn:
        await self.write("error" if code == "result_file_failed" else "denied", code)
        raise refusal(code, slides=slides)


# --- the file itself: no database, no network ---


def make(result: Result, format: ResultFileFormat, title: str, *, with_sources: bool) -> Made:
    """Written, opened again and compared. `_Refused` instead of a file that is not whole."""
    if len(result.text) > MAX_TEXT_LENGTH:
        raise _Refused("result_too_large")
    shown = with_sources or format == "slides"
    text = result.text if shown else without_sources(result.text, result.sources.keys())
    title = seen(title).strip() or "Résultat"
    blocks = read(text, result.sources.keys())
    counts = {
        "sections": sum(isinstance(block, Heading) for block in blocks),
        "tables": sum(isinstance(block, TableBlock) for block in blocks),
    }
    if format == "word" and blocks and _repeats(blocks[0], title):
        blocks = blocks[1:]
    content = Content(
        title=title,
        blocks=blocks,
        sources=tuple(Source(n, seen(name)) for n, name in sorted(result.sources.items()))
        if shown
        else (),
        incomplete=result.incomplete,
        confidential=result.confidential,
    )
    try:
        if format == "word":
            data = word.write(content, result.blocks)
            check.check_word(
                data,
                word.texts(content, result.blocks),
                confidential=word.CONFIDENTIAL if content.confidential else None,
            )
            return Made(data, counts)
        laid = layout.slides_of(content, result.blocks)
        if not layout.is_whole(content, laid):
            raise check.FileRefused("layout")
        data = slides.write(content, laid)
        check.check_slides(data, slides.texts(content, laid))
    except layout.TooManySlides as error:
        raise _Refused("presentation_too_long", slides=error.count) from None
    except Exception as error:  # a defect, a content nobody foresaw: the text stays on the screen
        # The class alone: a message could hold a part of the text.
        logger.error("result_file_failed kind=%s exception=%s", format, type(error).__name__)
        raise _Refused("result_file_failed") from None
    return Made(data, {**counts, "slides": len(laid)})


def _repeats(block: Block, title: str) -> bool:
    """The first heading is the title proposed: written once, unless it carries a source."""
    return (
        isinstance(block, Heading)
        and all(run.source is None for run in block.runs)
        and " ".join(plain(block.runs).split()) == title
    )


def proposed_title(result: Result, now: datetime) -> str:
    """The first heading of the result, else the date: never what was asked (plan P8)."""
    for block in read(result.text, result.sources.keys()):
        if isinstance(block, Heading):
            title = " ".join(plain(block.runs, sources=False).split())
            if title:
                return title[:MAX_TITLE_LENGTH].strip()
    return f"Résultat du {now:%d/%m/%Y}"


async def _answer(
    journal: Journal, result: Result, format: ResultFileFormat, title: str
) -> Response:
    try:
        made = await asyncio.to_thread(
            make, result, format, title, with_sources=journal.with_sources
        )
    except _Refused as refused:
        await journal.deny(refused.code, slides=refused.slides)
    await journal.write("success", counts=made.counts)
    extension, media_type = _TYPES[format]
    return Response(
        made.data,
        media_type=media_type,
        headers={
            "Content-Disposition": attachment_disposition(file_name(title, extension)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# --- a result of the Analyst or of a Mission ---


def titles_of(answer: ShownPastAnswer) -> dict[int, str]:
    """Of each source of the text. Of an email or of an event, what it is and nothing more: Forge
    does not keep its subject (spec 044, FR-14)."""
    titles = {one.n: one.document_name for one in answer.citations}
    titles |= {one.n: f"Calcul : {one.title}" for one in answer.calculations}
    if answer.web is not None:
        titles |= {
            one.n: f"Web : {one.title}, {one.address}, page lue le {one.read_at:%d/%m/%Y}"
            for one in answer.web.sources
        }
    if answer.outside is not None:
        titles |= {one.n: _PERSONAL[one.source] for one in answer.outside.items} | {
            one.n: f"Outil externe : {one.server}, {one.tool}, "
            f"appelé le {one.called_at:%d/%m/%Y à %H:%M} UTC"
            for one in answer.outside.tools
        }
    return titles


def _of_answer(past: PastResult, confidential: bool) -> Result | None:
    answer = past.answer
    if answer is None:
        return None
    return Result(
        text=answer.text,
        blocks=[block for block in answer.blocks if isinstance(block, AnswerBlock)],
        sources=titles_of(answer),
        incomplete=past.incomplete,
        confidential=confidential,
    )


async def _any_confidential(engine: AsyncEngine, ctx: OrgContext, past: PastResult) -> bool:
    """`past.confidential`: a Mission may owe it to the mail, the calendar or a server."""
    if past.confidential:
        return True
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as db:
        return await result_exports.any_confidential(db, past.knowledge_base_ids)


async def check_answer(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    now: datetime,
    access: FileAccess,
) -> ResultFileCheck:
    if not ctx.result_files_enabled:
        raise refusal("result_files_disabled")
    retention = access.settings.conversation_retention_days
    past = await conversation_reading.read_result(
        db, ctx, conversation_id, message_id, now, retention, access
    )
    confidential = await _any_confidential(access.engine, ctx, past)
    result = _of_answer(past, confidential)
    if result is None:
        raise refusal("result_access_lost")
    return ResultFileCheck(confidential=confidential, title=proposed_title(result, now))


async def answer_file(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    body: ResultFileRequest,
    now: datetime,
    access: FileAccess,
) -> Response:
    retention = access.settings.conversation_retention_days
    past = await conversation_reading.read_result(
        db, ctx, conversation_id, message_id, now, retention, access
    )
    with_sources = body.with_sources or body.format == "slides"
    journal = Journal(
        access.engine, ctx, body.format, "agent", past.agent_name, now, with_sources=with_sources
    )
    if not ctx.result_files_enabled:
        await journal.deny("result_files_disabled")
    if body.format == "slides" and not past.slides:
        await journal.deny("result_not_a_presentation")
    result = _of_answer(past, await _any_confidential(access.engine, ctx, past))
    if result is None:
        await journal.deny("result_access_lost")
    return await _answer(journal, result, body.format, body.title)


# --- the result of a workflow ---


async def check_run(db: RequestDb, ctx: OrgContext, run_id: UUID) -> ResultFileCheck:
    """The browser has the result, not Forge: no title is taken from it."""
    run = await result_exports.finished_run(db, run_id)
    if not ctx.result_files_enabled:
        raise refusal("result_files_disabled")
    return ResultFileCheck(
        confidential=await result_exports.any_confidential(db, run.knowledge_base_ids),
        title=None,
    )


async def run_file(
    db: RequestDb,
    ctx: OrgContext,
    run_id: UUID,
    body: RunFileRequest,
    services: result_exports.Services,
) -> Response:
    now, final = services.clock.now(), body.result
    run = await result_exports.finished_run(db, run_id)
    journal = Journal(
        services.engine,
        ctx,
        "word",
        "workflow",
        str(run.workflow_id),
        now,
        with_sources=body.with_sources,
    )
    if not result_exports.is_sealed(final, services.settings, ctx, run):
        code: ResultFileErrorCode | None = "result_not_recognized"
    elif not ctx.result_files_enabled:
        code = "result_files_disabled"
    elif not await result_exports.still_readable(db, ctx, run):
        code = "result_access_lost"
    else:
        code = None
    confidential = await result_exports.any_confidential(db, run.knowledge_base_ids)
    await db.release()
    if code is not None:
        await journal.deny(code)
    titles = await result_exports.source_titles(ctx, run, final, services)
    if titles is None:
        await journal.deny("result_access_lost")
    result = Result(final.text, final.blocks, titles, final.incomplete, confidential)
    return await _answer(journal, result, "word", body.title)
