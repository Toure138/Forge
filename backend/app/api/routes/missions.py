"""The Missions (spec 033, plan P3 and P6; ADR-0026).

GET  /missions/preparation-costs     -> the most a preparation can cost, for each model usable for
                                        them in the active organization
GET  /missions/mine                  -> `MyMissions`: at work, and ended without their person (059)
GET  /missions/{mission_id}          -> `MissionView`, with the offer of the moment
GET  /missions/{mission_id}/follow   -> the run again, from its first event, then the rest (059);
                                        409 `mission_not_running` when it is over
POST /missions/{mission_id}/seen     -> 204: the person knows how it ended (059)
POST /missions/{mission_id}/approve  -> the run, as Server-Sent Events (`api/mission_runs.py`)
POST /missions/{mission_id}/refuse   -> 204: nothing was read, and nothing will be
POST /missions/{mission_id}/stop     -> 204, even if it is over: no other call to the model
POST /missions/{mission_id}/sending  -> 204: the answer to a text about to leave (037)
GET  /missions/{mission_id}/calculations/{n}            -> a calculation of the result (spec 035)
GET  /missions/{mission_id}/calculations/{n}/rows/{row} -> the rows of the files behind one of its
                                                           rows
GET  /missions/{mission_id}/sources/{n}                 -> the email or the event [n] of the
                                                           result, read at Google now (spec 044)
GET  /missions/{mission_id}/workbook                    -> all of them, in an Excel file

The preparation is a message to the agent: `POST /agents/mission/stream`.

Needs `agents:use` in the active organization, or `results:download` for the Excel file; 404
`agent_not_found` when the Missions are off (`MISSIONS_ENABLED`). A Mission is the current person's:
that of anyone else, administrators included, is 404 `conversation_not_found`, like one that does
not exist. The approval names the
offer that was shown and nothing else: one that changed since then is 409 `mission_changed`, and
nothing starts. A calculation is made again each time, with the rights of the moment: a document
that is out of reach, or that changed, is 409 `calculation_unavailable`, without saying which. Every
refusal is a JSON error, before any stream is opened. Last of all, the
approval sets the most the run can cost aside, in one go (spec 013).
"""

from collections.abc import Sequence
from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Request, Response, status
from sse_starlette.sse import EventSourceResponse

from app.agents.mission.cost import preparation_micros
from app.api import mission_runs
from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.api.following import FollowingResponse, RunsAtWork
from app.api.plan_runs import PlanRun
from app.api.routes.agents import (
    AgentsUse,
    approved_mission,
    make_regular,
    mission_view,
    pay_mission,
)
from app.calculation.process import Answer
from app.calculation.values import MAX_ROWS
from app.core.authz import OrgContext, agent_not_found, require
from app.core.errors import ApiError
from app.db.context import RequestDb, RequestDbDep
from app.schemas.calculations import (
    CalculationRows,
    CalculationView,
    KeptCalculation,
)
from app.schemas.missions import (
    AnswerSending,
    ApproveMission,
    MissionOffer,
    MissionView,
    MyMissions,
    PreparationCost,
    TaskModels,
)
from app.schemas.outside import OutsideSourceView
from app.services import (
    email_rules,
    mission_services,
    missions,
    model_gateway,
    result_files,
)
from app.services.calculations import (
    Calculations,
    OutOfReach,
    calculation_unavailable,
    rows_of,
    view_of,
)
from app.services.conversations import conversation_not_found
from app.services.document_access import DocumentAccess
from app.services.missions import Mission
from app.services.search import Passage

_XLSX: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


router = APIRouter(prefix="/missions", tags=["missions"])


def _missions_exist(ctx: AgentsUse, request: Request) -> OrgContext:
    if request.app.state.registry.spec(missions.AGENT_NAME) is None:
        raise agent_not_found()
    return ctx


def _files_of_missions(
    ctx: Annotated[OrgContext, require("results:download")], request: Request
) -> OrgContext:
    return _missions_exist(ctx, request)


MissionsUse = Annotated[OrgContext, Depends(_missions_exist)]
MissionFiles = Annotated[OrgContext, Depends(_files_of_missions)]


@router.get(
    "/preparation-costs", name="mission_preparation_costs", response_model=list[PreparationCost]
)
async def preparation_costs(
    _: MissionsUse, db: RequestDbDep, catalog: CatalogDep, settings: SettingsDep, request: Request
) -> list[PreparationCost]:
    rules = await model_gateway.read_rules(db)
    usable = model_gateway.usable_models(
        rules,
        catalog,
        settings,
        request.app.state.registry.spec(missions.AGENT_NAME).required_capabilities,
        confidential=False,
        requires_known_price=True,
    )
    return [
        PreparationCost(
            model_id=entry.id,
            max_cost_usd=preparation_micros(entry) / 1_000_000,
            automatic=entry.id == rules.model_of("strong"),
        )
        for entry in usable
    ]


