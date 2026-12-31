"""Databases of the organization (spec 052, plan P2; ADR-0041).

`attachments:add` to use one, since its end is a file in a discussion; then what an administrator
opened, and to whom. `data_sources:manage` to connect one. Never a query written by somebody.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.data_sources import (
    DataConnection,
    DataPreview,
    DataRequest,
    DataSourceAdmin,
    DataSourceInput,
    DataSources,
    DataSourcesAdmin,
    DataSourceUpdate,
    FoundTables,
    OpenedTables,
)
from app.services.data_sources import DataSourceService

router = APIRouter(prefix="/data-sources", tags=["data sources"])

MayAttach = Annotated[OrgContext, require("attachments:add")]
Manages = Annotated[OrgContext, require("data_sources:manage")]


def _service(request: Request) -> DataSourceService:
    service: DataSourceService = request.app.state.data_sources
    return service


DataSourcesDep = Annotated[DataSourceService, Depends(_service)]


@router.get("", name="list_data_sources", response_model=DataSources)
async def list_data_sources(
    ctx: MayAttach, db: RequestDbDep, service: DataSourcesDep
) -> DataSources:
    return await service.list_mine(db, ctx)


@router.get("/manage", name="list_data_sources_admin", response_model=DataSourcesAdmin)
async def list_data_sources_admin(
    _: Manages, db: RequestDbDep, service: DataSourcesDep
) -> DataSourcesAdmin:
    return await service.list_admin(db)


@router.post("", name="create_data_source", response_model=DataSourceAdmin, status_code=201)
async def create_data_source(
    body: DataSourceInput, ctx: Manages, db: RequestDbDep, service: DataSourcesDep
) -> DataSourceAdmin:
    return await service.create(db, ctx, body)


@router.patch("/{source_id}", name="update_data_source", response_model=DataSourceAdmin)
async def update_data_source(
    source_id: UUID, body: DataSourceUpdate, ctx: Manages, db: RequestDbDep, service: DataSourcesDep
) -> DataSourceAdmin:
    return await service.update(db, ctx, source_id, body)


@router.put("/{source_id}/connection", name="reconnect_data_source", response_model=DataSourceAdmin)
async def reconnect_data_source(
    source_id: UUID, body: DataConnection, ctx: Manages, db: RequestDbDep, service: DataSourcesDep
) -> DataSourceAdmin:
    return await service.connect(db, ctx, source_id, body)


@router.delete("/{source_id}", name="delete_data_source", status_code=204)
async def delete_data_source(
    source_id: UUID, ctx: Manages, db: RequestDbDep, service: DataSourcesDep
) -> Response:
    await service.delete(db, ctx, source_id)
    return Response(status_code=204)


@router.get("/{source_id}/tables", name="find_data_tables", response_model=FoundTables)
async def find_data_tables(
    source_id: UUID, ctx: Manages, db: RequestDbDep, service: DataSourcesDep
) -> FoundTables:
    return await service.found(db, ctx, source_id)


@router.put("/{source_id}/tables", name="open_data_tables", response_model=DataSourceAdmin)
async def open_data_tables(
    source_id: UUID, body: OpenedTables, ctx: Manages, db: RequestDbDep, service: DataSourcesDep
) -> DataSourceAdmin:
    return await service.open_tables(db, ctx, source_id, body)


@router.post("/{source_id}/preview", name="preview_data", response_model=DataPreview)
async def preview_data(
    source_id: UUID, body: DataRequest, ctx: MayAttach, db: RequestDbDep, service: DataSourcesDep
) -> DataPreview:
    return await service.preview(db, ctx, source_id, body)
