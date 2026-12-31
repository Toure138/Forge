"""A photo read as a table by a model that sees images (spec 048, plan « Serveur »).

GET  /photo-readings/offer?level=standard|confidential -> `PhotoOffer`: the model, and the most that
                                                          it can cost
POST /photo-readings                                   -> `PhotoTable`: the raw body of one photo,
                                                          with the headers of an attached file

Both need `attachments:add`. The order of the POST: the headers, the model that the level permits,
the connection released, the body received and checked, the photo made again smaller with nothing
but its pixels (in the isolated child), then one call, journaled by a number and closed words.
Neither the photo nor the table is kept.
"""

from functools import partial
from pathlib import Path
from typing import Annotated, Final

import anyio
from fastapi import APIRouter, Request

from app.agents.photo import reader
from app.api.dependencies import ClockDep, SettingsDep, StoreDep
from app.api.events import model_ref, run_account, spending_refusal
from app.api.routes.agents import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    RunAgent,
    model_refused,
    ranked_model,
    report_failure,
    spending_limit_reached,
)
from app.core.authz import OrgContext, require
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import ModelEntry, bounded
from app.db.context import RequestDb, RequestDbDep, organization_transaction
from app.ingestion.reader import ReadError
from app.schemas.attachments import AttachmentLevel
from app.schemas.audit import AuditDetailValue
from app.schemas.documents import MediaType
from app.schemas.photos import PhotoOffer, PhotoTable
from app.services import attachments, model_gateway
from app.services.attachments import AttachmentUpload
from app.services.immediate_reading import ImmediateReading
from app.services.model_gateway import ModelRefusal, RunResult
from app.services.spending import MICROS_PER_DOLLAR, SpendingRefused
from app.services.storage import OriginalStore

router = APIRouter(prefix="/photo-readings", tags=["photo-readings"])

MayAttach = Annotated[OrgContext, require("attachments:add")]
PHOTOS: Final[frozenset[MediaType]] = frozenset({"jpeg", "png"})


async def _model(
    db: RequestDb, clock: Clock, request: Request, level: AttachmentLevel
) -> ModelEntry:
    decided = await ranked_model(
        db, request, reader.NAME, "balanced", confidential=level == "confidential"
    )
    if isinstance(decided, ModelRefusal):
        refusal = model_refused(decided)
        await db.record_denial(
            refusal,
            action="agent.run",
            now=clock.now(),
            target_type="agent",
            target_id=reader.NAME,
            details={"model_id": decided.model_id, "reason": refusal.code},
        )
    return bounded(decided.entry, reader.MOST_OUTPUT)


@router.get("/offer", name="offer_photo_reading", response_model=PhotoOffer)
async def offer_photo_reading(
    level: AttachmentLevel, ctx: MayAttach, db: RequestDbDep, clock: ClockDep, request: Request
) -> PhotoOffer:
    """No model is called."""
    entry = await _model(db, clock, request, level)
    return PhotoOffer(
        model=model_ref(entry), max_cost_usd=reader.most_micros(entry) / MICROS_PER_DOLLAR
    )


@router.post("", name="read_photo", response_model=PhotoTable)
async def read_photo(
    ctx: MayAttach,
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
    request: Request,
) -> PhotoTable:
    upload = attachments.read_headers(request.headers, settings)
    if upload.file.media_type not in PHOTOS:
        raise ApiError(422, "photo_expected", "Send a JPEG or PNG photo.")
    entry = await _model(db, clock, request, upload.level)
    await db.release()  # nothing is held while the body arrives, nor during the call
    photo = await _reduced(request, upload, store, settings)
    table = await _read(request, ctx, clock, entry, photo)
    if table is None:
        raise ApiError(422, "photo_without_table", "No table could be read on this photo.")
    return table


async def _reduced(
    request: Request, upload: AttachmentUpload, store: OriginalStore, settings: Settings
) -> bytes:
    """What the model is shown; the photo itself is removed, whatever happens."""
    reading: ImmediateReading = request.app.state.immediate_reading
    path: Path | None = None
    try:
        staged = await attachments.receive_checked(request.stream(), upload, store, settings)
        path = staged.path
        with store.previews_dir() as out_dir:
            return await reading.photo(path, upload.file.media_type, out_dir)
    except ReadError as error:
        raise attachments.not_read(error) from None
    finally:
        if path is not None:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(partial(path.unlink, missing_ok=True))


async def _read(
    request: Request, ctx: OrgContext, clock: Clock, entry: ModelEntry, photo: bytes
) -> PhotoTable | None:
    state, account = request.app.state, run_account(request.app.state, ctx)
    result: RunResult = "interrupted"  # unless told otherwise, the client went away
    category = None
    more: dict[str, AuditDetailValue] = {}
    try:
        table: PhotoTable | None = await state.registry.get(reader.NAME, entry, account).read(photo)
        result = "completed"
        return table
    except SpendingRefused as refused:
        result = "stopped"
        more = model_gateway.spending_stop_details(refused.limit)
        raise spending_limit_reached(
            spending_refusal(refused, free_model_available=False)
        ) from None
    except Exception as exc:
        category = report_failure(ctx, RunAgent(reader.NAME), "invoke", entry, exc)
        result = "agent_error" if category is None else "provider_error"
        if category is None:
            raise ApiError(500, "agent_error", AGENT_ERROR_MESSAGE) from None
        raise ApiError(503, "model_unavailable", MODEL_UNAVAILABLE_MESSAGE) from None
    finally:
        details = model_gateway.run_details(entry, "invoke", result, category)
        async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
            await model_gateway.journal_run(
                tx,
                agent=reader.NAME,
                result=result,
                details=details | {"cost_micros": account.spent_micros} | more,
                now=clock.now(),
            )
