"""Monthly spending of the active organization (`X-Organization-Id`; spec 013).

GET /organization/spending/me  -> my account of the month, nothing else (`spending:read_own`)
GET /organization/spending     -> limits, total, each person, two months (`spending:manage`)
GET /organization/usage        -> the month by mode and by models, totals only (`spending:manage`;
                                  spec 038)
PUT /organization/spending/limits -> the three limits of the organization (`spending:manage`)
PUT /organization/members/{user_id}/spending-limit -> the one of a person (`spending:manage`)

Amounts are dollars, computed by Forge (FR-19); the database holds millionths of a dollar.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response

from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.core.authz import OrgContext, require
from app.core.clock import Clock
from app.core.config import Settings
from app.db.context import RequestDb, RequestDbDep
from app.schemas.spending import (
    MemberLimitUpdate,
    MonthSpending,
    MySpending,
    PersonLimit,
    PersonSpending,
    SpendingLimits,
    SpendingOverview,
)
from app.schemas.usage import OrganizationUsage
from app.services import memberships, spending, usage
from app.services.spending import Caps, OrganizationLimits, to_dollars, to_micros

router = APIRouter(prefix="/organization", tags=["spending"])


def _month(use: spending.MonthUse, *, limits: bool) -> MonthSpending:
    return MonthSpending(
        month=use.month,
        total_usd=to_dollars(use.total_micros),
        people=[
            PersonSpending(
                user_id=person.user_id,
                name=person.name,
                role=person.role.value,
                spent_usd=to_dollars(person.used_micros),
                limit=(
                    PersonLimit(
                        limit_usd=to_dollars(person.limit_micros), particular=person.particular
                    )
                    if limits
                    else None
                ),
            )
            for person in use.people
        ],
        departed_usd=to_dollars(use.departed_micros),
    )


async def _overview(db: RequestDb, settings: Settings, clock: Clock) -> SpendingOverview:
    caps = Caps.from_settings(settings)
    seen = await spending.overview(db, caps=caps, now=clock.now())
    return SpendingOverview(
        limits=SpendingLimits(
            organization_limit_usd=to_dollars(seen.limits.organization_micros),
            member_limit_usd=to_dollars(seen.limits.member_micros),
            guest_limit_usd=to_dollars(seen.limits.guest_micros),
        ),
        organization_cap_usd=to_dollars(caps.organization_micros),
        current=_month(seen.current, limits=True),
        previous=_month(seen.previous, limits=False),
    )


@router.get("/spending/me", name="get_my_spending", response_model=MySpending)
async def get_my_spending(
    _: Annotated[OrgContext, require("spending:read_own")],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> MySpending:
    account = await spending.my_account(db, caps=Caps.from_settings(settings), now=clock.now())
    return MySpending(
        spent_usd=to_dollars(account.spent_micros),
        reserved_usd=to_dollars(account.reserved_micros),
        limit_usd=to_dollars(account.limit_micros),
        remaining_usd=to_dollars(account.remaining_micros),
        renews_on=account.renews_on,
    )


@router.get("/spending", name="get_spending", response_model=SpendingOverview)
async def get_spending(
    _: Annotated[OrgContext, require("spending:manage")],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> SpendingOverview:
    return await _overview(db, settings, clock)


@router.get("/usage", name="get_usage", response_model=OrganizationUsage)
async def get_usage(
    _: Annotated[OrgContext, require("spending:manage")],
    db: RequestDbDep,
    catalog: CatalogDep,
    clock: ClockDep,
) -> OrganizationUsage:
    return await usage.of_month(db, catalog, clock.now())


@router.put("/spending/limits", name="update_spending_limits", response_model=SpendingOverview)
async def update_spending_limits(
    body: SpendingLimits,
    _: Annotated[OrgContext, require("spending:manage")],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> SpendingOverview:
    """FR-2, FR-5: from 0 to the operator's cap, otherwise 422 `limit_above_platform_cap` and
    nothing changes. What is running is not stopped."""
    limits = OrganizationLimits(
        organization_micros=to_micros(body.organization_limit_usd),
        member_micros=to_micros(body.member_limit_usd),
        guest_micros=to_micros(body.guest_limit_usd),
    )
    await spending.set_limits(db, limits, caps=Caps.from_settings(settings), now=clock.now())
    return await _overview(db, settings, clock)


@router.put(
    "/members/{user_id}/spending-limit",
    name="update_member_spending_limit",
    status_code=204,
    response_class=Response,
)
async def update_member_spending_limit(
    user_id: UUID,
    body: MemberLimitUpdate,
    _: Annotated[OrgContext, require("spending:manage")],
    db: RequestDbDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    """FR-4: null takes the particular limit away. 404 for anyone who is not a member of the
    organization, 422 `limit_above_platform_cap` above the operator's cap."""
    await memberships.set_spending_limit(
        db,
        user_id=user_id,
        limit_micros=None if body.limit_usd is None else to_micros(body.limit_usd),
        caps=Caps.from_settings(settings),
        now=clock.now(),
    )
    return Response(status_code=204)
