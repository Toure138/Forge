"""Conversations (spec 004, T051; FR-49, FR-63; plan « Contrat API », « Ouvrir une citation »).

GET /conversations/{conversation_id}/messages/{message_id}/citations/{n} -> `CitationView`

Needs `configured_agents:use` in the active organization, which every role has (spec 009, ADR-0012):
a Guest checks the answers of the agents shared with them, and reads nothing else of a base;
the conversation must be the current user's (`conversation_not_found` otherwise, the same answer
as one that does not exist), the message one of its answers and `n` one of that answer's citations
(`citation_not_found` otherwise). The rights are checked again at EVERY opening
(`conversations.open_citation`): `available` with the passage's text, its document's name and its
address read now (spec 006: of a Drive document, its file is checked with Google, with the
reader's own token, FR-48); `document_deleted` or `access_removed`, without anything of the
passage; for an
Owner or Admin of the organization who is not a member of the base, 403
`not_a_knowledge_base_member`, audited (FR-13, decision (a) of 2026-12-09). Only a
passage given to the user, and cited by that answer, can be opened: no id of a passage is ever
taken from the request.

GET  /conversations/{conversation_id}/messages/{message_id}/calculations/{n} -> `CalculationView`
GET  .../calculations/{n}/rows/{row} and .../calculations/{n}/left-out -> `CalculationRows`: the
calculation of an answer on an attached sheet, made again now (spec 048); 409
`calculation_unavailable` once the file is gone, or is not the same

GET  /conversations/{conversation_id}/messages/{message_id}/file -> `ResultFileCheck` (spec 036)
POST /conversations/{conversation_id}/messages/{message_id}/file -> the result of the Analyst or of
a Mission as a Word or PowerPoint file, with the rights of the moment (`results:download`)

GET  /conversations/{conversation_id}/messages/{message_id}/exports/check -> `ResultExportCheck`
POST /conversations/{conversation_id}/messages/{message_id}/exports -> 201 `ResultExportDone`: the
result of a Mission, in a file created in the person's Google Drive (spec 044, `results:export`)
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.api.dependencies import CatalogDep, ClockDep, FileAccessDep, SettingsDep, StoreDep
from app.api.events import answer_originals
from app.api.routes.agents import model_chooser
from app.calculation.process import Answer
from app.calculation.values import MAX_ROWS
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.calculations import Calculation, CalculationRows, CalculationView
from app.schemas.conversations import (
    ConversationEntry,
    ConversationPage,
    ConversationQuery,
    ConversationView,
    DeletedConversations,
    ExchangePage,
    RenameInput,
)
from app.schemas.result_exports import (
    MissionExportRequest,
    ResultExportCheck,
    ResultExportDone,
)
from app.schemas.result_files import ResultFileCheck, ResultFileRequest
from app.schemas.search import CitationView
from app.services import (
    conversation_reading,
    conversations,
    drive_files,
    email_batches,
    mission_exports,
    result_files,
)
from app.services.attached_tables import AnswerOriginals
from app.services.calculations import (
    Calculations,
    OutOfReach,
    calculation_unavailable,
    rows_of,
    view_of,
)
from app.services.search import AttachedTo, Passage

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get(
    "/{conversation_id}/messages/{message_id}/citations/{n}",
    name="open_citation",
    response_model=CitationView,
)
async def open_citation(
    conversation_id: UUID,
    message_id: UUID,
    n: Annotated[int, Path(ge=1, description="The number of the citation in the answer, from 1.")],
    ctx: Annotated[OrgContext, require("configured_agents:use")],
    db: RequestDbDep,
    clock: ClockDep,
    files: FileAccessDep,
    settings: SettingsDep,
) -> CitationView:
    async def drive_check(file_id: str, acl_emails: Sequence[str], acl_uncertain: bool) -> bool:
        # Spec 006 (FR-48): the reader's own access to the file, checked now (cache permitted).
        return await files.may_read(
            ctx.principal,
            ctx.organization_id,
            file_id,
            acl_emails,
            acl_uncertain,
            permitted="drive:connect" in ctx.permissions,
        )

    return await conversations.open_citation(
        db,
        ctx,
        conversation_id,
        message_id,
        n,
        now=clock.now(),
        retention_days=settings.conversation_retention_days,
        drive_check=drive_check,
    )


@dataclass(frozen=True)
class CalculationOfAnswer:
    """The calculation `n` of an answer of this person, that each route makes again."""

    n: int
    calculation: Calculation
    access: AnswerOriginals
    calculations: Calculations

    async def again(
        self, row: int | None = None, *, left_out: bool = False
    ) -> tuple[Answer, list[Passage]]:
        try:
            return await self.calculations.again(
                self.access, self.calculation, row=row, left_out=left_out
            )
        except OutOfReach:
            raise calculation_unavailable() from None


async def _calculation_of_answer(
    conversation_id: UUID,
    message_id: UUID,
    n: Annotated[int, Path(ge=1)],
    ctx: Annotated[OrgContext, require("configured_agents:use")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    files: FileAccessDep,
    request: Request,
) -> CalculationOfAnswer:
    kept = await conversations.calculations_of(
        db,
        ctx,
        conversation_id,
        message_id,
        now=clock.now(),
        retention_days=settings.conversation_retention_days,
    )
    await db.release()  # calculating takes a while
    one = next((one for one in kept if one.n == n), None)
    if one is None:
        raise calculation_unavailable()
    await drive_files.require_open(files, ctx, conversation_id, store)
    state = request.app.state
    attached = AttachedTo(conversation_id, drive_checked=True)
    tables = one.calculation.tables
    bases = {t.knowledge_base_id for t in tables if t.knowledge_base_id is not None}
    access = answer_originals(state, ctx, sorted(bases), attached)
    return CalculationOfAnswer(n, one.calculation, access, state.calculations)


CalculationDep = Annotated[CalculationOfAnswer, Depends(_calculation_of_answer)]
_CALCULATION = "/{conversation_id}/messages/{message_id}/calculations/{n}"


@router.get(_CALCULATION, name="get_answer_calculation", response_model=CalculationView)
async def get_answer_calculation(one: CalculationDep) -> CalculationView:
    return view_of(one.n, *await one.again())


@router.get(
    _CALCULATION + "/rows/{row}",
    name="get_answer_calculation_rows",
    response_model=CalculationRows,
)
async def get_answer_calculation_rows(
    row: Annotated[int, Path(ge=0, le=MAX_ROWS)], one: CalculationDep
) -> CalculationRows:
    """`row`: its place in the result, from 0."""
    answer, _ = await one.again(row)
    if not answer.origin:
        raise calculation_unavailable()
    return rows_of(answer)


@router.get(
    _CALCULATION + "/left-out",
    name="get_answer_calculation_left_out",
    response_model=CalculationRows,
)
async def get_answer_calculation_left_out(one: CalculationDep) -> CalculationRows:
    """The rows of the file that the calculation did not count (FR-4)."""
    answer, _ = await one.again(left_out=True)
    return rows_of(answer)


FileUser = Annotated[OrgContext, require("results:download")]


@router.get(
    "/{conversation_id}/messages/{message_id}/file",
    name="check_result_file",
    response_model=ResultFileCheck,
)
async def check_result_file(
    conversation_id: UUID,
    message_id: UUID,
    ctx: FileUser,
    db: RequestDbDep,
    clock: ClockDep,
    files: FileAccessDep,
) -> ResultFileCheck:
    return await result_files.check_answer(db, ctx, conversation_id, message_id, clock.now(), files)


@router.post(
    "/{conversation_id}/messages/{message_id}/file",
    name="download_result_file",
    response_class=Response,
)
async def download_result_file(
    conversation_id: UUID,
    message_id: UUID,
    body: ResultFileRequest,
    ctx: FileUser,
    db: RequestDbDep,
    clock: ClockDep,
    files: FileAccessDep,
) -> Response:
    return await result_files.answer_file(
        db, ctx, conversation_id, message_id, body, clock.now(), files
    )


Sender = Annotated[OrgContext, require("results:export")]


@router.get(
    "/{conversation_id}/messages/{message_id}/exports/check",
    name="check_mission_export",
    response_model=ResultExportCheck,
)
async def check_mission_export(
    conversation_id: UUID,
    message_id: UUID,
    ctx: Sender,
    db: RequestDbDep,
    files: FileAccessDep,
    request: Request,
) -> ResultExportCheck:
    return await mission_exports.check(
        db, ctx, conversation_id, message_id, request.app.state, files
    )


@router.post(
    "/{conversation_id}/messages/{message_id}/exports",
    name="export_mission_result",
    response_model=ResultExportDone,
    status_code=201,
)
async def export_mission_result(
    conversation_id: UUID,
    message_id: UUID,
    body: MissionExportRequest,
    ctx: Sender,
    db: RequestDbDep,
    files: FileAccessDep,
    request: Request,
) -> ResultExportDone:
    return await mission_exports.send(
        db, ctx, conversation_id, message_id, body, request.app.state, files
    )


HistoryContext = Annotated[OrgContext, require("conversations:manage_own")]


@router.post("/list", response_model=ConversationPage)
async def list_conversations(
    body: ConversationQuery,
    ctx: HistoryContext,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    request: Request,
) -> ConversationPage:
    async def first_question(conversation_id: UUID) -> str | None:
        return await conversation_reading.first_assistant_question(
            settings,
            request.app.state.registry,
            ctx.organization_id,
            ctx.principal.user_id,
            conversation_id,
        )

    return await conversations.list_page(
        db, ctx, clock.now(), settings.conversation_retention_days, body, first_question
    )


@router.put("/{conversation_id}/title", response_model=ConversationEntry)
async def rename_conversation(
    conversation_id: UUID,
    body: RenameInput,
    ctx: HistoryContext,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> ConversationEntry:
    return await conversations.rename(
        db, ctx, conversation_id, body.title, clock.now(), settings.conversation_retention_days
    )


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: UUID,
    ctx: HistoryContext,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    request: Request,
) -> Response:
    await email_batches.end_with_conversations(db, ctx, request.app.state, conversation_id)
    await conversations.delete_one(
        db, ctx, conversation_id, store, clock.now(), settings.conversation_retention_days
    )
    return Response(status_code=204)


@router.delete("", response_model=DeletedConversations)
async def delete_conversations(
    ctx: HistoryContext, db: RequestDbDep, store: StoreDep, request: Request
) -> DeletedConversations:
    await email_batches.end_with_conversations(db, ctx, request.app.state, None)
    return DeletedConversations(deleted=await conversations.delete_all(db, ctx, store))


@router.get("/{conversation_id}", response_model=ConversationView)
async def read_conversation(
    conversation_id: UUID,
    ctx: HistoryContext,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    catalog: CatalogDep,
    files: FileAccessDep,
    request: Request,
) -> ConversationView:
    return await conversation_reading.open_history(
        db,
        ctx,
        conversation_id,
        clock.now(),
        settings,
        request.app.state.registry,
        catalog,
        files,
        model_chooser(request),
    )


@router.get("/{conversation_id}/exchanges", response_model=ExchangePage)
async def read_older_exchanges(
    conversation_id: UUID,
    before: Annotated[int, Query(ge=0)],
    ctx: HistoryContext,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    catalog: CatalogDep,
    files: FileAccessDep,
    request: Request,
) -> ExchangePage:
    return await conversation_reading.older_exchanges(
        db,
        ctx,
        conversation_id,
        before,
        clock.now(),
        settings,
        request.app.state.registry,
        files,
        catalog,
    )
