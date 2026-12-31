"""The batches of emails that nobody follows any more (spec 041, plan P11; FR-12, FR-21): those that
were not confirmed in 24 hours, those that were leaving and gave no news for ten minutes, and the
traces of the emails sent more than seven days ago. And the rules whose time is over (spec 045,
FR-10), with what the ones that somebody else ended still say.

`forge_worker` reads none of them: `app_expire_email_batch` ends the oldest one of any organization,
erases its content without reading it, and tells only what the journal keeps. One batch per
transaction, with its entry in the journal of its organization: both, or neither. Same passes as
the runs of the workflows (`workflow_expiry`), and same `skip`.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.context import request_transaction
from app.schemas.audit import AuditDetailValue
from app.services import audit
from app.services.email_journal import details_of

_EXPIRE: Final = text("SELECT * FROM app_expire_email_batch(:now, :skip)")
_EXPIRE_RULE: Final = text("SELECT * FROM app_expire_email_rule(:now, :skip)")


async def expire_rule(engine: AsyncEngine, *, now: datetime, skip: int = 0) -> UUID | None:
    """The same for one rule, that ends at its date."""
    async with request_transaction(engine) as db:
        row = (await db.connection.execute(_EXPIRE_RULE, {"now": now, "skip": skip})).one_or_none()
        if row is None:
            return None
        organization_id: UUID = row.organization_id
        await db.set_organization(organization_id)
        await audit.record_without_id(
            db,
            action="mail.rule_ended",
            outcome="success",
            now=now,
            target_type="agent",
            target_id="mission",
            details={
                "user_id": str(row.user_id),
                "rule_id": str(row.rule_id),
                "reason": "date",
            },
        )
        return organization_id


async def expire_one(engine: AsyncEngine, *, now: datetime, skip: int = 0) -> UUID | None:
    """End one batch whose time is over, after the `skip` first ones, which just failed; its
    organization, or None when there is none left."""
    async with request_transaction(engine) as db:
        row = (await db.connection.execute(_EXPIRE, {"now": now, "skip": skip})).one_or_none()
        if row is None:
            return None
        organization_id: UUID = row.organization_id
        await db.set_organization(organization_id)
        # No actor: the entry says whose batch it was, as the runs that nobody ended.
        details: dict[str, AuditDetailValue] = {
            "user_id": str(row.user_id),
            **details_of(row.states, row.set_aside, row.reason or row.status),
        }
        await audit.record_without_id(
            db,
            action="mail.batch_ended",
            outcome="success",
            now=now,
            target_type="agent",
            target_id="mission",
            details=details,
        )
        return organization_id
