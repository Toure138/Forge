"""Send the result of a workflow run to Google Docs or Sheets (spec 022, plan P3, P5, P7,
ADR-0018; FR-5, FR-6, FR-9, FR-12 to FR-16, FR-23 to FR-26).

`send` checks, in this order, and EVERY refusal comes before any creation at Google:

1. the permission `results:export` (the route);
2. the run: the person's, in this organization, over with a result (`completed`, or `failed` with
   its last finished text); any other answers 404 `workflow_run_not_found`, like one that does not
   exist, administrators included (FR-16);
3. the seal: the result is the one Forge sent to this person for this run (H1);
4. the organization's setting (FR-14);
5. Sheets: the result has a table;
6. confidentiality: no base of the run is confidential NOW (FR-13);
7. rights: every base of the run is still readable (`kb:read`), and every document it cites still
   passes the checks of 018 and the live check of Drive (006): a refusal or a doubt refuses the
   whole sending with one general message, which names nothing (FR-12). The titles of the sources
   are read here, from the database, never taken from the browser (FR-9);
8. the person's authorization to send (`drive_export_connections`);
9. one sending at a time: a row of `result_exports` per confirmation (its id is unique: replayed,
   it creates nothing), and none while another one of the same run and person, unfinished, is less
   than two minutes old (FR-6).

The request's transaction is committed and released before the live checks of Drive (step 7), and
the row of step 9 is committed before the call to Google: no connection nor lock is held while
Google answers. The outcome is written afterwards, in a short transaction, with its audit entry,
whatever happens: an exception nobody foresaw during the call writes `uncertain` (the file may
exist) and answers `export_uncertain`, so that no row stays unfinished. Google is asked once, never
again (Q8).

The audit entry `workflow_run.result_exported` (`success`, `denied`, `error`) has closed details
only: `kind`, `reason` (a code), `sections`, `tables`, `sources`, `with_sources` (P7). Neither the
title, the content, the file's identifier or link, a document's name nor the seal is ever stored,
logged or put in an error (FR-26). The authorization to send itself never reaches this log (FR-25).
"""

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, NoReturn
from uuid import UUID, uuid4

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import State

from app.core.authz import OrgContext
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.seal import SealKey, check
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.drive.client import DriveError
from app.drive.export import Exported, ExportOutcome, GoogleExport
from app.drive.log import log_event
from app.drive.tokens import ConnectionGone, ReconnectRequired
from app.ingestion.embedder import Embedder
from app.schemas.audit import AuditDetailValue, AuditOutcome, AuditTargetType
from app.schemas.result_exports import (
    MissionExportRequest,
    ResultExportBlock,
    ResultExportCheck,
    ResultExportDone,
    ResultExportErrorCode,
    ResultExportKind,
    ResultExportRequest,
)
from app.schemas.workflows import WorkflowFinal
from app.services import (
    audit,
    calendar_connections,
    drive_export_connections,
    knowledge_bases,
    mail_connections,
    organizations,
    workflow_runs,
)
from app.services.calendar_connections import CalendarConnections
from app.services.document_access import DocumentAccess
from app.services.drive_connections import DriveConnections
from app.services.drive_export_connections import DriveExportConnections, ExportConnection
from app.services.export_content import (
    Counts,
    ResultTooLarge,
    Sent,
    Source,
    counts_of,
    document_of,
    spreadsheet_of,
)
from app.services.google_grants import GoogleGrants, status_of
from app.services.mail_connections import MailConnections
from app.services.spreadsheet_file import spreadsheet_file
from app.services.workflow_runs import Run

ACTION: Final = "workflow_run.result_exported"
# A sending that never wrote its outcome (the process stopped) stops blocking after this.
IN_PROGRESS_WINDOW: Final = timedelta(minutes=2)
# The statuses of a run that has a result to send.
_WITH_A_RESULT: Final = frozenset({"completed", "failed"})

