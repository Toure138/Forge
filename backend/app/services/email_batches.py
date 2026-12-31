"""The emails that a Mission prepared, until their person sends them (spec 041, plan P7 to P9; FR-8
to FR-12, FR-17, FR-20 to FR-22; ADR-0034, points 1, 2 and 6).

One batch per Mission. Its content is encrypted, for its person only; each change names the version
that is on the screen, and makes another. `confirm` is the only way from « draft » to « sending »,
once: neither a model, a document nor a message of the discussion reaches it. What may leave is read
again then, and before each email (`email_sending`).

A batch that is over keeps the state of each email, and nothing else: no address, no subject, no
text. One line of the journal tells its numbers. The worker ends the batches that nobody follows
any more (`ingestion/email_expiry.py`); whoever reads one before it sees the same end.
"""

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import func, insert, not_, select, update
from starlette.datastructures import State

from app.core.authz import OrgContext, permissions_now
from app.core.email_seal import EmailSeal
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.outgoing.addresses import same
from app.outgoing.batch import (
    BLOCKING,
    Aside,
    Basis,
    Batch,
    Email,
    NotAnAddress,
    corrected,
    told_of,
)
from app.schemas.emails import (
    ConfirmEmails,
    CorrectEmail,
    EmailAside,
    EmailBatchReason,
    EmailBatchStatus,
    EmailBatchView,
    EmailFlag,
    EmailState,
    MailSendingSetting,
    PreparedEmail,
    RuleHold,
)
from app.schemas.missions import MissionOrigin, MissionPlan
from app.schemas.outside import KeptOutside
from app.services import (
    audit,
    conversation_reading,
    conversations,
    knowledge_bases,
    mail_sending,
    mail_sending_connections,
    mission_exports,
    missions,
    organizations,
)
from app.services.drive_access import FileAccess
from app.services.email_journal import details_of
from app.services.google_grants import GrantConnection, status_of
from app.services.mail_sending_connections import MailSendingConnections

WAITS: Final = timedelta(hours=24)  # for its person (FR-12)
ABANDONED: Final = timedelta(minutes=10)  # without any news, while it leaves
DAY: Final = timedelta(hours=24)
REMEMBERED: Final = timedelta(days=7)  # an email like this one (FR-15)
MAX_CONTENT: Final = 990_000  # bytes, before the encryption
BATCHES_BEFORE: Final = 2  # sent by hand, before a rule (spec 045, FR-1)

_b, _s = tables.email_batches, tables.email_sendings
_m, _c = tables.missions, tables.conversations

EmailsErrorCode = Literal[
    "emails_changed",
    "emails_over",
    "emails_busy",
    "emails_incomplete",
    "emails_none",
    "emails_too_many",
    "emails_day_limit",
    "emails_disabled",
    "emails_not_authorized",
    "emails_confidential",
    "emails_access_lost",
    "email_address_invalid",
    "email_empty",
]
_MESSAGES: Final[dict[EmailsErrorCode, str]] = {
    "emails_changed": "These emails changed: look at them again.",
    "emails_over": "These emails do not wait any more.",
    "emails_busy": "An email is leaving.",
    "emails_incomplete": "One of these emails cannot leave as it is.",
    "emails_none": "There is no email left to send.",
    "emails_too_many": "There are more emails than this organization allows at once.",
    "emails_day_limit": "The limit of the day would be exceeded.",
    "emails_disabled": "Sending emails is not allowed here.",
    "emails_not_authorized": "Sending from your Gmail is not authorized yet.",
    "emails_confidential": "What these emails come from is confidential: it cannot leave Forge.",
    "emails_access_lost": "Some of what these emails come from is no longer available to you.",
    "email_address_invalid": "This is not the address of one person.",
    "email_empty": "An email needs a subject and a text.",
}


def refusal(code: EmailsErrorCode) -> ApiError:
    return ApiError(422 if code.startswith("email_") else 409, code, _MESSAGES[code])


