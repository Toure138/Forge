"""The support access (spec 031, ADR-0028).

An operator asks, by the code that an Owner gave them; an Owner accepts; the operator then reads a
sheet without any content, until the end. The side of the organization works on its rows as every
other service does. The side of the operator, who belongs to no organization, goes through three
functions of Postgres: they find the organization by its code, check the agreement at each part
and write the organization's log. Nothing here can answer more than they do.

A row is ended by a decision, or by the worker (`app/ingestion/support_end.py`) once its time is
over. In between, `_state` tells what it is NOW: a request past its date, or of an operator who is
not designated any more, is over whatever its row says (FR-8).
"""

import hashlib
import re
import secrets
from collections.abc import Mapping, Set
from datetime import datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.core.errors import ApiError
from app.core.security_log import security_event
from app.db import tables
from app.db.context import RequestDb
from app.schemas.audit import AuditDetailValue
from app.schemas.support import (
    OpenSupportAccess,
    ReceivedSupportRequest,
    Sheet,
    SheetPart,
    SupportAsk,
    SupportEndReason,
    SupportRequest,
    SupportStatus,
)
from app.services import audit

LISTED: Final = 50  # FR-14
# Crockford's alphabet: no letter that reads as a digit. 26 characters are 130 random bits.
_ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE_LENGTH: Final = 26
_READ_AS: Final = str.maketrans({"O": "0", "I": "1", "L": "1", "-": None, " ": None})

_REQUEST: Final = text(
    "SELECT app_request_support(:id, :code, :code_hash, :email, :reason, :hours, :now)"
)
_MINE: Final = text("SELECT * FROM app_my_support_requests()")
_SHEET: Final = text("SELECT outcome, sheet FROM app_read_support_sheet(:id, :part, :now)")
_SHEETS: Final[TypeAdapter[Sheet]] = TypeAdapter(Sheet)

_r = tables.support_requests
_c = tables.support_codes


def _organization(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("the support needs the active organization (set_organization)")
    return db.organization_id


def _state(
    row: Any, *, now: datetime, operators: Set[str] | None = None
) -> tuple[SupportStatus, SupportEndReason | None]:
    if row.status in ("pending", "open"):
        if row.expires_at <= now:
            return "ended", "unanswered" if row.status == "pending" else "expired"
        if operators is not None and row.operator_email not in operators:
            return "ended", "operator_removed"
    return row.status, row.end_reason


# --- the organization ---


async def code(db: RequestDb, *, now: datetime) -> str:
    """The code of the organization, made at the first reading by an Owner."""
    organization_id = _organization(db)
    statement = select(_c.c.code).where(_c.c.organization_id == organization_id)
    found: str | None = (await db.connection.execute(statement)).scalar_one_or_none()
    if found is not None:
        return found
    await db.connection.execute(
        insert(_c)
        .values(organization_id=organization_id, code=_new_code(), created_at=now)
        .on_conflict_do_nothing(index_elements=[_c.c.organization_id])
    )
    made: str = (await db.connection.execute(statement)).scalar_one()
    return made


async def replace_code(db: RequestDb, *, now: datetime) -> str:
    """A new code: the old one leads nowhere from now on (FR-5)."""
    organization_id = _organization(db)
    new = _new_code()
    await db.connection.execute(
        insert(_c)
        .values(organization_id=organization_id, code=new, created_at=now)
        .on_conflict_do_update(
            index_elements=[_c.c.organization_id], set_={"code": new, "created_at": now}
        )
    )
    await _record(db, "support.code_replaced", now=now)
    return new


def _new_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))


async def received(
    db: RequestDb, *, now: datetime, operators: Set[str]
) -> list[ReceivedSupportRequest]:
    statement = (
        select(_r)
        .where(_r.c.organization_id == _organization(db))
        .order_by(_r.c.created_at.desc(), _r.c.id)
        .limit(LISTED)
    )
    requests = []
    for row in (await db.connection.execute(statement)).all():
        status, end_reason = _state(row, now=now, operators=operators)
        requests.append(
            ReceivedSupportRequest(
                id=row.id,
                reason=row.reason,
                hours=row.hours,
                status=status,
                created_at=row.created_at,
                expires_at=row.expires_at,
                end_reason=end_reason,
                operator_email=row.operator_email,
                decided_at=row.decided_at,
                ended_at=row.ended_at or (row.expires_at if row.expires_at <= now else None),
            )
        )
    return requests


async def open_accesses(
    db: RequestDb, *, now: datetime, operators: Set[str]
) -> list[OpenSupportAccess]:
    """What the banner of the organization tells (FR-8)."""
    statement = (
        select(_r.c.id, _r.c.expires_at)
        .where(
            _r.c.organization_id == _organization(db),
            _r.c.status == "open",
            _r.c.expires_at > now,
            _r.c.operator_email.in_(sorted(operators)),
        )
        .order_by(_r.c.expires_at.desc(), _r.c.id)
    )
    rows = (await db.connection.execute(statement)).all()
    return [OpenSupportAccess(id=row.id, expires_at=row.expires_at) for row in rows]


Decision = Literal["accept", "refuse", "stop"]


