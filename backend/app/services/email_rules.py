"""The rules by which the emails of a method leave without a click (spec 045; ADR-0035).

A rule is made by a person, for themselves, from emails that wait on their screen: `draft` gives
what it would start from, `trial` what it would send today, and `activate` the only way to make
one, once, after a recent sign-in. What it says is encrypted for its person; an administrator reads
its limits and its numbers, and can only end it.

`settle` decides, once a Mission gave its emails, which ones leave: everything is read again then,
in the transaction that records the result, on the rule locked. The rest waits for the click of the
person, as ever. `email_sending` reads the rule again before each email.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Row, and_, delete, func, insert, or_, select, update
from starlette.datastructures import State

from app.auth.people import Principal, SessionPrincipal
from app.core.authz import OrgContext
from app.core.email_seal import EmailSeal
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.outgoing.addresses import same
from app.outgoing.batch import Aside, Basis, Batch, Email, places_of, told_of
from app.outgoing.rule import (
    ApprovedRule,
    Judged,
    RuleContent,
    digest_of,
    is_unusual,
    judged,
    kind_of,
    rows_of,
    same_calculation,
    written,
)
from app.schemas.audit import AuditAction, AuditDetailValue
from app.schemas.email_rules import (
    MAX_RULE_SENDING,
    ActivateRule,
    EmailRule,
    EmailRules,
    EmailRuleStatus,
    EndedReason,
    OrganizationRule,
    OrganizationRules,
    RuleDraft,
    RuleEmail,
    RulePlace,
    RuleProblem,
    RuleSource,
    RuleTerms,
    RuleTrial,
)
from app.schemas.emails import (
    EmailBatchReason,
    EmailState,
    MailSendingSetting,
    NoEmails,
    RuleHold,
    SuspendedReason,
)
from app.schemas.missions import MissionPlan
from app.services import (
    audit,
    email_batches,
    knowledge_bases,
    mail_sending,
    missions,
    person_runs,
    workflows,
)
from app.services.drive_access import FileAccess
from app.services.email_batches import ABANDONED, DAY, Kept, refusal
from app.services.google_grants import GrantConnection

RECENT: Final = timedelta(minutes=10)  # since the person signed in (FR-3)
SHOWN: Final = timedelta(days=30)  # a rule that is over, in the list
MOST_CONTENT: Final = 190_000  # bytes, before the encryption

_r, _k = tables.email_rules, tables.email_rule_contents
_s, _w = tables.email_sendings, tables.workflows

RuleErrorCode = Literal[
    "rules_disabled",
    "rule_not_possible",
    "rule_too_early",
    "rule_changed",
    "recent_login_required",
]
_MESSAGES: Final[dict[RuleErrorCode, str]] = {
    "rules_disabled": "Sending emails by a rule is not allowed here.",
    "rule_not_possible": "No rule can be made of these emails.",
    "rule_too_early": "Two batches of this method must first be sent by hand, without incident.",
    "rule_changed": "What this rule would send changed: try it again.",
    "recent_login_required": "Sign in again to do this.",
}


def _refusal(code: RuleErrorCode) -> ApiError:
    return ApiError(403 if code == "recent_login_required" else 409, code, _MESSAGES[code])


def _incomplete(problem: RuleProblem) -> ApiError:
    return ApiError(422, "rule_incomplete", "This rule cannot send anything.", reason=problem)


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "Not found.")


def plan_digest(plan: MissionPlan) -> str:
    """Of the plan of a launch, the answers of the person in their place."""
    return digest_of(json.dumps(plan.model_dump(mode="json"), sort_keys=True))


# --- making one ---


@dataclass(frozen=True)
class _Source:
    """The emails on the screen, and all that they give to a rule."""

    kept: Kept
    basis: Basis = field(repr=False)
    method: Row[Any] = field(repr=False)
    setting: MailSendingSetting
    connection: GrantConnection
    counts: list[int]

    @property
    def most(self) -> int:
        return min(self.setting.batch_limit, MAX_RULE_SENDING)


async def _source(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, version: int | None
) -> _Source:
    kept = await email_batches.find(db, ctx, state, mission_id)
    kept, content = await email_batches.draft_on_screen(
        db, ctx, state, mission_id, kept.version if version is None else version
    )
    setting = await email_batches.setting_now(db, ctx, state)
    if setting is None or not await mail_sending.rules_allowed(db):
        raise _refusal("rules_disabled")
    if content.basis is None or kept.method_id is None or kept.from_method != "own":
        raise _refusal("rule_not_possible")
    held = await email_batches.held_back(db, ctx, state, kept)
    if held is not None:
        raise refusal(held)
    connection = await email_batches.connection_now(db)
    if connection is None:
        raise refusal("emails_not_authorized")
    counts = await email_batches.sent_by_hand(db, ctx, kept.method_id)
    if len(counts) < email_batches.BATCHES_BEFORE:
        raise _refusal("rule_too_early")
    method = await workflows.own_row(db, kept.method_id, method=True)
    return _Source(kept, content.basis, method, setting, connection, counts)


async def _read_live(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, files: FileAccess
) -> None:
    """Every source of the result, Drive included. The connection of `db` is given back."""
    kept = await email_batches.find(db, ctx, state, mission_id)
    if await email_batches.is_lost(db, ctx, state, kept, files):
        raise refusal("emails_access_lost")


async def draft(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, files: FileAccess
) -> RuleDraft:
    await _read_live(db, ctx, state, mission_id, files)
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        source = await _source(tx, ctx, state, mission_id, None)
        basis, rows = source.basis, rows_of(source.basis)
        places = []
        for name in places_of(basis.subject, basis.text):
            place = None if rows is None else rows.place(name)
            values = [] if rows is None or place is None else [row[place] for row in rows.rows]
            places.append(RulePlace(name=name, kind=kind_of(values)))
        return RuleDraft(
            method=source.method.name,
            subject=basis.subject,
            text=basis.text,
            places=places,
            columns=[] if rows is None else list(rows.columns),
            recipients=list(basis.recipients),
            sources=await _sources(tx, ctx, basis.calculation),
            steps=[] if basis.calculation is None else list(basis.calculation.steps),
            most=source.most,
            replaces=await _active(tx, ctx, source.method.id) is not None,
        )


async def _sources(db: RequestDb, ctx: OrgContext, calculation: Any) -> list[RuleSource]:
    if calculation is None:
        return []
    wanted = [table.knowledge_base_id for table in calculation.tables]
    readable = await knowledge_bases.readable_now(db, ctx, list(dict.fromkeys(wanted)))
    names = {base.knowledge_base_id: base.name for base in readable}
    found = dict.fromkeys((t.name, names.get(t.knowledge_base_id)) for t in calculation.tables)
    return [RuleSource(name=name, knowledge_base=base) for name, base in found]


@dataclass(frozen=True)
class _Tried:
    source: _Source
    content: RuleContent = field(repr=False)
    verdict: Judged = field(repr=False)
    trial: RuleTrial = field(repr=False)


async def trial(
    db: RequestDb, ctx: OrgContext, state: State, body: RuleTerms, files: FileAccess
) -> RuleTrial:
    """FR-3: what it would have sent today. Nothing leaves, and nothing is kept."""
    await _read_live(db, ctx, state, body.mission_id, files)
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        return (await _tried(tx, ctx, state, body)).trial


async def _tried(db: RequestDb, ctx: OrgContext, state: State, terms: RuleTerms) -> _Tried:
    source = await _source(db, ctx, state, terms.mission_id, terms.version)
    basis = source.basis
    content = RuleContent(
        plan=plan_digest(source.kept.plan),
        subject=terms.subject,
        text=terms.text,
        kinds={place.name: place.kind for place in terms.places},
        recipients=basis.recipients,
        calculation=basis.calculation,
        address_column=basis.address_column,
    )
    if len(content.kinds) < len(terms.places):
        raise _incomplete("kinds")
    if terms.per_sending > source.most:
        raise _incomplete("over_limit")
    made = written(content, rows_of(basis), source.most)
    if not isinstance(made, Batch):
        raise _incomplete(made)
    verdict = await _judge(
        db,
        ctx,
        state,
        made,
        content,
        basis,
        setting=source.setting,
        sender=source.connection.google_email,
        method_id=source.method.id,
        every_days=terms.every_days,
    )
    if not verdict.leave and not verdict.soon:
        raise _incomplete("nothing")
    if len(verdict.leave) > min(terms.per_sending, terms.per_day):
        raise _incomplete("over_limit")
    limits = (terms.per_sending, terms.per_day, terms.every_days, terms.days)
    told = [part for email in made.emails for part in (email.to, email.subject, email.text)]
    return _Tried(
        source,
        content,
        verdict,
        RuleTrial(
            emails=[_email(one) for one in verdict.leave],
            waiting=[_email(one) for one in verdict.wait],
            soon=len(verdict.soon),
            set_aside=len(made.aside),
            digest=digest_of(content.model_dump_json(), *map(str, limits), *told),
        ),
    )


def _email(email: Email) -> RuleEmail:
    return RuleEmail(to=email.to, subject=email.subject, text=email.text)


async def _judge(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    batch: Batch,
    content: RuleContent,
    basis: Basis | None,
    *,
    setting: MailSendingSetting,
    sender: str,
    method_id: UUID,
    every_days: int,
) -> Judged:
    emails = batch.emails
    flags = told_of(
        emails,
        [True] * len(emails),
        personal=False,
        mode=setting.mode,
        domain=setting.domain,
        sender=sender,
        recently=lambda _: False,
    )
    forbidden = {
        same(email.to) for email, told in zip(emails, flags, strict=True) if "forbidden" in told
    }
    since = state.clock.now() - timedelta(days=every_days)
    recent = await email_batches.written_since(
        db, ctx, state, method_id, [email.to for email in emails], since
    )
    return judged(
        emails,
        content,
        None if basis is None else rows_of(basis),
        allowed=lambda to: same(to) not in forbidden,
        soon=lambda to: same(to) in recent,
    )


async def _require_recent_login(db: RequestDb, ctx: OrgContext, now: datetime) -> None:
    principal, sessions = ctx.principal, tables.sessions
    if not isinstance(principal, SessionPrincipal):
        raise _refusal("recent_login_required")
    statement = select(sessions.c.created_at).where(
        sessions.c.token_hash == principal.session_token_hash,
        sessions.c.user_id == principal.user_id,
    )
    signed_in = (await db.connection.execute(statement)).scalar_one_or_none()
    if signed_in is None or signed_in <= now - RECENT:
        raise _refusal("recent_login_required")


async def activate(
    db: RequestDb, ctx: OrgContext, state: State, body: ActivateRule, files: FileAccess
) -> EmailRule:
    """The click that approves in advance (ADR-0035): of the trial that is on the screen, and of
    nothing else. The one that was active for this method is replaced."""
    await _require_recent_login(db, ctx, state.clock.now())
    await _read_live(db, ctx, state, body.mission_id, files)
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        await person_runs.lock(tx)
        now = state.clock.now()
        await _require_recent_login(tx, ctx, now)
        tried = await _tried(tx, ctx, state, body)
        if tried.trial.digest != body.digest:
            raise _refusal("rule_changed")
        encoded = tried.content.model_dump_json().encode()
        if len(encoded) > MOST_CONTENT:
            raise _refusal("rule_not_possible")
        method = tried.source.method
        await end_mine(tx, ctx, now, "replaced", _r.c.workflow_id == method.id)
        rule_id = uuid4()
        await tx.connection.execute(
            insert(_r).values(
                id=rule_id,
                organization_id=ctx.organization_id,
                user_id=ctx.principal.user_id,
                workflow_id=method.id,
                method_revision=method.revision,
                connection_id=tried.source.connection.connection_id,
                status="active",
                per_sending=body.per_sending,
                per_day=body.per_day,
                every_days=body.every_days,
                created_at=now,
                ends_at=now + timedelta(days=body.days),
                last_counts=tried.source.counts[::-1],
                sent_total=0,
            )
        )
        await tx.connection.execute(
            insert(_k).values(
                rule_id=rule_id,
                organization_id=ctx.organization_id,
                user_id=ctx.principal.user_id,
                content=_seal(state).close(ctx.principal.user_id, rule_id, encoded),
            )
        )
        await _tell(
            tx,
            "mail.rule_activated",
            rule_id,
            now,
            per_sending=body.per_sending,
            per_day=body.per_day,
            every_days=body.every_days,
            days=body.days,
        )
        (made,) = (await _views(tx, ctx, state, _r.c.id == rule_id)).rules
        return made


def _seal(state: State) -> EmailSeal:
    seal = EmailSeal.from_settings(state.settings, rules=True)
    if seal is None:
        raise refusal("emails_disabled")
    return seal


async def _tell(
    db: RequestDb, action: AuditAction, rule_id: UUID, now: datetime, **details: AuditDetailValue
) -> None:
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="agent",
        target_id=missions.AGENT_NAME,
        details={"rule_id": str(rule_id), **details},
    )


# --- the end of one ---


async def _close(
    db: RequestDb,
    condition: Any,
    status: Literal["suspended", "ended"],
    reason: SuspendedReason | EndedReason,
    now: datetime,
    *,
    before: Sequence[EmailRuleStatus] = ("active",),
) -> int:
    """How many. What a rule of the current person says is erased at once; that of anybody else, by
    the worker: nobody but its person reaches it."""
    statement = (
        update(_r)
        .where(_r.c.organization_id == db.organization_id, condition, _r.c.status.in_(before))
        .values(status=status, reason=reason, ended_at=now)
        .returning(_r.c.id, _r.c.user_id, _r.c.sent_total)
    )
    closed = (await db.connection.execute(statement)).all()
    if not closed:
        return 0
    await db.connection.execute(delete(_k).where(_k.c.rule_id.in_([one.id for one in closed])))
    action: AuditAction = "mail.rule_ended" if status == "ended" else "mail.rule_suspended"
    for one in closed:
        details: dict[str, AuditDetailValue] = {"reason": reason, "sent": one.sent_total}
        if one.user_id != db.user_id:
            details["user_id"] = str(one.user_id)
        await _tell(db, action, one.id, now, **details)
    return len(closed)


async def end_mine(
    db: RequestDb, ctx: OrgContext, now: datetime, reason: EndedReason, condition: Any
) -> int:
    return await _close(
        db, and_(_r.c.user_id == ctx.principal.user_id, condition), "ended", reason, now
    )


async def end_of_person(db: RequestDb, user_id: UUID, reason: EndedReason, now: datetime) -> None:
    """Who leaves, becomes a guest, or takes their authorization back (FR-10)."""
    await _close(db, _r.c.user_id == user_id, "ended", reason, now)


async def end_without_authorization(
    state: State, principal: Principal, organization_id: UUID
) -> None:
    """In a transaction of its own: the authorization is the person's, in all their organizations.
    A rule that this misses sends nothing: each reading compares the authorization."""
    async with organization_transaction(state.engine, principal, organization_id) as db:
        await end_of_person(db, principal.user_id, "authorization", state.clock.now())


async def end_all(db: RequestDb, now: datetime) -> int:
    """« Tout couper », by an administrator (FR-9)."""
    return await _close(db, _r.c.id.is_not(None), "ended", "administrator", now)


async def suspend(db: RequestDb, rule_id: UUID, reason: SuspendedReason, now: datetime) -> None:
    await _close(db, _r.c.id == rule_id, "suspended", reason, now)


async def method_changed(db: RequestDb, method_id: UUID, now: datetime) -> None:
    """FR-7: what the person approved is not what would run any more."""
    mine = and_(_r.c.workflow_id == method_id, _r.c.user_id == db.user_id)
    await _close(db, mine, "suspended", "method", now)


async def method_deleted(db: RequestDb, method_id: UUID, now: datetime) -> None:
    """By its owner, or by an administrator: the row of the rule goes with that of the method."""
    of_method = _r.c.workflow_id == method_id
    await _close(db, and_(of_method, _r.c.user_id == db.user_id), "ended", "person", now)
    await _close(db, of_method, "ended", "administrator", now)


async def stop(db: RequestDb, ctx: OrgContext, state: State, rule_id: UUID) -> None:
    """« Couper »: it holds for the next email. 404 for a rule of anybody else."""
    now = state.clock.now()
    mine = and_(_r.c.id == rule_id, _r.c.user_id == ctx.principal.user_id)
    if await _close(db, mine, "ended", "person", now, before=("active", "suspended")):
        return
    found = await db.connection.execute(
        select(_r.c.id).where(_r.c.organization_id == ctx.organization_id, mine)
    )
    if found.one_or_none() is None:
        raise _not_found()


async def stop_all(db: RequestDb, ctx: OrgContext, state: State) -> EmailRules:
    await end_mine(db, ctx, state.clock.now(), "person", _r.c.id.is_not(None))
    return await mine(db, ctx, state)


# --- reading them ---


async def mine(db: RequestDb, ctx: OrgContext, state: State) -> EmailRules:
    shown = or_(_r.c.status != "ended", _r.c.ended_at > state.clock.now() - SHOWN)
    return await _views(db, ctx, state, shown)


async def _views(db: RequestDb, ctx: OrgContext, state: State, condition: Any) -> EmailRules:
    now, user_id = state.clock.now(), ctx.principal.user_id
    statement = (
        select(_r, _w.c.name, _k.c.content)
        .join(_w, and_(_w.c.organization_id == _r.c.organization_id, _w.c.id == _r.c.workflow_id))
        .outerjoin(_k, _k.c.rule_id == _r.c.id)
        .where(_r.c.organization_id == ctx.organization_id, _r.c.user_id == user_id, condition)
        .order_by((_r.c.status == "active").desc(), _r.c.created_at.desc(), _r.c.id)
    )
    rules = []
    for row in (await db.connection.execute(statement)).all():
        status, reason, ended_at = _status_of(row, now)
        said: dict[str, Any] = {}
        content = None if status != "active" else _opened(state, user_id, row.id, row.content)
        if content is not None:
            fixed = content.calculation
            said = {
                "subject": content.subject,
                "text": content.text,
                "recipients": list(content.recipients),
                "sources": await _sources(db, ctx, fixed),
                "steps": [] if fixed is None else list(fixed.steps),
            }
        left = row.per_day - await _sent_today(db, ctx, row.id, now) if status == "active" else 0
        rules.append(
            EmailRule(
                id=row.id,
                method_id=row.workflow_id,
                method=row.name,
                status=status,
                reason=reason,
                per_sending=row.per_sending,
                per_day=row.per_day,
                every_days=row.every_days,
                created_at=row.created_at,
                ends_at=row.ends_at,
                ended_at=ended_at,
                sent_total=row.sent_total,
                last_sent_at=row.last_sent_at,
                left=max(0, left),
                **said,
            )
        )
    return EmailRules(allowed=await mail_sending.rules_allowed(db), rules=rules)


def _status_of(row: Any, now: datetime) -> tuple[EmailRuleStatus, Any, datetime | None]:
    """One whose time is over is told so, even if nothing wrote it yet."""
    if row.status == "active" and row.ends_at <= now:
        return "ended", "date", row.ends_at
    return row.status, row.reason, row.ended_at


def _opened(state: State, user_id: UUID, rule_id: UUID, sealed: Any) -> RuleContent | None:
    seal = EmailSeal.from_settings(state.settings, rules=True)
    if seal is None or sealed is None:
        return None
    opened = seal.open(user_id, rule_id, bytes(sealed))
    return None if opened is None else RuleContent.model_validate_json(opened)


async def of_organization(db: RequestDb, ctx: OrgContext, now: datetime) -> OrganizationRules:
    """For an administrator: numbers only (FR-12)."""
    users = tables.users
    statement = (
        select(_r, users.c.name)
        .join(users, users.c.id == _r.c.user_id)
        .where(
            _r.c.organization_id == ctx.organization_id,
            or_(_r.c.status != "ended", _r.c.ended_at > now - SHOWN),
        )
        .order_by((_r.c.status == "active").desc(), _r.c.created_at.desc(), _r.c.id)
    )
    rules = []
    for row in (await db.connection.execute(statement)).all():
        status, reason, ended_at = _status_of(row, now)
        rules.append(
            OrganizationRule(
                id=row.id,
                author=row.name,
                status=status,
                reason=reason,
                created_at=row.created_at,
                ends_at=row.ends_at,
                ended_at=ended_at,
                sent_total=row.sent_total,
                last_sent_at=row.last_sent_at,
            )
        )
    return OrganizationRules(allowed=await mail_sending.rules_allowed(db), rules=rules)


async def allow(db: RequestDb, ctx: OrgContext, allowed: bool, now: datetime) -> OrganizationRules:
    """Closed, no rule survives: opened again, each person makes theirs again."""
    changed = await mail_sending.allow_rules(db, allowed, now=now)
    if changed and not allowed:
        await end_all(db, now)
    return await of_organization(db, ctx, now)


# --- what leaves by one ---


@dataclass(frozen=True)
class ActiveRule:
    id: UUID
    method_revision: UUID
    connection_id: UUID
    per_sending: int
    per_day: int
    every_days: int
    last_counts: tuple[int, ...]
    content: RuleContent | None = field(repr=False)


async def _active(
    db: RequestDb, ctx: OrgContext, method_id: UUID, *, lock: bool = False
) -> Row[Any] | None:
    statement = select(_r).where(
        _r.c.organization_id == ctx.organization_id,
        _r.c.user_id == ctx.principal.user_id,
        _r.c.workflow_id == method_id,
        _r.c.status == "active",
    )
    statement = statement.with_for_update() if lock else statement
    return (await db.connection.execute(statement)).one_or_none()


async def _in_force(
    db: RequestDb, ctx: OrgContext, state: State, mission: missions.Mission, *, lock: bool = False
) -> ActiveRule | None:
    """The rule of the method of this Mission, if its time is not over."""
    if mission.method_id is None or mission.from_method != "own":
        return None
    row = await _active(db, ctx, mission.method_id, lock=lock)
    if row is None or row.ends_at <= state.clock.now():
        return None
    if not await mail_sending.rules_allowed(db):
        return None
    sealed = select(_k.c.content).where(_k.c.rule_id == row.id)
    content = (await db.connection.execute(sealed)).scalar_one_or_none()
    return ActiveRule(
        id=row.id,
        method_revision=row.method_revision,
        connection_id=row.connection_id,
        per_sending=row.per_sending,
        per_day=row.per_day,
        every_days=row.every_days,
        last_counts=tuple(row.last_counts),
        content=_opened(state, ctx.principal.user_id, row.id, content),
    )


async def for_launch(
    db: RequestDb, ctx: OrgContext, state: State, mission: missions.Mission
) -> ApprovedRule | None:
    """What replaces the model in this launch: only for the very plan that was approved."""
    if not mission.plan.emails:
        return None
    rule = await _in_force(db, ctx, state, mission)
    if rule is None or rule.content is None or rule.content.plan != plan_digest(mission.plan):
        return None
    if await _changed(db, ctx, mission, rule) is not None:
        return None
    return ApprovedRule(rule.id, rule.content)


async def _changed(
    db: RequestDb, ctx: OrgContext, mission: missions.Mission, rule: ActiveRule
) -> SuspendedReason | None:
    """Whether what the rule was approved for is still there."""
    assert mission.method_id is not None
    revision = select(_w.c.revision).where(
        _w.c.organization_id == ctx.organization_id, _w.c.id == mission.method_id
    )
    if (await db.connection.execute(revision)).scalar_one_or_none() != rule.method_revision:
        return "method"
    connection = await email_batches.connection_now(db)
    if connection is None or connection.connection_id != rule.connection_id or not rule.content:
        return "authorization"
    return None


async def settle(
    db: RequestDb, ctx: OrgContext, state: State, mission: missions.Mission, found: Batch | NoEmails
) -> NoEmails | None:
    """Set aside what a Mission prepared (plan P6), in the transaction that records its result:
    what the rule allows leaves without a click, the rest waits for it. Why there is no email, if
    there is none."""
    now = state.clock.now()
    rule = await _in_force(db, ctx, state, mission, lock=True)
    if rule is None:
        told = await _suspended_already(db, ctx, mission, now)
        return await _keep(db, state, mission, found, now, told)
    held = await _held(db, ctx, state, mission, rule, found)
    if held is None and isinstance(found, Batch):
        return await _settle(db, ctx, state, mission, rule, found, now)
    if held is not None and held not in ("other_answers", "over_limit"):
        await suspend(db, rule.id, cast(SuspendedReason, held), now)
    return await _keep(db, state, mission, found, now, held)


async def _keep(
    db: RequestDb,
    state: State,
    mission: missions.Mission,
    found: Batch | NoEmails,
    now: datetime,
    held: RuleHold | None = None,
) -> NoEmails | None:
    if not isinstance(found, Batch):
        return found
    if mission.method_id is None:
        found = replace(found, basis=None)
    kept = await email_batches.keep(db, state, mission.id, found, now, held=held)
    return None if kept else "not_written"


async def _suspended_already(
    db: RequestDb, ctx: OrgContext, mission: missions.Mission, now: datetime
) -> SuspendedReason | None:
    """Why emails that used to leave alone wait: told at each launch, until the person removes the
    rule or activates another one."""
    if mission.method_id is None or mission.from_method != "own":
        return None
    statement = select(_r.c.reason).where(
        _r.c.organization_id == ctx.organization_id,
        _r.c.user_id == ctx.principal.user_id,
        _r.c.workflow_id == mission.method_id,
        _r.c.status == "suspended",
        _r.c.ends_at > now,
    )
    latest = statement.order_by(_r.c.created_at.desc()).limit(1)
    return cast(SuspendedReason | None, (await db.connection.execute(latest)).scalar_one_or_none())


async def _held(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    mission: missions.Mission,
    rule: ActiveRule,
    found: Batch | NoEmails,
) -> RuleHold | None:
    """Why nothing leaves by itself, whatever the emails say."""
    changed = await _changed(db, ctx, mission, rule)
    if changed is not None:
        return changed
    if await _in_doubt(db, rule.id, state.clock.now()):
        return "uncertain"
    assert rule.content is not None
    if rule.content.plan != plan_digest(mission.plan):
        return "other_answers"
    if not isinstance(found, Batch):
        return "numbers" if found == "too_many" else None
    if found.rule_id != rule.id or not same_calculation(rule.content, found.basis):
        return "table"
    return None


async def _settle(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    mission: missions.Mission,
    rule: ActiveRule,
    batch: Batch,
    now: datetime,
) -> NoEmails | None:
    setting = await email_batches.setting_now(db, ctx, state)
    connection = await email_batches.connection_now(db)
    assert rule.content is not None and mission.method_id is not None
    if setting is None or connection is None:
        return await _keep(db, state, mission, batch, now)
    verdict = await _judge(
        db,
        ctx,
        state,
        batch,
        rule.content,
        batch.basis,
        setting=setting,
        sender=connection.google_email,
        method_id=mission.method_id,
        every_days=rule.every_days,
    )
    if is_unusual(verdict.count, rule.last_counts):
        await suspend(db, rule.id, "numbers", now)
        return await _keep(db, state, mission, batch, now, "numbers")
    leaving = len(verdict.leave)
    today = rule.per_day - await _sent_today(db, ctx, rule.id, now)
    left = min(today, await email_batches.left_today(db, ctx, setting, now))
    if leaving > min(rule.per_sending, setting.batch_limit, left):
        return await _keep(db, state, mission, batch, now, "over_limit")
    if not leaving and not verdict.wait:
        return "too_soon"
    soon = tuple(Aside(email.to, "too_soon") for email in verdict.soon)
    aside = (*batch.aside, *soon)
    if leaving:
        sending = replace(batch, emails=verdict.leave, aside=aside)
        if not await email_batches.keep(db, state, mission.id, sending, now, by_rule=rule.id):
            return "not_written"
        aside = ()
    if verdict.wait:
        waiting = replace(batch, emails=verdict.wait, aside=aside)
        return await _keep(db, state, mission, waiting, now)
    return None


async def why_not(
    db: RequestDb, ctx: OrgContext, kept: Kept, connection: GrantConnection, now: datetime
) -> EmailBatchReason | None:
    """Before each email: what the person approved, as it is now, under the lock of the day."""
    statement = (
        select(_r, _w.c.revision)
        .join(_w, and_(_w.c.organization_id == _r.c.organization_id, _w.c.id == _r.c.workflow_id))
        .where(
            _r.c.organization_id == ctx.organization_id,
            _r.c.user_id == ctx.principal.user_id,
            _r.c.id == kept.rule_id,
            _r.c.status == "active",
            _r.c.ends_at > now,
        )
    )
    rule = (await db.connection.execute(statement)).one_or_none()
    if rule is None or not await mail_sending.rules_allowed(db):
        return "rule_off"
    if rule.revision != rule.method_revision:
        return "rule_off"
    if rule.connection_id != connection.connection_id:
        return "not_authorized"
    return "day_limit" if await _sent_today(db, ctx, rule.id, now) >= rule.per_day else None


async def suspended_for(db: RequestDb, rule_id: UUID) -> SuspendedReason | None:
    """Why this rule is suspended, if it is: its method may change while it sends."""
    statement = select(_r.c.reason).where(_r.c.id == rule_id, _r.c.status == "suspended")
    return cast(
        SuspendedReason | None, (await db.connection.execute(statement)).scalar_one_or_none()
    )


async def without_the_recent(db: RequestDb, ctx: OrgContext, state: State, kept: Kept) -> Kept:
    """An email to someone that the method wrote to meanwhile does not leave (FR-6)."""
    assert kept.content is not None and kept.rule_id is not None and kept.method_id is not None
    every_days = select(_r.c.every_days).where(_r.c.id == kept.rule_id)
    days = (await db.connection.execute(every_days)).scalar_one()
    emails, now = kept.content.emails, state.clock.now()
    recent = await email_batches.written_since(
        db,
        ctx,
        state,
        kept.method_id,
        [emails[n].to for n in kept.waiting],
        now - timedelta(days=days),
    )
    states: list[EmailState] = [
        "not_sent" if n in kept.waiting and same(emails[n].to) in recent else one
        for n, one in enumerate(kept.states)
    ]
    return replace(kept, states=tuple(states))


async def count(db: RequestDb, rule_id: UUID, now: datetime) -> None:
    await db.connection.execute(
        update(_r)
        .where(_r.c.id == rule_id)
        .values(sent_total=_r.c.sent_total + 1, last_sent_at=now)
    )


async def remember(db: RequestDb, rule_id: UUID, sent: int) -> None:
    """How many left this time: what is usual follows (FR-7)."""
    if not sent:
        return
    before = select(_r.c.last_counts).where(_r.c.id == rule_id).with_for_update()
    counts = (await db.connection.execute(before)).scalar_one_or_none()
    if counts is not None:  # None: the method was deleted meanwhile
        kept = [*counts, sent][-3:]
        await db.connection.execute(update(_r).where(_r.c.id == rule_id).values(last_counts=kept))


async def _in_doubt(db: RequestDb, rule_id: UUID, now: datetime) -> bool:
    """Whether an email of this rule may have left, and nobody was there to be told."""
    b = tables.email_batches
    statement = select(func.count()).where(
        b.c.rule_id == rule_id,
        or_(
            b.c.states.contains(["uncertain"]),
            and_(b.c.states.contains(["sending"]), b.c.active_at <= now - ABANDONED),
        ),
    )
    return bool((await db.connection.execute(statement)).scalar_one())


async def _sent_today(db: RequestDb, ctx: OrgContext, rule_id: UUID, now: datetime) -> int:
    statement = select(func.count()).where(
        _s.c.organization_id == ctx.organization_id,
        _s.c.rule_id == rule_id,
        _s.c.sent_at > now - DAY,
    )
    return int((await db.connection.execute(statement)).scalar_one())
