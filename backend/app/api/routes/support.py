"""The support access (spec 031).

The organization (`X-Organization-Id`):
GET  /organization/support                              -> the open accesses (`support:read`)
GET  /organization/support/requests                     -> the code and the last requests
PUT  /organization/support/code                         -> replace the code
POST /organization/support/requests/{id}/accept|refuse|stop           (all `support:manage`)

The operator, a member of none (`support:operate`: a setting of the platform):
GET, POST /support/requests                  -> one's requests, a new one
GET  /support/requests/{id}/sheet/{part}     -> one part of the sheet

On a platform without operators, none of them exists (FR-1).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.dependencies import ClockDep, SettingsDep
from app.auth.dependencies import Principal
from app.core.authz import OrgContext, require, require_operator
from app.db.context import RequestDbDep
from app.schemas.support import (
    OpenSupportAccesses,
    Sheet,
    SheetPart,
    SupportAsk,
    SupportCode,
    SupportRequest,
    SupportRequests,
)
from app.services import support

router = APIRouter(tags=["support"])


def _operators(settings: SettingsDep) -> frozenset[str]:
    """The designated accounts, read at each request (FR-8)."""
    if not settings.support_operators:
        raise HTTPException(404)
    return settings.support_operators


OperatorsDep = Annotated[frozenset[str], Depends(_operators)]
Owner = Annotated[OrgContext, require("support:manage")]
Operator = Annotated[Principal, require_operator()]


@router.get("/organization/support", name="list_open_support", response_model=OpenSupportAccesses)
async def list_open_support(
    _: Annotated[OrgContext, require("support:read")],
    operators: OperatorsDep,
    db: RequestDbDep,
    clock: ClockDep,
) -> OpenSupportAccesses:
    return OpenSupportAccesses(
        open=await support.open_accesses(db, now=clock.now(), operators=operators)
    )


@router.get(
    "/organization/support/requests",
    name="list_received_support_requests",
    response_model=SupportRequests,
)
async def list_received_support_requests(
    _: Owner, operators: OperatorsDep, db: RequestDbDep, clock: ClockDep
) -> SupportRequests:
    now = clock.now()
    return SupportRequests(
        code=await support.code(db, now=now),
        requests=await support.received(db, now=now, operators=operators),
    )


@router.put("/organization/support/code", name="replace_support_code", response_model=SupportCode)
async def replace_support_code(
    _: Owner, __: OperatorsDep, db: RequestDbDep, clock: ClockDep
) -> SupportCode:
    return SupportCode(code=await support.replace_code(db, now=clock.now()))


@router.post(
    "/organization/support/requests/{request_id}/accept",
    name="accept_support_request",
    status_code=204,
    response_class=Response,
)
async def accept_support_request(
    request_id: UUID, _: Owner, operators: OperatorsDep, db: RequestDbDep, clock: ClockDep
) -> Response:
    await support.answer_request(db, request_id, "accept", now=clock.now(), operators=operators)
    return Response(status_code=204)


@router.post(
    "/organization/support/requests/{request_id}/refuse",
    name="refuse_support_request",
    status_code=204,
    response_class=Response,
)
async def refuse_support_request(
    request_id: UUID, _: Owner, operators: OperatorsDep, db: RequestDbDep, clock: ClockDep
) -> Response:
    await support.answer_request(db, request_id, "refuse", now=clock.now(), operators=operators)
    return Response(status_code=204)


@router.post(
    "/organization/support/requests/{request_id}/stop",
    name="stop_support_access",
    status_code=204,
    response_class=Response,
)
async def stop_support_access(
    request_id: UUID, _: Owner, operators: OperatorsDep, db: RequestDbDep, clock: ClockDep
) -> Response:
    await support.answer_request(db, request_id, "stop", now=clock.now(), operators=operators)
    return Response(status_code=204)


@router.get(
    "/support/requests", name="list_my_support_requests", response_model=list[SupportRequest]
)
async def list_my_support_requests(
    _: Operator, db: RequestDbDep, clock: ClockDep
) -> list[SupportRequest]:
    return await support.mine(db, now=clock.now())


@router.post("/support/requests", name="ask_for_support", status_code=202, response_class=Response)
async def ask_for_support(
    body: SupportAsk, operator: Operator, db: RequestDbDep, clock: ClockDep
) -> Response:
    await support.ask(db, body, email=operator.email_normalized, now=clock.now())
    return Response(status_code=202)


@router.get(
    "/support/requests/{request_id}/sheet/{part}",
    name="read_support_sheet",
    response_model=Sheet,
)
async def read_support_sheet(
    request_id: UUID, part: SheetPart, _: Operator, db: RequestDbDep, clock: ClockDep
) -> Sheet:
    return await support.sheet(db, request_id, part, now=clock.now())