async def answer_request(
    db: RequestDb, request_id: UUID, decision: Decision, *, now: datetime, operators: Set[str]
) -> None:
    """Accept or refuse what waits, stop what is open; 409 when somebody, or time, was faster. The
    duration starts now (FR-7)."""
    statement = (
        select(_r)
        .where(_r.c.id == request_id, _r.c.organization_id == _organization(db))
        .with_for_update()
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise request_not_found()
    status, _ = _state(row, now=now, operators=operators)
    if status != ("open" if decision == "stop" else "pending"):
        raise ApiError(409, "support_request_closed", "This request does not wait any more.")
    decided = {"decided_at": now, "decided_by": db.user_id}
    values: dict[Decision, dict[str, Any]] = {
        "accept": {"status": "open", "expires_at": now + timedelta(hours=row.hours), **decided},
        "refuse": {"status": "refused", **decided},
        "stop": {
            "status": "ended",
            "ended_at": now,
            "ended_by": db.user_id,
            "end_reason": "stopped",
        },
    }
    await db.connection.execute(update(_r).where(_r.c.id == row.id).values(values[decision]))
    operator = {"user_id": str(row.operator_user_id)}
    if decision == "accept":
        await _record(db, "support.accepted", now=now, details=operator | {"hours": row.hours})
    elif decision == "refuse":
        await _record(db, "support.refused", now=now, details=operator)
    else:
        await _record(db, "support.stopped", now=now, details=operator)


async def end_all(db: RequestDb, *, now: datetime) -> None:
    """The deletion of the organization is asked: nothing stays open, and taking it back reopens
    nothing (FR-15)."""
    await _end(db, "organization_suspended", now=now)


async def end_for_member(db: RequestDb, *, now: datetime) -> None:
    """The current user has just become a member (FR-6)."""
    await _end(db, "became_member", now=now, operator=db.user_id)


async def _end(
    db: RequestDb, reason: SupportEndReason, *, now: datetime, operator: UUID | None = None
) -> None:
    statement = (
        update(_r)
        .where(
            _r.c.organization_id == _organization(db),
            _r.c.status.in_(("pending", "open")),
            _r.c.expires_at > now,  # the others ended before: the worker tells it
        )
        .values(status="ended", ended_at=now, end_reason=reason)
        .returning(_r.c.operator_user_id, _r.c.decided_at)
    )
    if operator is not None:
        statement = statement.where(_r.c.operator_user_id == operator)
    for row in (await db.connection.execute(statement)).all():
        if row.decided_at is not None:  # nothing was opened otherwise
            await _record(
                db,
                "support.ended",
                now=now,
                details={"reason": reason, "user_id": str(row.operator_user_id)},
                without_author=True,
            )


async def _record(
    db: RequestDb,
    action: Literal[
        "support.code_replaced",
        "support.accepted",
        "support.refused",
        "support.stopped",
        "support.ended",
    ],
    *,
    now: datetime,
    details: Mapping[str, AuditDetailValue] | None = None,
    without_author: bool = False,
) -> None:
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(_organization(db)),
        details=details,
        without_author=without_author,
    )


def request_not_found() -> ApiError:
    return ApiError(404, "support_request_not_found", "Support request not found.")


# --- the operator ---


async def ask(db: RequestDb, body: SupportAsk, *, email: str, now: datetime) -> None:
    """Ask for an access. The answer is the same whether the code leads somewhere or not (FR-4);
    only the technical log tells, without the code."""
    typed = body.code.upper().translate(_READ_AS)
    outcome: str = (
        await db.connection.execute(
            _REQUEST,
            {
                "id": uuid4(),
                "code": typed if re.fullmatch(r"[0-9A-Z]{26}", typed) else "",
                "code_hash": hashlib.sha256(typed.encode("utf-8")).hexdigest(),
                "email": email,
                "reason": body.reason,
                "hours": body.hours,
                "now": now,
            },
        )
    ).scalar_one()
    if outcome == "too_many":
        raise ApiError(429, "too_many_support_requests", "Too many requests in an hour.")
    if outcome == "already_open":
        raise ApiError(409, "support_request_open", "A request with this code is still open.")
    if outcome == "unknown":
        security_event("support_code_unknown", user_id=db.user_id)


async def mine(db: RequestDb, *, now: datetime) -> list[SupportRequest]:
    requests = []
    for row in (await db.connection.execute(_MINE)).all():
        status, end_reason = _state(row, now=now)
        requests.append(
            SupportRequest(
                id=row.id,
                reason=row.reason,
                hours=row.hours,
                status=status,
                created_at=row.created_at,
                expires_at=row.expires_at,
                end_reason=end_reason,
            )
        )
    return requests


async def sheet(db: RequestDb, request_id: UUID, part: SheetPart, *, now: datetime) -> Sheet:
    """One part of the sheet, told to the organization's log. 404 for whatever was never accepted
    for this person, 410 once it is over."""
    row = (await db.connection.execute(_SHEET, {"id": request_id, "part": part, "now": now})).one()
    if row.outcome == "ended":
        raise ApiError(410, "support_access_ended", "This access is over.")
    if row.outcome != "read":
        raise request_not_found()
    return _SHEETS.validate_python({"part": part, **row.sheet})
