"""Public data of data.gouv.fr (spec 051, plan P2; ADR-0040).

`attachments:add` for all of it, since its end is a file in a discussion; a Guest has none. The
words are in the body of a request: an address is written in the access logs. No connection to the
database is held while the service answers.
"""

from typing import Annotated

from fastapi import APIRouter, Request

from app.api.dependencies import ClockDep, SettingsDep
from app.core.authz import OrgContext, require
from app.core.config import Settings
from app.db.context import RequestDbDep
from app.public_data.client import PublicData
from app.schemas.public_data import (
    DatasetId,
    FileId,
    PublicDatasets,
    PublicDataSetting,
    PublicDatasetView,
    PublicDataStatus,
    PublicPreview,
    PublicSearch,
)
from app.services import public_data

router = APIRouter(tags=["public data"])

MayAttach = Annotated[OrgContext, require("attachments:add")]
ManagesWeb = Annotated[OrgContext, require("web:manage")]


async def _source(
    request: Request, ctx: OrgContext, db: RequestDbDep, settings: Settings
) -> PublicData:
    public_data.require_enabled(ctx, settings)
    await db.release()
    source: PublicData = request.app.state.public_data
    return source


@router.get("/public-data/status", name="get_public_data_status", response_model=PublicDataStatus)
async def get_public_data_status(
    request: Request, ctx: MayAttach, db: RequestDbDep, settings: SettingsDep
) -> PublicDataStatus:
    source = await _source(request, ctx, db, settings)
    return PublicDataStatus(answers=await source.answers())


@router.post("/public-data/search", name="search_public_data", response_model=PublicDatasets)
async def search_public_data(
    body: PublicSearch, request: Request, ctx: MayAttach, db: RequestDbDep, settings: SettingsDep
) -> PublicDatasets:
    source = await _source(request, ctx, db, settings)
    with public_data.refusals():
        return public_data.results(await source.search(body.query, body.page), body.page)


@router.get(
    "/public-data/datasets/{dataset_id}",
    name="get_public_dataset",
    response_model=PublicDatasetView,
)
async def get_public_dataset(
    dataset_id: DatasetId,
    request: Request,
    ctx: MayAttach,
    db: RequestDbDep,
    settings: SettingsDep,
) -> PublicDatasetView:
    source = await _source(request, ctx, db, settings)
    with public_data.refusals():
        return public_data.view(*await source.dataset(dataset_id), settings)


@router.get(
    "/public-data/files/{file_id}/preview", name="preview_public_file", response_model=PublicPreview
)
async def preview_public_file(
    file_id: FileId, request: Request, ctx: MayAttach, db: RequestDbDep, settings: SettingsDep
) -> PublicPreview:
    source = await _source(request, ctx, db, settings)
    with public_data.refusals():
        return public_data.previewed(await source.preview(file_id))


@router.get(
    "/organization/public-data", name="get_public_data_setting", response_model=PublicDataSetting
)
async def get_public_data_setting(ctx: ManagesWeb) -> PublicDataSetting:
    return PublicDataSetting(enabled=ctx.public_data)


@router.put(
    "/organization/public-data", name="set_public_data_setting", response_model=PublicDataSetting
)
async def set_public_data_setting(
    body: PublicDataSetting, _: ManagesWeb, db: RequestDbDep, clock: ClockDep
) -> PublicDataSetting:
    await public_data.change(db, enabled=body.enabled, now=clock.now())
    return body