@dataclass(frozen=True)
class Content:
    """`basis`: what a rule could be made of; `held`: why the emails of a rule wait here."""

    emails: tuple[Email, ...] = field(repr=False)
    aside: tuple[Aside, ...] = field(repr=False)
    personal: bool
    basis: Basis | None = field(default=None, repr=False)
    held: RuleHold | None = None

    def encoded(self) -> bytes:
        basis = None if self.basis is None else self.basis.model_dump(mode="json")
        kept = asdict(replace(self, basis=None)) | {"basis": basis}
        return json.dumps(kept, ensure_ascii=False, default=str).encode()

    def that_fits(self) -> bytes | None:
        """Without its basis when it is too large, None when that is not enough."""
        for one in (self, replace(self, basis=None)):
            if len(encoded := one.encoded()) <= MAX_CONTENT:
                return encoded
        return None

    @classmethod
    def decoded(cls, data: bytes) -> "Content":
        kept = json.loads(data)
        emails = [
            Email(
                **one
                | {
                    "missing": tuple(one["missing"]),
                    "numbers": tuple(map(Decimal, one["numbers"])),
                }
            )
            for one in kept["emails"]
        ]
        basis = kept.get("basis")
        return cls(
            tuple(emails),
            tuple(Aside(**one) for one in kept["aside"]),
            kept["personal"],
            None if basis is None else Basis.model_validate(basis),
            kept.get("held"),
        )


@dataclass(frozen=True)
class Kept:
    """A batch as it is now, with the Mission that it comes from. `content`: None once it is
    over."""

    id: UUID
    mission_id: UUID
    status: EmailBatchStatus
    reason: EmailBatchReason | None
    version: int
    states: tuple[EmailState, ...]
    set_aside: int
    copy_to_me: bool
    current: int | None
    claimed_at: datetime | None
    stop_requested: bool
    expires_at: datetime
    content: Content | None = field(repr=False)
    conversation_id: UUID
    message_id: UUID
    answered: bool
    label: str
    plan: MissionPlan = field(repr=False)
    outside: KeptOutside | None = field(repr=False)
    rule_id: UUID | None = None  # these leave by a rule (spec 045)
    method_id: UUID | None = None
    from_method: MissionOrigin | None = None

    @property
    def waiting(self) -> tuple[int, ...]:
        """The places of the emails that have not left, from 0."""
        return tuple(n for n, state in enumerate(self.states) if state == "ready")


def _seal(state: State) -> EmailSeal:
    seal = EmailSeal.from_settings(state.settings)
    if seal is None:
        raise refusal("emails_disabled")
    return seal


async def keep(
    db: RequestDb,
    state: State,
    mission_id: UUID,
    batch: Batch,
    now: datetime,
    *,
    by_rule: UUID | None = None,
    held: RuleHold | None = None,
) -> bool:
    """Set aside what a Mission just prepared, in the transaction that records its result. False,
    with nothing written, for a batch too large to be kept. `by_rule`: the click was given in
    advance, for this rule (`email_rules.settle`, the only one that says so)."""
    basis = None if by_rule is not None else batch.basis
    content = Content(batch.emails, batch.aside, batch.personal, basis, held).that_fits()
    seal = EmailSeal.from_settings(state.settings)
    if seal is None or content is None:
        return False
    assert db.user_id is not None and db.organization_id is not None
    batch_id = uuid4()
    await db.connection.execute(
        insert(_b).values(
            id=batch_id,
            organization_id=db.organization_id,
            user_id=db.user_id,
            mission_id=mission_id,
            rule_id=by_rule,
            status="draft" if by_rule is None else "sending",
            confirmed_at=None if by_rule is None else now,
            version=1,
            content=seal.close(db.user_id, batch_id, content),
            states=["ready" for _ in batch.emails],
            set_aside=len(batch.aside),
            copy_to_me=False,
            stop_requested=False,
            created_at=now,
            expires_at=now + WAITS,
            active_at=now,
        )
    )
    return True


