"""Send the result of a Mission to Google Docs or Sheets (spec 044, plan P12; FR-8; AC-5;
ADR-0018, ADR-0033).

The result is read again from the database with the rights of the moment, as for a Word file: there
is no seal, and nothing comes from the browser but the title and the choice of the person, who
confirms each sending. What the plan says of it is only a wish.

It never leaves when something that it came from is confidential: the mark that it was kept with, or
the level NOW of a base of the conversation, of the mail, of the calendar or of the server. A
service that cannot be used any more, a source out of reach: the doubt refuses, without saying
which. The rest is that of the sendings of the workflows (`result_exports.deliver`): one at a time,
the setting and the levels read again just before Google is called, one audit entry.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, NoReturn
from uuid import UUID

from starlette.datastructures import State

from app.agents.blocks.write import AccessLost
from app.core.authz import OrgContext
from app.db.context import RequestDb, organization_transaction
from app.schemas.conversations import ShownPastAnswer
from app.schemas.missions import MissionPlan
from app.schemas.outside import KeptOutside
from app.schemas.result_exports import (
    MissionExportRequest,
    ResultExportBlock,
    ResultExportCheck,
    ResultExportDone,
    ResultExportErrorCode,
)
from app.services import (
    conversation_reading,
    drive_export_connections,
    mission_services,
    missions,
    result_exports,
    result_files,
)
from app.services.drive_access import FileAccess
from app.services.export_content import Counts, ResultTooLarge, Sent, counts_of, spreadsheet_of
from app.services.personal_access import SourceUnavailable
from app.services.result_exports import Journal, Origin, Services


@dataclass(frozen=True)
class _Result:
    mission_id: UUID
    label: str
    plan: MissionPlan
    outside: KeptOutside | None
    knowledge_base_ids: list[UUID]
    answer: ShownPastAnswer | None  # None: something that it says is out of reach
    incomplete: bool


async def _result(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    state: State,
    files: FileAccess,
) -> _Result:
    """That of the current person; 404 `conversation_not_found` for any other, and for an answer
    that is not of a Mission. Gives the connection back."""
    now, retention = state.clock.now(), state.settings.conversation_retention_days
    kept = await missions.of_message(db, conversation_id, message_id)
    if kept is None:
        raise result_exports.refusal("conversation_not_found")
    past = await conversation_reading.read_result(
        db, ctx, conversation_id, message_id, now, retention, files
    )
    return _Result(
        kept.mission.id,
        kept.label,
        kept.mission.plan,
        kept.outside,
        list(past.knowledge_base_ids),
        past.answer,
        past.incomplete,
    )


async def _block(
    db: RequestDb, ctx: OrgContext, state: State, result: _Result
) -> ResultExportBlock | None:
    if not await result_exports.is_enabled(db, ctx.organization_id):
        return "result_export_disabled"
    held = await held_back(
        db,
        ctx,
        state,
        label=result.label,
        plan=result.plan,
        outside=result.outside,
        knowledge_base_ids=result.knowledge_base_ids,
    )
    return held or ("result_access_lost" if result.answer is None else None)


async def held_back(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    *,
    label: str,
    plan: MissionPlan,
    outside: KeptOutside | None,
    knowledge_base_ids: Sequence[UUID],
) -> Literal["result_confidential", "result_access_lost"] | None:
    """Why nothing of a result may leave now, by its mark and by the levels of the moment (module
    docstring); what it cites is read apart."""
    if label not in ("public", "private_standard"):
        return "result_confidential"
    if await result_exports.any_confidential(db, knowledge_base_ids):
        return "result_confidential"
    if outside is not None and outside.services:
        try:
            services = await mission_services.now(db, ctx, state, plan)
        except AccessLost:
            return "result_access_lost"
        if services.confidential:
            return "result_confidential"
        if not set(outside.services) <= services.levels.keys():
            return "result_access_lost"
    return None


async def _titles(ctx: OrgContext, state: State, result: _Result) -> dict[int, str] | None:
    """Of every source; those of the emails and of the events are read at Google now, and nowhere
    else (FR-14). None: one of them is out of reach."""
    assert result.answer is not None
    titles = result_files.titles_of(result.answer)
    items = [] if result.outside is None else result.outside.items
    try:
        found = await mission_services.titles_of(state, ctx, result.mission_id, items)
    except SourceUnavailable:
        return None
    return titles | found if found.keys() == {one.n for one in items} else None


async def check(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    state: State,
    files: FileAccess,
) -> ResultExportCheck:
    """Before the confirmation: may it be sent, and is my authorization to send given."""
    result = await _result(db, ctx, conversation_id, message_id, state, files)
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        reason = await _block(tx, ctx, state, result)
        connection = await drive_export_connections.read_mine(tx)
    return ResultExportCheck(
        allowed=reason is None,
        reason=reason,
        authorized=connection is not None and connection.status == "connected",
    )


async def send(
    db: RequestDb,
    ctx: OrgContext,
    conversation_id: UUID,
    message_id: UUID,
    body: MissionExportRequest,
    state: State,
    files: FileAccess,
) -> ResultExportDone:
    """Create the file of this confirmed sending, or refuse (module docstring)."""
    services, now = Services.of(state), state.clock.now()
    result = await _result(db, ctx, conversation_id, message_id, state, files)
    answer = result.answer
    names = {} if answer is None else result_files.titles_of(answer)
    sent = Sent("" if answer is None else answer.text, frozenset(names), result.incomplete)
    counts = counts_of(sent)
    shown = len(names) if body.kind == "document" and body.with_sources else 0
    journal = Journal(
        "agent",
        missions.AGENT_NAME,
        body.kind,
        body.with_sources,
        Counts(counts.sections, counts.tables, shown),
    )

    async def deny(code: ResultExportErrorCode) -> NoReturn:
        await result_exports.deny_apart(services, ctx, journal, code, now)
        raise AssertionError("refused")

    async def block(tx: RequestDb) -> ResultExportBlock | None:
        return await _block(tx, ctx, state, result)

    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        reason = await block(tx)
    if reason is not None:
        await deny(reason)
    sheets: list[dict[str, Any]] = []
    if body.kind == "spreadsheet":
        try:
            sheets = spreadsheet_of(sent).sheets
        except ResultTooLarge:
            await deny("result_too_large")
        if not sheets:
            await deny("result_has_no_table")
    titles = await _titles(ctx, state, result)
    if titles is None:
        await deny("result_access_lost")
    origin = Origin("mission_id", result.mission_id, block)
    return await result_exports.deliver(
        ctx, origin, body, sent, titles, sheets, journal, services, now
    )