_STATUS: Final[dict[ResultExportErrorCode, int]] = {
    "workflow_run_not_found": 404,
    "conversation_not_found": 404,
    "result_not_recognized": 422,
    "result_export_disabled": 403,
    "result_has_no_table": 422,
    "result_confidential": 409,
    "result_access_lost": 409,
    "export_not_authorized": 409,
    "export_reconnect_required": 409,
    "result_export_in_progress": 409,
    "result_too_large": 422,
    "export_refused": 503,
    "export_unreachable": 503,
    "export_uncertain": 503,
}
_MESSAGES: Final[dict[ResultExportErrorCode, str]] = {
    "workflow_run_not_found": "This result is no longer available.",
    "conversation_not_found": "Conversation not found.",
    "result_not_recognized": "This result was not recognized.",
    "result_export_disabled": "Sending to Google is turned off in this organization.",
    "result_has_no_table": "This result has no table to send to Google Sheets.",
    "result_confidential": (
        "This result comes from a confidential knowledge base: it cannot leave Forge."
    ),
    "result_access_lost": "Some of the information of this result is no longer available to you.",
    "export_not_authorized": "Sending to Google is not authorized yet.",
    "export_reconnect_required": "The authorization to send to Google must be given again.",
    "result_export_in_progress": "This result is already being sent.",
    "result_too_large": "This result is too large to be sent to Google.",
    "export_refused": "Google refused to create the file. You may try again.",
    "export_unreachable": "Google could not be reached: nothing was created. You may try again.",
    "export_uncertain": (
        "The file may have been created: check your Google Drive before trying again."
    ),
}
# What a failed call to Google answers.
_FAILURES: Final[dict[ExportOutcome, ResultExportErrorCode]] = {
    "refused": "export_refused",
    "unreachable": "export_unreachable",
    "uncertain": "export_uncertain",
}


def refusal(code: ResultExportErrorCode) -> ApiError:
    """The answer of a refusal or of a failure: a closed code and a general message."""
    return ApiError(_STATUS[code], code, _MESSAGES[code])


@dataclass(frozen=True)
class Services:
    """What a sending needs of the application."""

    engine: AsyncEngine
    settings: Settings
    clock: Clock
    embedder: Embedder
    drive: DriveConnections | None
    exports: DriveExportConnections
    google: GoogleExport
    mail: MailConnections | None = None
    calendar: CalendarConnections | None = None

    @classmethod
    def of(cls, state: State) -> "Services":
        return cls(
            engine=state.engine,
            settings=state.settings,
            clock=state.clock,
            embedder=state.embedder,
            drive=state.drive,
            exports=state.drive_export,
            google=state.google_export,
            mail=state.mail,
            calendar=state.calendar,
        )


@dataclass(frozen=True)
class Origin:
    """What gave the result: a run of a workflow, or a Mission (spec 044). `block`: why it may not
    be sent now, asked again just before Google is called."""

    column: Literal["run_id", "mission_id"]
    id: UUID
    block: Callable[[RequestDb], Awaitable[ResultExportBlock | None]]


@dataclass(frozen=True)
class Journal:
    """The closed details of the audit entry of one sending."""

    target_type: AuditTargetType
    target_id: str
    kind: ResultExportKind
    with_sources: bool
    counts: Counts

    def details(self, reason: ResultExportErrorCode | None) -> dict[str, AuditDetailValue]:
        return {
            "kind": self.kind,
            "reason": reason,
            "sections": self.counts.sections,
            "tables": self.counts.tables,
            "sources": self.counts.sources,
            "with_sources": self.with_sources,
        }

    async def write(
        self,
        db: RequestDb,
        outcome: AuditOutcome,
        reason: ResultExportErrorCode | None,
        now: datetime,
    ) -> None:
        await audit.record(
            db,
            action=ACTION,
            outcome=outcome,
            now=now,
            target_type=self.target_type,
            target_id=self.target_id,
            details=self.details(reason),
        )


# --- reading ---


async def finished_run(db: RequestDb, run_id: UUID) -> Run:
    """The person's run, over with a result; 404 `workflow_run_not_found` for anything else."""
    run = await workflow_runs.look(db, run_id)
    if run is None or run.detached or run.taken_back or run.status not in _WITH_A_RESULT:
        raise refusal("workflow_run_not_found")
    return run


async def is_enabled(db: RequestDb, organization_id: UUID) -> bool:
    o = tables.organizations
    statement = select(o.c.result_export_enabled).where(o.c.id == organization_id)
    return bool((await db.connection.execute(statement)).scalar_one())


async def any_confidential(db: RequestDb, knowledge_base_ids: Sequence[UUID]) -> bool:
    """Whether one of these bases is confidential now, whoever may read it."""
    kb = tables.knowledge_bases
    statement = (
        select(kb.c.id)
        .where(kb.c.organization_id == db.organization_id)
        .where(kb.c.id.in_(list(knowledge_base_ids)))
        .where(kb.c.level == "confidential")
        .limit(1)
    )
    return (await db.connection.execute(statement)).first() is not None