async def give_back(db: RequestDb, state: State, kept: Kept, now: datetime, held: RuleHold) -> None:
    """What did not leave by a rule waits for the click of its person, with what already did, if
    that still waits (spec 045, FR-7). Never blocks: this holds the lock of the day."""
    if kept.content is None or not kept.waiting:
        return
    emails = tuple(kept.content.emails[n] for n in kept.waiting)
    ordinary = select(_b).where(_b.c.mission_id == kept.mission_id, _b.c.rule_id.is_(None))
    if (await db.connection.execute(ordinary)).one_or_none() is None:
        batch = Batch(emails, (), kept.content.personal)
        await keep(db, state, kept.mission_id, batch, now, held=held)
        return
    locked = ordinary.with_for_update(skip_locked=True)
    row = (await db.connection.execute(locked)).one_or_none()
    if row is None or row.status != "draft" or row.expires_at <= now:
        return
    seal = _seal(state)
    opened = seal.open(row.user_id, row.id, bytes(row.content))
    if opened is None:
        return
    content = Content.decoded(opened)
    whole = replace(content, emails=(*content.emails, *emails), held=held).that_fits()
    if whole is None:
        return
    await db.connection.execute(
        update(_b)
        .where(_b.c.id == row.id)
        .values(
            content=seal.close(row.user_id, row.id, whole),
            states=[*row.states, *("ready" for _ in emails)],
            version=row.version + 1,
        )
    )


async def find(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    mission_id: UUID,
    *,
    lock: bool = False,
    by_rule: bool = False,
) -> Kept:
    """That of the current person's Mission, or the one that leaves `by_rule`, as long as they can
    read it in their history; 404 `conversation_not_found` for any other, and for a Mission without
    emails. One whose time is over is told so, even if nothing wrote it yet."""
    now, days = state.clock.now(), state.settings.conversation_retention_days
    answer = tables.conversation_messages
    statement = (
        select(
            _b,
            _m.c.conversation_id,
            _m.c.message_id,
            _m.c.label,
            _m.c.plan,
            _m.c.outside,
            _m.c.method_id,
            _m.c.from_method,
            answer.c.outcome,
        )
        .select_from(
            _b.join(_m, _m.c.id == _b.c.mission_id)
            .join(_c, _c.c.id == _m.c.conversation_id)
            .join(answer, answer.c.id == _m.c.message_id)
        )
        .where(
            _b.c.organization_id == ctx.organization_id,
            _b.c.user_id == ctx.principal.user_id,
            _b.c.mission_id == mission_id,
            _b.c.rule_id.is_not(None) if by_rule else _b.c.rule_id.is_(None),
            answer.c.discarded.is_(False),
            conversations.visible(ctx, now, days),
        )
    )
    if lock:
        statement = statement.with_for_update(of=_b)
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise conversations.conversation_not_found()
    status, reason, states = row.status, row.reason, tuple(row.states)
    if status == "draft" and row.expires_at <= now:
        status, states = "expired", _ended(states)
    elif status == "sending" and row.active_at <= now - ABANDONED:
        status, reason, states = "stopped", "abandoned", _ended(states)
    content = None
    if status in ("draft", "sending"):
        opened = _seal(state).open(row.user_id, row.id, bytes(row.content))
        if opened is None:  # the key changed: nobody can read it any more
            status, states = "expired", _ended(states)
        else:
            content = Content.decoded(opened)
    return Kept(
        id=row.id,
        mission_id=mission_id,
        status=status,
        reason=reason,
        version=row.version,
        states=states,
        set_aside=row.set_aside,
        copy_to_me=row.copy_to_me,
        current=row.current if status == "sending" else None,
        claimed_at=row.claimed_at,
        stop_requested=row.stop_requested,
        expires_at=row.expires_at,
        content=content,
        conversation_id=row.conversation_id,
        message_id=row.message_id,
        answered=row.outcome == "answered",
        label=row.label,
        plan=MissionPlan.model_validate(row.plan),
        outside=missions.read_outside(row.outside),
        rule_id=row.rule_id,
        method_id=row.method_id,
        from_method=row.from_method,
    )