@router.get("/mine", name="my_missions", response_model=MyMissions)
async def my_missions(
    ctx: MissionsUse, db: RequestDbDep, clock: ClockDep, settings: SettingsDep, request: Request
) -> MyMissions:
    mine = await missions.mine(
        db, ctx, now=clock.now(), retention_days=settings.conversation_retention_days
    )
    if mine.running is not None and mine.running.asks:
        at_work: RunsAtWork = request.app.state.runs_at_work
        run = at_work.get(mine.running.mission_id)
        mine.running.asks = run is not None and not run.is_followed
    return mine


@router.get("/{mission_id}", name="get_mission", response_model=MissionView)
async def get_mission(
    mission_id: UUID, ctx: MissionsUse, db: RequestDbDep, clock: ClockDep, request: Request
) -> MissionView:
    return await mission_view(db, ctx, clock, request, await missions.find(db, mission_id))


async def _kept(
    db: RequestDb, ctx: OrgContext, request: Request, mission_id: UUID
) -> list[KeptCalculation]:
    """Those of the result; the connection is then given back: calculating takes a while."""
    state = request.app.state
    kept = await missions.calculations_of(
        db,
        ctx,
        mission_id,
        now=state.clock.now(),
        retention_days=state.settings.conversation_retention_days,
    )
    await db.release()
    return kept


def _access(ctx: OrgContext, request: Request, kept: Sequence[KeptCalculation]) -> DocumentAccess:
    state = request.app.state
    return DocumentAccess(
        state.engine,
        ctx.principal,
        ctx.organization_id,
        list(
            {
                table.knowledge_base_id
                for one in kept
                for table in one.calculation.tables
                if table.knowledge_base_id is not None
            }
        ),
        drive=state.drive,
        embedder=state.embedder,
        settings=state.settings,
        clock=state.clock,
        store=state.store,
    )


async def _made_again(
    ctx: OrgContext,
    request: Request,
    kept: Sequence[KeptCalculation],
    n: int,
    row: int | None,
    *,
    left_out: bool = False,
) -> tuple[Answer, list[Passage]]:
    one = next((one for one in kept if one.n == n), None)
    if one is None:
        raise calculation_unavailable()
    calculations: Calculations = request.app.state.calculations
    try:
        return await calculations.again(
            _access(ctx, request, [one]), one.calculation, row=row, left_out=left_out
        )
    except OutOfReach:
        raise calculation_unavailable() from None


@router.get(
    "/{mission_id}/calculations/{n}", name="get_calculation", response_model=CalculationView
)
async def get_calculation(
    mission_id: UUID, n: int, ctx: MissionsUse, db: RequestDbDep, request: Request
) -> CalculationView:
    kept = await _kept(db, ctx, request, mission_id)
    return view_of(n, *await _made_again(ctx, request, kept, n, None))


@router.get(
    "/{mission_id}/calculations/{n}/rows/{row}",
    name="get_calculation_rows",
    response_model=CalculationRows,
)
async def get_calculation_rows(
    mission_id: UUID,
    n: int,
    row: Annotated[int, Path(ge=0, le=MAX_ROWS)],
    ctx: MissionsUse,
    db: RequestDbDep,
    request: Request,
) -> CalculationRows:
    """`row`: its place in the result, from 0."""
    kept = await _kept(db, ctx, request, mission_id)
    answer, _ = await _made_again(ctx, request, kept, n, row)
    if not answer.origin:
        raise calculation_unavailable()
    return rows_of(answer)


@router.get(
    "/{mission_id}/calculations/{n}/left-out",
    name="get_calculation_left_out",
    response_model=CalculationRows,
)
async def get_calculation_left_out(
    mission_id: UUID, n: int, ctx: MissionsUse, db: RequestDbDep, request: Request
) -> CalculationRows:
    """The rows of the files that the calculation did not count (spec 048, FR-4)."""
    kept = await _kept(db, ctx, request, mission_id)
    return rows_of((await _made_again(ctx, request, kept, n, None, left_out=True))[0])


