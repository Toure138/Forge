"""Send the next email of a confirmed batch, and only that one (spec 041, plan P10; FR-13 to FR-17;
ADR-0034, points 3 and 4).

    1. one transaction: the batch, then the day of the organization, locked; the setting, the role,
       the marks, the authorization and the limits read again; the email reserved, and counted;
    2. one call to Gmail, without any connection to the database and without any retry;
    3. one transaction: what became of it. After the last one, a stop or a doubt, the content is
       erased and the journal told.

The email is reserved, and committed, BEFORE Gmail is called: a double click, two tabs or a restart
find it taken, and nothing can send it again. One that was reserved more than `CUT` ago, without
any news, is « uncertain »: it may have left, it is never sent again, and the batch stops there.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID, uuid4

from sqlalchemy import delete, insert
from starlette.datastructures import State

from app.core.authz import OrganizationSuspended, OrgContext
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.drive.client import DriveError
from app.drive.gmail_send import GmailSend, SentEmail, message_of
from app.drive.tokens import ConnectionGone, ReconnectRequired
from app.outgoing.batch import Email
from app.schemas.emails import EmailBatchReason, EmailBatchView, EmailState
from app.services import email_batches
from app.services.email_batches import Kept, refusal
from app.services.google_grants import GrantConnection
from app.services.mail_sending_connections import MailSendingConnections

# Above the whole time of a call (`gmail_send.SEND_TIMEOUT_SECONDS`), and below `ABANDONED`.
CUT: Final = timedelta(seconds=60)

_s = tables.email_sendings


@dataclass(frozen=True)
class _Token:
    """What the call needs, asked before the email is reserved: `stop`, why there is none."""

    connection: GrantConnection | None = None
    value: str = field(default="", repr=False)
    stop: EmailBatchReason | None = None


@dataclass(frozen=True)
class _Reserved:
    place: int  # from 0
    email: Email = field(repr=False)
    counted: UUID  # its line of the day
    copy_to: str | None = field(repr=False)


async def send_next(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID
) -> EmailBatchView:
    """The batch once the next email has left, or once it ended. 409 `emails_busy` while another
    request sends one, `emails_over` when nothing leaves any more."""
    if (await email_batches.find(db, ctx, state, mission_id)).status != "sending":
        raise refusal("emails_over")
    await db.release()
    # The person may close the page: what was reserved is sent, and what became of it written.
    return await asyncio.shield(asyncio.ensure_future(_send_next(ctx, state, mission_id)))


async def _send_next(ctx: OrgContext, state: State, mission_id: UUID) -> EmailBatchView:
    token = await _token(ctx, state)
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as db:
        found = await _reserve(db, ctx, state, mission_id, token)
        if not isinstance(found, _Reserved):
            return found
    google: GmailSend = state.gmail_send
    email = found.email
    message = message_of(to=email.to, subject=email.subject, text=email.text, copy_to=found.copy_to)
    try:
        sent = await google.send(token.value, message)
    except Exception:  # a defect: it may have left
        sent = SentEmail("uncertain", "uncertain")
    if sent.token_refused and token.connection is not None:
        connections: MailSendingConnections = state.mail_sending
        connections.tokens.forget(ctx.principal.user_id, token.value)
        await connections.to_be_renewed(ctx.principal, token.connection)
    async with organization_transaction(state.engine, ctx.principal, ctx.organization_id) as db:
        return await _record(db, ctx, state, mission_id, found, sent)


async def _token(ctx: OrgContext, state: State) -> _Token:
    connections: MailSendingConnections = state.mail_sending
    if not connections.available:
        return _Token(stop="disabled")
    connection = await connections.current(ctx.principal)
    if connection is None or connection.status != "connected":
        return _Token(stop="not_authorized")
    try:
        refresh = await connections.refresh_token(ctx.principal, connection)
        value = await connections.tokens.get(
            ctx.principal.user_id, connection.connection_id, refresh
        )
    except ReconnectRequired:
        await connections.to_be_renewed(ctx.principal, connection)
        return _Token(stop="not_authorized")
    except ConnectionGone:
        return _Token(stop="not_authorized")
    except DriveError:
        return _Token(stop="unreachable")
    return _Token(connection, value)


async def _reserve(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, token: _Token
) -> _Reserved | EmailBatchView:
    """Step 1. The view of the batch when it ends here."""
    kept, now = await email_batches.find(db, ctx, state, mission_id, lock=True), state.clock.now()
    if kept.status != "sending" or kept.content is None:
        raise refusal("emails_over")
    if kept.current is not None:
        assert kept.claimed_at is not None
        if kept.claimed_at > now - CUT:
            raise refusal("emails_busy")
        return await _end(db, ctx, state, kept, "uncertain")
    if kept.stop_requested:
        return await _end(db, ctx, state, kept, "person")
    if not kept.waiting:
        return await _end(db, ctx, state, kept, None)
    await email_batches.lock_the_day(db, ctx)
    reason = await _why_not(db, ctx, state, kept, token, now)
    if reason is not None:
        return await _end(db, ctx, state, kept, reason)
    assert token.connection is not None
    place = kept.waiting[0]
    email, counted, user_id = kept.content.emails[place], uuid4(), ctx.principal.user_id
    await db.connection.execute(
        insert(_s).values(
            id=counted,
            organization_id=ctx.organization_id,
            user_id=user_id,
            sent_at=now,
            digest=email_batches.trace_of(state, user_id, email),
        )
    )
    states = _with(kept.states, place, "sending")
    await email_batches.change(
        db, kept, states=states, current=place + 1, claimed_at=now, active_at=now
    )
    return _Reserved(
        place, email, counted, token.connection.google_email if kept.copy_to_me else None
    )


async def _why_not(
    db: RequestDb, ctx: OrgContext, state: State, kept: Kept, token: _Token, now: datetime
) -> EmailBatchReason | None:
    """FR-16: all that the confirmation was given on, as it is now."""
    try:
        setting = await email_batches.setting_now(db, ctx, state)
    except OrganizationSuspended:
        return "disabled"
    if setting is None:
        return "disabled"
    if await email_batches.held_back(db, ctx, state, kept) is not None:
        return "access_lost"
    if token.stop is not None:
        return token.stop
    mine = await email_batches.connection_now(db)
    if mine is None or token.connection is None:
        return "not_authorized"
    if mine.connection_id != token.connection.connection_id:
        return "not_authorized"  # given again meanwhile: another account may be behind it
    flags = await email_batches.flags_of(db, ctx, state, kept, setting, mine.google_email)
    if "forbidden" in flags[kept.waiting[0]]:
        return "disabled"
    return "day_limit" if await email_batches.left_today(db, ctx, setting, now) < 1 else None


async def _record(
    db: RequestDb,
    ctx: OrgContext,
    state: State,
    mission_id: UUID,
    reserved: _Reserved,
    sent: SentEmail,
) -> EmailBatchView:
    """Step 3. The batch may have ended meanwhile: what it was told then stays."""
    kept, now = await email_batches.find(db, ctx, state, mission_id, lock=True), state.clock.now()
    if sent.outcome in ("refused", "not_sent"):  # nothing left: the day does not count it
        await db.connection.execute(delete(_s).where(_s.c.id == reserved.counted))
    if kept.status != "sending" or kept.current != reserved.place + 1:
        return await email_batches.view(db, ctx, state, kept)
    states = _with(kept.states, reserved.place, sent.outcome)
    kept = replace(kept, states=tuple(states), current=None, claimed_at=None)
    if sent.stop is not None:
        return await _end(db, ctx, state, kept, sent.stop)
    if not kept.waiting:
        return await _end(db, ctx, state, kept, None)
    if kept.stop_requested:
        return await _end(db, ctx, state, kept, "person")
    await email_batches.change(
        db, kept, states=states, current=None, claimed_at=None, active_at=now
    )
    return await email_batches.view(db, ctx, state, kept)


async def _end(
    db: RequestDb, ctx: OrgContext, state: State, kept: Kept, reason: EmailBatchReason | None
) -> EmailBatchView:
    now = state.clock.now()
    await email_batches.end(db, kept, "finished" if reason is None else "stopped", reason, now)
    return await email_batches.view(
        db, ctx, state, await email_batches.find(db, ctx, state, kept.mission_id)
    )


def _with(states: Sequence[EmailState], place: int, state: EmailState) -> list[EmailState]:
    return [state if n == place else one for n, one in enumerate(states)]