def _ended(states: Sequence[EmailState]) -> tuple[EmailState, ...]:
    """Nobody knows what became of the email that was leaving."""
    told: dict[EmailState, EmailState] = {"sending": "uncertain", "ready": "not_sent"}
    return tuple(told.get(state, state) for state in states)


async def change(db: RequestDb, kept: Kept, **values: Any) -> None:
    await db.connection.execute(update(_b).where(_b.c.id == kept.id).values(**values))


async def end(
    db: RequestDb,
    kept: Kept,
    status: Literal["finished", "stopped"],
    reason: EmailBatchReason | None,
    now: datetime,
    *,
    states: Sequence[EmailState] | None = None,
) -> None:
    """Nothing else will leave: the content is erased, and the journal told."""
    left = _ended(kept.states if states is None else states)
    await change(
        db,
        kept,
        status=status,
        reason=reason,
        content=None,
        states=list(left),
        current=None,
        claimed_at=None,
        active_at=now,
        ended_at=now,
    )
    await audit.record(
        db,
        action="mail.batch_ended",
        outcome="success",
        now=now,
        target_type="agent",
        target_id=missions.AGENT_NAME,
        details=details_of(left, kept.set_aside, reason, by_rule=kept.rule_id is not None),
    )


# --- what may leave now ---


async def setting_now(db: RequestDb, ctx: OrgContext, state: State) -> MailSendingSetting | None:
    """What the organization allows of this person now; None: nothing."""
    connections: MailSendingConnections = state.mail_sending
    if not connections.available:
        return None
    await organizations.require_open(db)
    permissions = await permissions_now(db, ctx.organization_id, ctx.principal.user_id)
    if not {"mail:send", "agents:use"} <= permissions:
        return None
    setting = await mail_sending.read(db)
    return None if setting.mode == "off" else setting


async def left_today(
    db: RequestDb, ctx: OrgContext, setting: MailSendingSetting, now: datetime
) -> int:
    """Over the last 24 hours, for the person and for the organization."""
    mine = func.count().filter(_s.c.user_id == ctx.principal.user_id)
    statement = select(mine, func.count()).where(
        _s.c.organization_id == ctx.organization_id, _s.c.sent_at > now - DAY
    )
    person, organization = (await db.connection.execute(statement)).one()
    left = min(setting.person_limit - person, setting.organization_limit - organization)
    return max(0, left)


async def lock_the_day(db: RequestDb, ctx: OrgContext) -> None:
    """Two emails of the same organization are counted one after the other."""
    digest = hashlib.blake2b(b"email-day" + ctx.organization_id.bytes, digest_size=8).digest()
    key = int.from_bytes(digest, "big", signed=True)
    await db.connection.execute(select(func.pg_advisory_xact_lock(key)))


async def held_back(
    db: RequestDb, ctx: OrgContext, state: State, kept: Kept
) -> Literal["emails_confidential", "emails_access_lost"] | None:
    """FR-17, FR-20: the mark of the result, then the levels and the rights of the moment."""
    bases = await conversations.knowledge_bases_of(db, kept.conversation_id)
    held = await mission_exports.held_back(
        db,
        ctx,
        state,
        label=kept.label,
        plan=kept.plan,
        outside=kept.outside,
        knowledge_base_ids=bases,
    )
    if held is not None:
        return "emails_confidential" if held == "result_confidential" else "emails_access_lost"
    planned = missions.bases_of(kept.plan)
    readable = await knowledge_bases.readable_now(db, ctx, planned)
    return None if len(readable) == len(planned) else "emails_access_lost"


def trace_of(state: State, user_id: UUID, email: Email) -> bytes:
    return _seal(state).trace(user_id, email.to.casefold(), email.subject, email.text)


def recipient_of(state: State, user_id: UUID, method_id: UUID, address: str) -> bytes:
    """Whom a method wrote to, for how often its rule may (spec 045, FR-6)."""
    return _seal(state).trace(user_id, "recipient", str(method_id), same(address))