async def _source_open(db: RequestDb, run: Run) -> bool:
    """May what comes from the mail, or the calendar, of the person leave: not on the level of the
    confidential models, nor without their authorization (spec 023, FR-26; spec 029, FR-16)."""
    if run.source == "mail":
        level, mine = await organizations.mail_access_now(db), await mail_connections.read_mine(db)
    else:
        level = await organizations.calendar_access_now(db)
        mine = await calendar_connections.read_mine(db)
    return level == "standard" and status_of(mine) == "active"


async def still_readable(db: RequestDb, ctx: OrgContext, run: Run) -> bool:
    """Whether the person can still read what the run was launched on: every base, or their
    own source.
    What the result cites is checked apart (`source_titles`)."""
    if run.source != "bases":
        return await _source_open(db, run)
    readable = await knowledge_bases.readable_now(db, ctx, run.knowledge_base_ids)
    return len(readable) == len(set(run.knowledge_base_ids))


async def _block(db: RequestDb, run: Run) -> ResultExportBlock | None:
    if db.organization_id is None or not await is_enabled(db, db.organization_id):
        return "result_export_disabled"
    if run.source != "bases":
        if not await _source_open(db, run):
            return "result_access_lost"
    elif await any_confidential(db, run.knowledge_base_ids):
        return "result_confidential"
    return None


async def _source_authorized(ctx: OrgContext, run: Run, services: Services) -> bool:
    grants: GoogleGrants | None = services.mail if run.source == "mail" else services.calendar
    if grants is None or not grants.available:
        return False
    connection = await grants.current(ctx.principal)
    if connection is None or connection.status != "connected":
        return False
    try:
        refresh_token = await grants.refresh_token(ctx.principal, connection)
        await grants.tokens.get(ctx.principal.user_id, connection.connection_id, refresh_token)
    except ReconnectRequired:
        await grants.to_be_renewed(ctx.principal, connection)
        return False
    except (ConnectionGone, DriveError):
        return False
    return True


async def check_export(
    db: RequestDb, run_id: UUID, ctx: OrgContext, services: Services
) -> ResultExportCheck:
    """Before the confirmation (no call to Google): may this result be sent, and is my
    authorization to send given."""
    run = await finished_run(db, run_id)
    reason = await _block(db, run)
    connection = await drive_export_connections.read_mine(db)
    if run.source != "bases" and reason is None:
        await db.release()
        if not await _source_authorized(ctx, run, services):
            reason = "result_access_lost"
    return ResultExportCheck(
        allowed=reason is None,
        reason=reason,
        authorized=connection is not None and connection.status == "connected",
    )


# --- sending ---


def is_sealed(final: WorkflowFinal, settings: Settings, ctx: OrgContext, run: Run) -> bool:
    key = SealKey.from_settings(settings)
    return key is not None and check(
        final,
        key=key,
        run_id=run.id,
        user_id=ctx.principal.user_id,
        organization_id=ctx.organization_id,
    )


def _sources_count(body: ResultExportRequest) -> int:
    if body.kind != "document" or not body.with_sources:
        return 0
    return len(
        {cited.n for cited in body.result.citations}
        | {email.n for email in body.result.email_sources}
        | {event.n for event in body.result.event_sources}
    )


async def send(
    db: RequestDb,
    ctx: OrgContext,
    run_id: UUID,
    body: ResultExportRequest,
    services: Services,
) -> ResultExportDone:
    """Create the file of this confirmed sending, or refuse (module docstring)."""
    final, now = body.result, services.clock.now()
    run, sent = await finished_run(db, run_id), Sent.of(final)  # 2
    counts = counts_of(sent)
    journal = Journal(
        "workflow",
        str(run.workflow_id),
        body.kind,
        body.with_sources,
        Counts(counts.sections, counts.tables, _sources_count(body)),
    )

    async def deny(code: ResultExportErrorCode) -> NoReturn:
        await db.record_denial(
            refusal(code),
            action=ACTION,
            now=now,
            target_type="workflow",
            target_id=str(run.workflow_id),
            details=journal.details(code),
        )

    if not is_sealed(final, services.settings, ctx, run):  # 3
        await deny("result_not_recognized")
    if not await is_enabled(db, ctx.organization_id):  # 4
        await deny("result_export_disabled")
    sheets: list[dict[str, Any]] = []
    if body.kind == "spreadsheet":  # 5
        try:
            sheets = spreadsheet_of(sent).sheets
        except ResultTooLarge:
            await deny("result_too_large")
        if not sheets:
            await deny("result_has_no_table")
    if run.source != "bases":
        block = await _block(db, run)
        if block is not None:
            await deny(block)
    else:
        if await any_confidential(db, run.knowledge_base_ids):  # 6
            await deny("result_confidential")
        if not await still_readable(db, ctx, run):  # 7
            await deny("result_access_lost")
    await db.release()  # Google may be asked about the cited documents or the person's grant

    titles = await source_titles(ctx, run, final, services)
    if titles is None:
        await deny_apart(services, ctx, journal, "result_access_lost", now)

    async def block_now(tx: RequestDb) -> ResultExportBlock | None:
        return await _block(tx, run)

    origin = Origin("run_id", run.id, block_now)
    return await deliver(ctx, origin, body, sent, titles, sheets, journal, services, now)


