"""Organization audit log (plan, « Journalisation »; FR-38, FR-40, FR-41).

`record` (and `record_each`, for many entries at once, and `record_without_id`, for `forge_worker`,
which may INSERT but not SELECT) is the ONLY way the application writes to `audit_events` (the
table is append-only for `forge_app`: SELECT and INSERT only; `test_no_route_mutates_audit` checks
the code). `list_events` reads it, a page at a time. The entry belongs to the active organization
of the request and its actor is the current user; both come from the `RequestDb` context, never
from the caller, who may only say that an entry has no author.

`details` is a flat mapping of scalars (roles, permission names, organization names): a structured
value (a token payload, a cookie jar...) cannot be written by construction (FR-41).

Reading names the author of each entry and, since spec 004 T087, the person it is about (its
`subject`: `details["user_id"]`, else the target of a `member` entry), from `users`. A subject is
named only if they are a member of the organization or an author of its log: the people its
members list and its authors' names already show, never anyone else (an id from elsewhere keeps
its id alone).
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, get_args
from uuid import UUID

from sqlalchemy import BigInteger, case, cast, exists, func, insert, or_, select

from app.db import tables
from app.schemas.audit import AuditAction, AuditDetailValue, AuditOutcome, AuditTargetType

if TYPE_CHECKING:
    from app.db.context import RequestDb

AUDIT_ACTIONS: Final = frozenset(get_args(AuditAction))
AUDIT_OUTCOMES: Final = frozenset(get_args(AuditOutcome))
AUDIT_TARGET_TYPES: Final = frozenset(get_args(AuditTargetType))
# What Drive did for a question (spec 006, FR-57), kept in the usage entries for the operator of the
# platform only: no reader of the organization's log ever gets it, since it would tell who
# connected their Drive (FR-54), or that documents were left out (FR-42).
OPERATOR_ONLY_DETAILS: Final = frozenset(
    {
        "drive_passages",
        "drive_prefiltered",
        "drive_excluded_live",
        "drive_checks",
        "drive_checks_ms",
        "drive_connection",
    }
)


def check_details(details: Mapping[str, AuditDetailValue] | None) -> dict[str, AuditDetailValue]:
    """A copy of `details`, or TypeError unless every key is a str and every value a str, int,
    bool or None (no float, bytes, list or mapping)."""
    clean: dict[str, AuditDetailValue] = {}
    for key, value in (details or {}).items():
        if not isinstance(key, str):
            raise TypeError(f"audit details keys must be str, got {type(key).__name__}")
        if value is not None and type(value) not in (str, int, bool):
            raise TypeError(
                f"audit details values must be str, int, bool or None; {key!r} is "
                f"{type(value).__name__}"
            )
        clean[key] = value
    return clean


def _entry(
    db: "RequestDb",
    *,
    action: AuditAction,
    outcome: AuditOutcome,
    now: datetime,
    target_type: AuditTargetType | None,
    target_id: str | None,
    details: Mapping[str, AuditDetailValue] | None,
    without_author: bool = False,
) -> dict[str, object]:
    """The row of one entry of the active organization, every value checked."""
    if action not in AUDIT_ACTIONS:
        raise ValueError(f"unknown audit action {action!r}")
    if outcome not in AUDIT_OUTCOMES:
        raise ValueError(f"unknown audit outcome {outcome!r}")
    if target_type is not None and target_type not in AUDIT_TARGET_TYPES:
        raise ValueError(f"unknown audit target type {target_type!r}")
    if db.organization_id is None:
        raise RuntimeError("an audit entry needs an active organization (set_organization)")
    return {
        "organization_id": db.organization_id,
        "occurred_at": now,
        "actor_user_id": None if without_author else db.user_id,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "outcome": outcome,
        "details": check_details(details),
    }


async def record(
    db: "RequestDb",
    *,
    action: AuditAction,
    outcome: AuditOutcome,
    now: datetime,
    target_type: AuditTargetType | None = None,
    target_id: str | None = None,
    details: Mapping[str, AuditDetailValue] | None = None,
    without_author: bool = False,
) -> int:
    """Append an entry to the audit log of the request's active organization; returns its id.
    `without_author`: about someone who did not act, whoever is asking (spec 020, FR-12)."""
    row = _entry(
        db,
        action=action,
        outcome=outcome,
        now=now,
        target_type=target_type,
        target_id=target_id,
        details=details,
        without_author=without_author,
    )
    statement = insert(tables.audit_events).values(row).returning(tables.audit_events.c.id)
    event_id: int = (await db.connection.execute(statement)).scalar_one()
    return event_id


async def record_each(
    db: "RequestDb",
    *,
    action: AuditAction,
    outcome: AuditOutcome,
    now: datetime,
    target_type: AuditTargetType | None,
    target_id: str | None,
    details: Iterable[Mapping[str, AuditDetailValue]],
) -> None:
    """One entry per mapping of `details`, about the same target, in one round trip: an operation
    that deletes thousands of documents writes as many entries (spec 006, FR-56)."""
    rows = [
        _entry(
            db,
            action=action,
            outcome=outcome,
            now=now,
            target_type=target_type,
            target_id=target_id,
            details=one,
        )
        for one in details
    ]
    if rows:
        await db.connection.execute(insert(tables.audit_events).inline(), rows)


async def record_without_id(
    db: "RequestDb",
    *,
    action: AuditAction,
    outcome: AuditOutcome,
    now: datetime,
    target_type: AuditTargetType | None = None,
    target_id: str | None = None,
    details: Mapping[str, AuditDetailValue] | None = None,
) -> None:
    """`record` for the ingestion worker (spec 004, `document.rejected_dangerous`): `forge_worker`
    may INSERT into the log but not read it, and `RETURNING` needs SELECT. Its entries have no
    actor (`worker_transaction` sets no user). `inline()`: otherwise SQLAlchemy adds an implicit
    `RETURNING id` to fetch the identity key."""
    row = _entry(
        db,
        action=action,
        outcome=outcome,
        now=now,
        target_type=target_type,
        target_id=target_id,
        details=details,
    )
    await db.connection.execute(insert(tables.audit_events).inline().values(row))


@dataclass(frozen=True)
class AuditEntry:
    id: int
    occurred_at: datetime
    actor_user_id: UUID | None
    actor_name: str | None
    action: AuditAction
    target_type: AuditTargetType | None
    target_id: str | None
    outcome: AuditOutcome
    details: dict[str, AuditDetailValue]
    subject_user_id: UUID | None = None
    subject_name: str | None = None


def subject_of(
    target_type: str | None, target_id: str | None, details: Mapping[str, AuditDetailValue]
) -> UUID | None:
    """The person an entry is about: `details["user_id"]`, else the target of a `member` entry;
    None if there is none or if it is not an id."""
    raw = details.get("user_id")
    if raw is None and target_type == "member":
        raw = target_id
    if not isinstance(raw, str):
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


async def _subject_names(
    db: "RequestDb", organization_id: UUID, user_ids: set[UUID]
) -> dict[UUID, str]:
    """The names of `user_ids` that are members of the organization or authors of its log (both
    read under RLS, filtered on the organization as well); anyone else is left out."""
    if not user_ids:
        return {}
    u, m, a = tables.users, tables.memberships, tables.audit_events
    is_member = exists().where(m.c.organization_id == organization_id, m.c.user_id == u.c.id)
    is_author = exists().where(a.c.organization_id == organization_id, a.c.actor_user_id == u.c.id)
    statement = (
        select(u.c.id, u.c.name)
        .where(u.c.id.in_(sorted(user_ids)))
        .where(or_(is_member, is_author))
    )
    return {row.id: row.name for row in (await db.connection.execute(statement)).all()}


async def list_events(
    db: "RequestDb", *, limit: int, before_id: int | None = None
) -> tuple[list[AuditEntry], int | None]:
    """A page of the active organization's audit log, newest first: up to `limit` entries older
    than `before_id`, and the `before_id` of the next page (None on the last one). Without
    `OPERATOR_ONLY_DETAILS`."""
    if db.organization_id is None:
        raise RuntimeError("reading the audit log needs an active organization (set_organization)")
    a, u = tables.audit_events, tables.users
    statement = (
        select(
            a.c.id,
            a.c.occurred_at,
            a.c.actor_user_id,
            u.c.name.label("actor_name"),
            a.c.action,
            a.c.target_type,
            a.c.target_id,
            a.c.outcome,
            a.c.details,
        )
        .outerjoin(u, u.c.id == a.c.actor_user_id)
        .where(a.c.organization_id == db.organization_id)
        .order_by(a.c.id.desc())
        .limit(limit + 1)  # one more tells whether an older page exists
    )
    if before_id is not None:
        statement = statement.where(a.c.id < before_id)
    rows = (await db.connection.execute(statement)).all()
    page = rows[:limit]
    subjects = [subject_of(row.target_type, row.target_id, row.details) for row in page]
    names = await _subject_names(
        db, db.organization_id, {subject for subject in subjects if subject is not None}
    )
    entries = [
        AuditEntry(
            id=row.id,
            occurred_at=row.occurred_at,
            actor_user_id=row.actor_user_id,
            actor_name=row.actor_name,
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            outcome=row.outcome,
            details={k: v for k, v in row.details.items() if k not in OPERATOR_ONLY_DETAILS},
            subject_user_id=subject,
            subject_name=None if subject is None else names.get(subject),
        )
        for row, subject in zip(page, subjects, strict=True)
    ]
    next_before_id = entries[-1].id if len(rows) > limit else None
    return entries, next_before_id


# --- what the models did (spec 038, FR-15) ---


@dataclass(frozen=True)
class ModelUse:
    """`target`: the agent, « choice » for a mode that was chosen, « configured » for any other
    agent. `models`: their ids, joined as the entry holds them."""

    target: str
    models: str
    runs: int
    automatic: int
    micros: int


async def model_uses(db: "RequestDb", *, since: datetime, agents: Sequence[str]) -> list[ModelUse]:
    """The runs and the choices of a mode since `since`, in the active organization, by agent of
    `agents` and by models. Whatever their end, except what was refused: it called nothing. Neither
    a person nor a conversation is read."""
    a = tables.audit_events
    chose = a.c.action == "agent.mode_chosen"
    target = case(
        (or_(chose, a.c.target_id == "choice"), "choice"),
        (a.c.target_id.in_(agents), a.c.target_id),
        else_="configured",
    )
    detail: Callable[[str], Any] = lambda name: a.c.details[name].astext  # noqa: E731
    models = case(
        (chose, detail("facts_model_id")),
        else_=func.coalesce(detail("models"), detail("model_id")),
    )
    statement = (
        select(
            target.label("target"),
            models.label("models"),
            func.count().label("runs"),
            func.count().filter(detail("automatic") == "true").label("automatic"),
            func.sum(cast(detail("cost_micros"), BigInteger)).label("micros"),
        )
        .where(
            a.c.organization_id == db.organization_id,
            a.c.action.in_(("agent.run", "agent.mode_chosen")),
            a.c.outcome != "denied",
            a.c.occurred_at >= since,
            models.is_not(None),  # a mode that was chosen without any call
        )
        .group_by(target, models)
    )
    rows = (await db.connection.execute(statement)).all()
    return [
        ModelUse(row.target, row.models, row.runs, row.automatic, int(row.micros or 0))
        for row in rows
    ]


# --- the launches of a method (spec 039, FR-15) ---


@dataclass(frozen=True)
class MethodRuns:
    runs: int
    complete: int
    micros: int


async def my_method_runs(db: "RequestDb") -> dict[UUID, MethodRuns]:
    """The runs, by the current person alone, of the Missions launched from each method."""
    a = tables.audit_events
    method_id = a.c.details["method_id"].astext
    statement = (
        select(
            method_id.label("method_id"),
            func.count().label("runs"),
            func.count().filter(a.c.details["ending"].astext == "complete").label("complete"),
            func.sum(cast(a.c.details["cost_micros"].astext, BigInteger)).label("micros"),
        )
        .where(
            a.c.organization_id == db.organization_id,
            a.c.actor_user_id == db.user_id,
            a.c.details.has_key("method_id"),
            a.c.action == "agent.run",
            a.c.outcome != "denied",
        )
        .group_by(method_id)
    )
    return {
        UUID(row.method_id): MethodRuns(row.runs, row.complete, int(row.micros or 0))
        for row in (await db.connection.execute(statement)).all()
    }
