"""What the journal says of a batch of emails that is over (spec 041, plan P13; FR-22): numbers and
a closed reason, never an address, a subject nor a text."""

from collections.abc import Sequence

from app.schemas.audit import AuditDetailValue


def details_of(
    states: Sequence[str], set_aside: int, reason: str | None, *, by_rule: bool = False
) -> dict[str, AuditDetailValue]:
    counts: dict[str, AuditDetailValue] = {
        state: sum(one == state for one in states)
        for state in ("sent", "refused", "uncertain", "not_sent", "removed")
    }
    details = {"prepared": len(states), "set_aside": set_aside, **counts, "reason": reason}
    return details | {"by_rule": True} if by_rule else details