async def deliver(
    ctx: OrgContext,
    origin: Origin,
    body: MissionExportRequest,
    sent: Sent,
    titles: Mapping[int, str],
    sheets: list[dict[str, Any]],
    journal: Journal,
    services: Services,
    now: datetime,
) -> ResultExportDone:
    """Steps 8 to 10, for a result whose rights were just checked. `titles`: of its sources;
    `sheets`: what it gives for a spreadsheet."""
    content: str | bytes
    if body.kind == "document":
        sources = [Source(n, title) for n, title in titles.items()] if body.with_sources else []
        try:
            content = document_of(sent, with_sources=body.with_sources, sources=sources).html
        except ResultTooLarge:
            await deny_apart(services, ctx, journal, "result_too_large", now)
    else:
        try:
            content = await asyncio.to_thread(spreadsheet_file, sheets)
        except ResultTooLarge:
            await deny_apart(services, ctx, journal, "result_too_large", now)

    connection, export_id = await _start(ctx, origin, body, journal, services, now)  # 8, 9
    try:
        exported: Exported | ResultExportErrorCode = await _create(
            ctx, connection, body, content, services
        )  # 10
    except Exception:  # a defect, an answer nobody foresaw: the file may exist (FR-24)
        log_event(
            "google_error",
            level=logging.ERROR,
            operation="files.create",
            category="unexpected",
        )
        exported = Exported("uncertain")
    return await _finish(ctx, export_id, body.kind, journal, exported, services)


async def source_titles(
    ctx: OrgContext, run: Run, final: WorkflowFinal, services: Services
) -> dict[int, str] | None:
    """{n: title of its document} of every source of the result, read now with the person's
    rights (live check of Drive included); None when one of them is out of reach or in doubt. Of a
    run on the mail, {n: subject, sender and date}, on the calendar, {n: title and date}, once
    Google confirms the authorization."""
    if run.source != "bases":
        if not await _source_authorized(ctx, run, services):
            return None
        return {
            email.n: f"{email.subject} — {email.sender}, {email.date.isoformat()}"
            for email in final.email_sources
        } | {
            event.n: f"{event.title}, {event.start_date.isoformat()}"
            for event in final.event_sources
        }
    if not final.citations:
        return {}
    access = DocumentAccess(
        services.engine,
        ctx.principal,
        ctx.organization_id,
        run.knowledge_base_ids,
        drive=services.drive,
        embedder=services.embedder,
        settings=services.settings,
        clock=services.clock,
    )
    wanted = list(dict.fromkeys(cited.chunk_id for cited in final.citations))
    found = {passage.chunk_id: passage for passage in await access.passages(wanted)}
    if any(chunk_id not in found for chunk_id in wanted):
        return None
    titles: dict[int, str] = {}
    for cited in sorted(final.citations, key=lambda cited: cited.n):
        titles.setdefault(cited.n, found[cited.chunk_id].document_name)
    return titles


async def deny_apart(
    services: Services,
    ctx: OrgContext,
    journal: Journal,
    code: ResultExportErrorCode,
    now: datetime,
) -> NoReturn:
    """A refusal once the request's transaction is released: logged in a short one."""
    async with organization_transaction(services.engine, ctx.principal, ctx.organization_id) as db:
        await journal.write(db, "denied", code, now)
    raise refusal(code)


def _lock_key(organization_id: UUID, user_id: UUID) -> int:
    digest = hashlib.blake2b(
        b"result-export" + organization_id.bytes + user_id.bytes, digest_size=8
    ).digest()
    return int.from_bytes(digest, "big", signed=True)