@router.get(
    "/{mission_id}/sources/{n}", name="open_mission_source", response_model=OutsideSourceView
)
async def open_mission_source(
    mission_id: UUID,
    n: Annotated[int, Path(ge=1)],
    ctx: MissionsUse,
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> OutsideSourceView:
    """404 `conversation_not_found` too when [n] is neither an email nor an event."""
    state = request.app.state
    retention = state.settings.conversation_retention_days
    kept = await missions.outside_of(db, ctx, mission_id, now=clock.now(), retention_days=retention)
    item = next((one for one in kept.items if one.n == n), None)
    if item is None:
        raise conversation_not_found()
    return await mission_services.open_source(db, ctx, state, mission_id, item)


@router.get(
    "/{mission_id}/workbook",
    name="download_workbook",
    response_class=Response,
    responses={200: {"content": {_XLSX: {}}}},
)
async def download_workbook(
    mission_id: UUID, ctx: MissionFiles, db: RequestDbDep, clock: ClockDep, request: Request
) -> Response:
    """Made again each time, and kept nowhere (FR-16). Like the other files made from a result, the
    organization may stop it (spec 036, FR-15)."""
    kept = await _kept(db, ctx, request, mission_id)
    if not kept:
        raise calculation_unavailable()
    journal = result_files.Journal(
        request.app.state.engine, ctx, "excel", "agent", missions.AGENT_NAME, clock.now()
    )
    if not ctx.result_files_enabled:
        await journal.deny("result_files_disabled")
    calculations: Calculations = request.app.state.calculations
    try:
        data = await calculations.workbook(
            _access(ctx, request, kept), [one.calculation for one in kept], now=clock.now()
        )
    except OutOfReach:
        await journal.write("denied", "calculation_unavailable")
        raise calculation_unavailable() from None
    await journal.write("success", counts={"tables": len(kept)})
    return Response(
        data,
        media_type=_XLSX,
        headers={
            "Content-Disposition": 'attachment; filename="calculs.xlsx"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{mission_id}/approve", name="approve_mission")
async def approve_mission(
    mission_id: UUID,
    body: ApproveMission,
    ctx: MissionsUse,
    db: RequestDbDep,
    clock: ClockDep,
    catalog: CatalogDep,
    request: Request,
) -> EventSourceResponse:
    runs: list[PlanRun] = []
    offers: list[MissionOffer] = []

    async def offer_now(mission: Mission) -> tuple[MissionOffer, TaskModels | None]:
        run, offer = await approved_mission(db, ctx, clock, request, mission)
        runs.append(run)
        offers.append(offer)
        return offer, missions.models_of(mission.plan, run.models)

    now = clock.now()
    mission = await missions.approve(
        db, mission_id, body.offer, offer_now=offer_now, catalog=catalog, now=now
    )
    account = await pay_mission(db, ctx, clock, request, runs[0], mission)
    rule = await email_rules.for_launch(db, ctx, request.app.state, mission)
    if body.regular is not None:  # spec 063: what was just agreed to, done again at these dates
        await make_regular(db, ctx, mission, runs[0], offers[0], body.regular, now=now)
    # The transaction is committed when this function returns (`RequestDbDep`, scope « function »),
    # before the stream is opened; what fails until then takes the approval back.
    return mission_runs.execution(runs[0], mission, now, account, rule)


@router.post("/{mission_id}/refuse", name="refuse_mission", status_code=status.HTTP_204_NO_CONTENT)
async def refuse_mission(
    mission_id: UUID, ctx: MissionsUse, db: RequestDbDep, clock: ClockDep, catalog: CatalogDep
) -> None:
    await missions.refuse(db, mission_id, catalog=catalog, now=clock.now())


@router.get("/{mission_id}/follow", name="follow_mission")
async def follow_mission(
    mission_id: UUID, ctx: MissionsUse, db: RequestDbDep, request: Request
) -> EventSourceResponse:
    await missions.find(db, mission_id)
    at_work: RunsAtWork = request.app.state.runs_at_work
    run = at_work.get(mission_id)
    if run is None:
        raise ApiError(409, "mission_not_running", "This Mission is not at work any more.")
    return FollowingResponse(run)


@router.post("/{mission_id}/seen", name="see_mission", status_code=status.HTTP_204_NO_CONTENT)
async def see_mission(mission_id: UUID, ctx: MissionsUse, db: RequestDbDep) -> None:
    await missions.seen(db, mission_id)


@router.post("/{mission_id}/stop", name="stop_mission", status_code=status.HTTP_204_NO_CONTENT)
async def stop_mission(
    mission_id: UUID,
    ctx: MissionsUse,
    db: RequestDbDep,
    request: Request,
    background: BackgroundTasks,
) -> None:
    await missions.stop(db, mission_id)
    at_work: RunsAtWork = request.app.state.runs_at_work
    background.add_task(at_work.stop, mission_id)  # once this is committed: its end reads it


@router.post("/{mission_id}/sending", name="answer_sending", status_code=status.HTTP_204_NO_CONTENT)
async def answer_sending(
    mission_id: UUID, body: AnswerSending, ctx: MissionsUse, db: RequestDbDep
) -> None:
    """Once, for the text that is shown now; 409 `sending_not_pending` otherwise."""
    await missions.answer_sending(db, mission_id, body)