async def written_since(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    method_id: UUID,
    addresses: Iterable[str],
    since: datetime,
) -> frozenset[str]:
    """Those of these addresses, as `same` gives them, that the person wrote to with this method."""
    user_id = ctx.principal.user_id
    traces = {recipient_of(state, user_id, method_id, one): same(one) for one in addresses}
    statement = select(_s.c.recipient).where(
        _s.c.organization_id == ctx.organization_id,
        _s.c.user_id == user_id,
        _s.c.sent_at > since,
        _s.c.recipient.in_(list(traces)),
    )
    found = (await db.connection.execute(statement)).scalars()
    return frozenset(traces[bytes(one)] for one in found)


async def sent_by_hand(db: RequestDb, ctx: OrgContext, method_id: UUID) -> list[int]:
    """How many emails left in each of the last batches of this method that the person confirmed
    themselves and that ended without incident (spec 045, FR-1), the last one first."""
    statement = (
        select(_b.c.states)
        .join(_m, _m.c.id == _b.c.mission_id)
        .where(
            _b.c.organization_id == ctx.organization_id,
            _b.c.user_id == ctx.principal.user_id,
            _b.c.rule_id.is_(None),
            _b.c.status == "finished",
            _m.c.method_id == method_id,
            _b.c.states.contains(["sent"]),
            not_(_b.c.states.overlap(["refused", "uncertain"])),
        )
        .order_by(_b.c.ended_at.desc())
        .limit(BATCHES_BEFORE)
    )
    return [states.count("sent") for states in (await db.connection.execute(statement)).scalars()]


async def _can_automate(db: RequestDb, ctx: OrgContext, kept: Kept) -> bool:
    if kept.content is None or kept.content.basis is None or kept.status != "draft":
        return False
    if kept.method_id is None or kept.from_method != "own":
        return False
    return (
        await mail_sending.rules_allowed(db)
        and len(await sent_by_hand(db, ctx, kept.method_id)) == BATCHES_BEFORE
    )


async def flags_of(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    kept: Kept,
    setting: MailSendingSetting | None,
    sender: str | None,
) -> list[tuple[EmailFlag, ...]]:
    assert kept.content is not None
    user_id, now = ctx.principal.user_id, state.clock.now()
    emails = kept.content.emails
    traces = {n: trace_of(state, user_id, emails[n]) for n in kept.waiting}
    statement = select(_s.c.digest).where(
        _s.c.organization_id == ctx.organization_id,
        _s.c.user_id == user_id,
        _s.c.sent_at > now - REMEMBERED,
        _s.c.digest.in_(list(traces.values())),
    )
    known = {bytes(one) for one in (await db.connection.execute(statement)).scalars()}
    recent = {id(emails[n]) for n, trace in traces.items() if trace in known}
    return told_of(
        emails,
        [state == "ready" for state in kept.states],
        personal=kept.content.personal,
        mode="any" if setting is None else setting.mode,
        domain=None if setting is None else setting.domain,
        sender=sender,
        recently=lambda email: id(email) in recent,
    )


async def connection_now(db: RequestDb) -> GrantConnection | None:
    mine = await mail_sending_connections.read_mine(db)
    return mine if status_of(mine) == "active" else None


async def _also_by_rule(db: RequestDb, kept: Kept) -> bool:
    if kept.method_id is None or kept.rule_id is not None:
        return False
    statement = select(_b.c.id).where(_b.c.mission_id == kept.mission_id, _b.c.rule_id.is_not(None))
    return (await db.connection.execute(statement)).one_or_none() is not None


