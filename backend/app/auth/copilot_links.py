"""The links between a browser and a person, for the copilot (spec 042, ADR-0027; FR-16 to FR-18).

A link is created by a signed-in person, who confirms it in Forge, with the `challenge` that the
extension made (SHA-256 of a secret it keeps, S256). It gives a code, valid once and for two
minutes, that the extension exchanges, with its secret, for a token: the only thing the browser
keeps. The database holds the SHA-256 of both, never them.

A link opens the routes of the copilot only (`authz.require_copilot`), and carries no right: the
organization and the role are read at each request. It ends when its person cuts it, or after 30
days without use. `copilot_links` is global (no RLS), like `sessions`: every query targets one hash
or filters the person.

Every date comes from the caller, never from SQL `now()`.
"""

import base64
import binascii
import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, delete, func, insert, not_, or_, select, text, update

from app.auth.people import Principal
from app.auth.sessions import hash_token, new_token
from app.core.security_log import LinkRejectionReason
from app.db import tables
from app.db.context import RequestDb

CODE_TTL: Final = timedelta(minutes=2)
IDLE_TIMEOUT: Final = timedelta(days=30)
MAX_LINKS: Final = 5
# The last use is written at most this often.
TOUCH_EVERY: Final = timedelta(minutes=5)

# One creation at a time per person: two of them cannot both take the last place.
_LOCK_PERSON: Final = text("SELECT pg_advisory_xact_lock(:key)")


class TooManyLinks(Exception):
    """The person already has `MAX_LINKS` links."""


@dataclass(frozen=True)
class NewLink:
    id: UUID
    code: str
    expires_at: datetime


@dataclass(frozen=True)
class LinkInfo:
    id: UUID
    name: str
    created_at: datetime
    last_used_at: datetime
    may_act: bool = False


@dataclass(frozen=True)
class ValidLink:
    id: UUID
    principal: Principal
    last_used_at: datetime
    may_act: bool = False


@dataclass(frozen=True)
class LinkRejection:
    reason: LinkRejectionReason
    user_id: UUID | None


def challenge_bytes(challenge: str) -> bytes:
    """The 32 bytes of a challenge written in base64url without padding; `ValueError` otherwise."""
    try:
        decoded = base64.b64decode(challenge + "=", altchars=b"-_", validate=True)
    except binascii.Error:
        raise ValueError("not a challenge") from None
    if len(decoded) != 32:
        raise ValueError("not a challenge")
    return decoded


def _alive(now: datetime) -> ColumnElement[bool]:
    k = tables.copilot_links
    return and_(
        k.c.revoked_at.is_(None),
        or_(
            and_(k.c.token_hash.is_(None), k.c.code_expires_at > now),
            k.c.last_used_at > now - IDLE_TIMEOUT,
        ),
    )


async def create(
    db: RequestDb,
    user_id: UUID,
    *,
    name: str,
    challenge: bytes,
    now: datetime,
    may_act: bool = False,
) -> NewLink:
    """A link that waits for its extension. The person's ended links are erased first. `may_act`
    (spec 043): confirmed with it, and never given to a link that exists."""
    k = tables.copilot_links
    key = int.from_bytes(user_id.bytes[8:], "big", signed=True)
    await db.connection.execute(_LOCK_PERSON, {"key": key})
    await db.connection.execute(delete(k).where(k.c.user_id == user_id, not_(_in_use(now))))
    count = (
        await db.connection.execute(
            select(func.count()).select_from(k).where(k.c.user_id == user_id)
        )
    ).scalar_one()
    if count >= MAX_LINKS:
        raise TooManyLinks
    link = NewLink(uuid4(), new_token(), now + CODE_TTL)
    await db.connection.execute(
        insert(k).values(
            id=link.id,
            user_id=user_id,
            name=name,
            challenge=challenge,
            code_hash=hash_token(link.code),
            code_expires_at=link.expires_at,
            created_at=now,
            may_act=may_act,
        )
    )
    return link


def _in_use(now: datetime) -> ColumnElement[bool]:
    # `last_used_at` is null while the link waits: a null condition must not keep a dead row.
    return func.coalesce(_alive(now), False)


async def claim(
    db: RequestDb, *, code: str, verifier: str, now: datetime
) -> tuple[UUID, str] | None:
    """(person, token) for a code used once, in time, by whoever holds the secret of its
    challenge; None otherwise, whatever is wrong. A single conditional UPDATE: of two requests at
    once, one gets a token."""
    k = tables.copilot_links
    token = new_token()
    statement = (
        update(k)
        .where(k.c.code_hash == hash_token(code))
        .where(k.c.challenge == hashlib.sha256(verifier.encode("ascii")).digest())
        .where(k.c.token_hash.is_(None))
        .where(k.c.revoked_at.is_(None))
        .where(k.c.code_expires_at > now)
        .values(token_hash=hash_token(token), claimed_at=now, last_used_at=now)
        .returning(k.c.user_id)
    )
    user_id = (await db.connection.execute(statement)).scalar_one_or_none()
    return None if user_id is None else (user_id, token)


async def load_valid(db: RequestDb, token: str, *, now: datetime) -> ValidLink | LinkRejection:
    k, u = tables.copilot_links, tables.users
    statement = (
        select(
            k.c.id,
            k.c.last_used_at,
            k.c.revoked_at,
            k.c.may_act,
            u.c.id.label("user_id"),
            u.c.email,
            u.c.email_normalized,
            u.c.name,
            u.c.picture_url,
        )
        .join(u, u.c.id == k.c.user_id)
        .where(k.c.token_hash == hash_token(token))
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        return LinkRejection("unknown", None)
    if row.revoked_at is not None:
        return LinkRejection("revoked", row.user_id)
    if now >= row.last_used_at + IDLE_TIMEOUT:
        return LinkRejection("idle_expired", row.user_id)
    principal = Principal(row.user_id, row.email, row.email_normalized, row.name, row.picture_url)
    return ValidLink(row.id, principal, row.last_used_at, row.may_act)


async def touch(db: RequestDb, link: ValidLink, *, now: datetime) -> None:
    if now < link.last_used_at + TOUCH_EVERY:
        return
    k = tables.copilot_links
    await db.connection.execute(update(k).where(k.c.id == link.id).values(last_used_at=now))


async def list_mine(db: RequestDb, user_id: UUID, *, now: datetime) -> list[LinkInfo]:
    """The links in use of the person, the last created first."""
    k = tables.copilot_links
    statement = (
        select(k.c.id, k.c.name, k.c.created_at, k.c.last_used_at, k.c.may_act)
        .where(k.c.user_id == user_id, k.c.token_hash.is_not(None), _alive(now))
        .order_by(k.c.created_at.desc(), k.c.id)
    )
    rows = (await db.connection.execute(statement)).all()
    return [
        LinkInfo(row.id, row.name, row.created_at, row.last_used_at, row.may_act) for row in rows
    ]


async def revoke(db: RequestDb, user_id: UUID, link_id: UUID, *, now: datetime) -> bool:
    """Cut one link of the person; False if it is not theirs, or is already cut."""
    k = tables.copilot_links
    changed = await db.connection.execute(
        update(k)
        .where(k.c.id == link_id, k.c.user_id == user_id, k.c.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return changed.rowcount == 1