async def _start(
    ctx: OrgContext,
    origin: Origin,
    body: MissionExportRequest,
    journal: Journal,
    services: Services,
    now: datetime,
) -> tuple[ExportConnection, UUID]:
    """Steps 8 and 9 in one short transaction, committed before Google is called. The setting and
    the confidentiality are read again: a sending confirmed but not gone yet is refused once the
    organization stopped it (FR-14)."""
    user_id, organization_id = ctx.principal.user_id, ctx.organization_id
    async with organization_transaction(services.engine, ctx.principal, organization_id) as db:
        await db.connection.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": _lock_key(organization_id, user_id)}
        )
        await organizations.require_open(db)  # spec 030: nothing leaves any more
        code: ResultExportErrorCode | None = None
        export_id: UUID | None = None
        block = await origin.block(db)
        connection = await drive_export_connections.read_mine(db)
        if block is not None:
            code = block
        elif connection is None:
            code = "export_not_authorized"
        elif connection.status != "connected":
            code = "export_reconnect_required"
        elif await _in_progress(db, origin, user_id, now):
            code = "result_export_in_progress"
        else:
            export_id = await _insert(db, origin, body, now)
            if export_id is None:  # this confirmation was already received
                code = "result_export_in_progress"
        if code is not None:
            await journal.write(db, "denied", code, now)
    if code is not None:
        raise refusal(code)
    assert connection is not None and export_id is not None
    return connection, export_id


async def _in_progress(db: RequestDb, origin: Origin, user_id: UUID, now: datetime) -> bool:
    r = tables.result_exports
    statement = (
        select(r.c.id)
        .where(r.c.organization_id == db.organization_id)
        .where(r.c.user_id == user_id)
        .where(r.c[origin.column] == origin.id)
        .where(r.c.outcome.is_(None))
        .where(r.c.started_at > now - IN_PROGRESS_WINDOW)
        .limit(1)
    )
    return (await db.connection.execute(statement)).first() is not None


async def _insert(
    db: RequestDb, origin: Origin, body: MissionExportRequest, now: datetime
) -> UUID | None:
    """The row of this confirmation, or None if it exists (here or in any organization)."""
    r = tables.result_exports
    statement = (
        upsert(r)
        .values(
            id=uuid4(),
            organization_id=db.organization_id,
            user_id=db.user_id,
            **{origin.column: origin.id},
            confirmation_id=body.confirmation_id,
            kind=body.kind,
            started_at=now,
        )
        .on_conflict_do_nothing(index_elements=[r.c.confirmation_id])
        .returning(r.c.id)
    )
    export_id: UUID | None = (await db.connection.execute(statement)).scalar_one_or_none()
    return export_id


async def _create(
    ctx: OrgContext,
    connection: ExportConnection,
    body: MissionExportRequest,
    content: str | bytes,
    services: Services,
) -> Exported | ResultExportErrorCode:
    """The access token of the authorization, then the creation: once. No connection is held."""
    principal, exports = ctx.principal, services.exports
    try:
        refresh_token = await exports.refresh_token(principal, connection)
        token = await exports.tokens.get(principal.user_id, connection.connection_id, refresh_token)
    except ReconnectRequired:
        await exports.to_be_renewed(principal, connection)
        return "export_reconnect_required"
    except ConnectionGone:
        return "export_not_authorized"
    except DriveError:
        return "export_unreachable"
    if isinstance(content, str):
        exported = await services.google.create_document(token, body.title, content)
    else:
        exported = await services.google.create_spreadsheet(token, body.title, content)
    if exported.token_refused:
        exports.tokens.forget(principal.user_id, refused=token)
        await exports.to_be_renewed(principal, connection)
        return "export_reconnect_required"
    return exported


async def _finish(
    ctx: OrgContext,
    export_id: UUID,
    kind: ResultExportKind,
    journal: Journal,
    exported: Exported | ResultExportErrorCode,
    services: Services,
) -> ResultExportDone:
    """The outcome and its audit entry, in a short transaction; then the answer."""
    now = services.clock.now()
    if isinstance(exported, str):  # the token could not be had: nothing was asked to create
        outcome: ExportOutcome = "unreachable" if exported == "export_unreachable" else "refused"
        code: ResultExportErrorCode | None = exported
    else:
        outcome = exported.outcome
        code = None if outcome == "created" else _FAILURES[outcome]
    r = tables.result_exports
    async with organization_transaction(services.engine, ctx.principal, ctx.organization_id) as db:
        await db.connection.execute(
            update(r)
            .where(r.c.organization_id == ctx.organization_id)
            .where(r.c.id == export_id)
            .values(outcome=outcome, finished_at=now)
        )
        await journal.write(db, "success" if code is None else "error", code, now)
    if code is not None:
        raise refusal(code)
    assert not isinstance(exported, str) and exported.url is not None
    return ResultExportDone(url=exported.url, kind=kind)