async def view(db: RequestDb, ctx: OrgContext, state: State, kept: Kept) -> EmailBatchView:
    """Every answer goes through here: whoever may no longer read a base that the emails come from
    sees their states only."""
    if kept.content is not None and (await held_back(db, ctx, state, kept) == "emails_access_lost"):
        kept = replace(kept, content=None)
    setting, now = await setting_now(db, ctx, state), state.clock.now()
    mine = await connection_now(db)
    sender = None if mine is None else mine.google_email
    shown = [PreparedEmail(n=n + 1, state=one) for n, one in enumerate(kept.states)]
    aside: list[EmailAside] = []
    if kept.content is not None:
        flags = await flags_of(db, ctx, state, kept, setting, sender)
        shown = [
            PreparedEmail(
                n=one.n,
                state=one.state,
                to=email.to,
                origin=email.origin,
                subject=email.subject,
                text=email.text,
                flags=list(told),
            )
            for one, email, told in zip(shown, kept.content.emails, flags, strict=True)
        ]
        aside = [EmailAside(named=one.named, reason=one.reason) for one in kept.content.aside]
    return EmailBatchView(
        version=kept.version,
        status=kept.status,
        reason=kept.reason,
        emails=shown,
        aside=aside,
        set_aside=kept.set_aside,
        copy_to_me=kept.copy_to_me,
        allowed=setting is not None,
        sender=sender,
        batch_limit=0 if setting is None else setting.batch_limit,
        left=0 if setting is None else await left_today(db, ctx, setting, now),
        expires_at=kept.expires_at,
        by_rule=kept.rule_id is not None,
        also_by_rule=await _also_by_rule(db, kept),
        held=None if kept.content is None else kept.content.held,
        can_automate=setting is not None
        and mine is not None
        and await _can_automate(db, ctx, kept),
    )


async def shown(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    mission_id: UUID,
    files: FileAccess,
    *,
    by_rule: bool = False,
) -> EmailBatchView:
    """What the person opens: as `view`, once each source of the result was read again, live."""
    kept = await find(db, ctx, state, mission_id, by_rule=by_rule)
    if kept.content is None:
        return await view(db, ctx, state, kept)
    lost = await is_lost(db, ctx, state, kept, files)
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        kept = await find(tx, ctx, state, mission_id, by_rule=by_rule)
        return await view(tx, ctx, state, replace(kept, content=None) if lost else kept)


async def is_lost(
    db: RequestDb, ctx: OrgContext, state: State, kept: Kept, files: FileAccess
) -> bool:
    """Whether a source of the result can no longer be read, Drive included, live. The connection
    of `db` is given back."""
    lost = False
    if kept.answered:
        now, days = state.clock.now(), state.settings.conversation_retention_days
        past = await conversation_reading.read_result(
            db, ctx, kept.conversation_id, kept.message_id, now, days, files
        )
        lost = past.answer is None
    if not db.connection.closed:
        await db.release()
    return lost


# --- what the person changes ---


async def draft_on_screen(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, version: int
) -> tuple[Kept, Content]:
    """The batch, locked, that is on the screen of the person, and that they may still read."""
    kept = await find(db, ctx, state, mission_id, lock=True)
    content = _on_screen(kept, version)
    if await held_back(db, ctx, state, kept) == "emails_access_lost":
        raise refusal("emails_access_lost")
    return kept, content


def _on_screen(kept: Kept, version: int) -> Content:
    if kept.status != "draft" or kept.content is None:
        raise refusal("emails_over")
    if kept.version != version:
        raise refusal("emails_changed")
    return kept.content


async def correct(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, n: int, body: CorrectEmail
) -> EmailBatchView:
    """FR-10: an address that the person changes is theirs."""
    kept, content = await draft_on_screen(db, ctx, state, mission_id, body.version)
    if n - 1 not in kept.waiting:
        raise refusal("emails_changed")
    try:
        changed = corrected(content.emails[n - 1], to=body.to, subject=body.subject, text=body.text)
    except NotAnAddress:
        raise refusal("email_address_invalid") from None
    if not changed.subject or not changed.text:
        raise refusal("email_empty")
    emails = list(content.emails)
    emails[n - 1] = changed
    content = replace(content, emails=tuple(emails))
    sealed = _seal(state).close(ctx.principal.user_id, kept.id, content.encoded())
    await change(db, kept, content=sealed, version=kept.version + 1)
    return await view(db, ctx, state, replace(kept, content=content, version=kept.version + 1))


