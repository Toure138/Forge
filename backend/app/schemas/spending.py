"""Monthly spending limits: API contract (spec 013, plan « Contrat API »).

Amounts are dollars, computed by Forge from the prices of its catalogue: the provider's invoice is
authoritative (FR-19). Nothing here names a conversation, a question, an agent, a base nor a
document (FR-18). `SpendingRefusal` goes with every refusal and stop: it never carries an amount of
the organization nor of the platform (FR-17, FR-20).
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import Role

# In the order in which they are checked, hence named.
SpendingLimit = Literal["person", "organization", "platform"]


def _whole_cents(value: float) -> float:
    exponent = Decimal(str(value)).as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2:
        raise ValueError("two decimals at most")
    return value


# An amount received: a JSON number, from 0 (free models only). The operator's cap is a setting: the
# route checks it (422 `limit_above_platform_cap`).
LimitAmount = Annotated[
    float, Field(ge=0, strict=True, allow_inf_nan=False), AfterValidator(_whole_cents)
]


class SpendingRefusal(BaseModel):
    """`spending` of a refusal `spending_limit_reached` (`ErrorBody`), and of the `notice` or
    `error` event of a run stopped on its way (FR-11)."""

    limit: SpendingLimit  # the first one reached
    renews_on: date  # the first day of the next month, in Paris time
    # A model of the platform is permitted for this agent and these bases.
    free_model_available: bool
    # The approval of an analysis only: what it can still cost at most, all set aside at once, and
    # what is left to the person.
    needed_usd: float | None = Field(default=None, ge=0)
    available_usd: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _only_their_own_amount(self) -> Self:
        if self.available_usd is not None and self.limit != "person":
            raise ValueError("available_usd is only told for the limit of the person")
        return self


class MySpending(BaseModel):
    """My account of the month, in the active organization; nothing about the organization."""

    spent_usd: float
    reserved_usd: float  # set aside for what is running
    limit_usd: float
    remaining_usd: float
    renews_on: date


class SpendingLimits(BaseModel):
    """The three monthly limits of an organization (FR-1), and the body that replaces them. Owners
    and Admins follow the one of a Member."""

    model_config = ConfigDict(extra="forbid")

    organization_limit_usd: LimitAmount
    member_limit_usd: LimitAmount
    guest_limit_usd: LimitAmount


class MemberLimitUpdate(BaseModel):
    """The particular limit of a person (FR-4); null removes it. Required: an empty body is a
    mistake, not a removal."""

    model_config = ConfigDict(extra="forbid")

    limit_usd: LimitAmount | None


class PersonLimit(BaseModel):
    """The limit that applies to a person: their particular one, or the one of their role."""

    limit_usd: float
    particular: bool


class PersonSpending(BaseModel):
    user_id: UUID
    name: str
    role: Role
    spent_usd: float  # what is set aside included
    limit: PersonLimit | None  # the current month only


class MonthSpending(BaseModel):
    """`total_usd` is the sum of `people` and `departed_usd`."""

    month: date  # its first day
    total_usd: float
    people: list[PersonSpending]
    departed_usd: float  # the people who left, together


class SpendingOverview(BaseModel):
    """What Owners and Admins see (FR-18)."""

    limits: SpendingLimits
    organization_cap_usd: float  # set by the operator: no limit goes beyond
    current: MonthSpending
    previous: MonthSpending