async def remove(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, n: int, version: int
) -> EmailBatchView:
    kept, _ = await draft_on_screen(db, ctx, state, mission_id, version)
    if n - 1 not in kept.waiting:
        raise refusal("emails_changed")
    states = list(kept.states)
    states[n - 1] = "removed"
    await change(db, kept, states=states, version=kept.version + 1)
    return await view(db, ctx, state, replace(kept, states=tuple(states), version=kept.version + 1))


async def confirm(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    mission_id: UUID,
    body: ConfirmEmails,
    files: FileAccess,
) -> EmailBatchView:
    """The click on « Envoyer N messages » (FR-11). What the emails come from is read first, with
    the rights of the moment and Drive live; then everything else, on the batch locked. Nothing
    leaves here: the browser asks for each email in turn (`email_sending.send_next`)."""
    kept = await find(db, ctx, state, mission_id)
    _on_screen(kept, body.version)
    if await is_lost(db, ctx, state, kept, files):
        raise refusal("emails_access_lost")
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as tx:
        return await _confirm(tx, ctx, state, mission_id, body)


async def _confirm(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, body: ConfirmEmails
) -> EmailBatchView:
    now = state.clock.now()
    kept, _ = await draft_on_screen(db, ctx, state, mission_id, body.version)
    setting = await setting_now(db, ctx, state)
    if setting is None:
        raise refusal("emails_disabled")
    held = await held_back(db, ctx, state, kept)
    if held is not None:
        raise refusal(held)
    mine = await connection_now(db)
    if mine is None:
        raise refusal("emails_not_authorized")
    if not kept.waiting:
        raise refusal("emails_none")
    if len(kept.waiting) > setting.batch_limit:
        raise refusal("emails_too_many")
    flags = await flags_of(db, ctx, state, kept, setting, mine.google_email)
    if any(BLOCKING & set(told) for told in flags):
        raise refusal("emails_incomplete")
    if len(kept.waiting) > await left_today(db, ctx, setting, now):
        raise refusal("emails_day_limit")
    values = {
        "status": "sending",
        "copy_to_me": body.copy_to_me,
        "version": kept.version + 1,
    }
    await change(db, kept, **values, confirmed_at=now, active_at=now)
    return await view(db, ctx, state, replace(kept, **cast(Any, values)))


async def stop(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, *, by_rule: bool = False
) -> EmailBatchView:
    """« Arrêter »: the one that is leaving, if any, ends its call; no other follows (FR-13)."""
    kept = await find(db, ctx, state, mission_id, lock=True, by_rule=by_rule)
    now = state.clock.now()
    if kept.status == "sending":
        if kept.current is None:
            await end(db, kept, "stopped", "person", now)
        else:
            await change(db, kept, stop_requested=True)
        kept = await find(db, ctx, state, mission_id, by_rule=by_rule)
    return await view(db, ctx, state, kept)


async def end_with_conversations(
    db: RequestDb, ctx: OrgContext, state: State, conversation_id: UUID | None
) -> None:
    """Before the person deletes this conversation, or all of theirs: a batch that is leaving stops
    there, and the journal keeps its numbers."""
    statement = (
        select(_b.c.mission_id, _b.c.rule_id)
        .join(_m, _m.c.id == _b.c.mission_id)
        .where(
            _b.c.organization_id == ctx.organization_id,
            _b.c.user_id == ctx.principal.user_id,
            _b.c.status == "sending",
        )
    )
    if conversation_id is not None:
        statement = statement.where(_m.c.conversation_id == conversation_id)
    for mission_id, rule_id in (await db.connection.execute(statement)).all():
        kept = await find(db, ctx, state, mission_id, lock=True, by_rule=rule_id is not None)
        if kept.status == "sending":
            await end(db, kept, "stopped", "person", state.clock.now())
