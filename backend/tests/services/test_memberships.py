"""Memberships service under concurrency: « at least one Owner » (FR-28, AC-35)."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import psycopg
import pytest
from sqlalchemy import text

from app.core.authz import Role, permissions_for
from app.core.config import Settings
from app.core.errors import ApiError
from app.db.context import RequestDb
from app.services import audit, invitations, knowledge_bases, memberships, spending
from tests.api.spending import spend
from tests.conftest import RequestDbFactory, settings_for_tests
from tests.db.conftest import NOW, TwoOrgs, insert, insert_user, org_row, set_context
from tests.factories import Person, World
from tests.fakes.catalog import TEST_CATALOG

OWNER_PERMISSIONS = permissions_for(Role.OWNER)


def owners_of(pg_app: psycopg.Connection, org: uuid.UUID) -> set[uuid.UUID]:
    set_context(pg_app, org=org)
    rows = pg_app.execute(
        "SELECT user_id FROM memberships WHERE organization_id = %s AND role = 'owner'", (org,)
    ).fetchall()
    pg_app.commit()
    return {row[0] for row in rows}


@pytest.fixture
def two_owners(two_orgs: TwoOrgs, pg_app: psycopg.Connection) -> tuple[uuid.UUID, uuid.UUID]:
    """Acme with two Owners: Alice (from `two_orgs`) and Bob."""
    bob = insert_user(pg_app, "Bob")
    pg_app.commit()
    set_context(pg_app, org=two_orgs.acme)
    insert(pg_app, "memberships", org_row("memberships", two_orgs.acme, bob))
    pg_app.commit()
    assert owners_of(pg_app, two_orgs.acme) == {two_orgs.alice, bob}
    return two_orgs.alice, bob


@pytest.fixture
def widened_race(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pause each transaction right after it has read (and locked) the Owners, so that the other
    one reaches the same step before anything is written. Without the lock, both read two Owners
    and both demotions go through; with it, the second waits in Postgres for the first."""
    real: Callable[..., Awaitable[set[uuid.UUID]]] = memberships._lock_owners

    async def slow_lock_owners(db: object) -> set[uuid.UUID]:
        owners = await real(db)
        await asyncio.sleep(0.05)
        return owners

    monkeypatch.setattr(memberships, "_lock_owners", slow_lock_owners)


@pytest.mark.usefixtures("widened_race")
async def test_concurrent_owner_demotions_keep_one_owner(
    two_orgs: TwoOrgs,
    two_owners: tuple[uuid.UUID, uuid.UUID],
    request_db_factory: RequestDbFactory,
    pg_app: psycopg.Connection,
) -> None:
    """AC-35: Alice and Bob, both Owners, demote each other at the same time on two connections:
    one demotion succeeds, the other is refused with `last_owner`, exactly one Owner remains."""
    alice, bob = two_owners

    async def demote(actor: uuid.UUID, target: uuid.UUID) -> None:
        async with request_db_factory() as db:
            await db.set_user(actor, f"{actor}@example.com")
            await db.set_organization(two_orgs.acme)
            await memberships.change_role(
                db,
                permissions=OWNER_PERMISSIONS,
                user_id=target,
                role=Role.ADMIN,
                settings=settings_for_tests(),
                catalog=TEST_CATALOG,
                now=NOW,
            )

    results = await asyncio.gather(demote(alice, bob), demote(bob, alice), return_exceptions=True)

    errors = [r for r in results if isinstance(r, BaseException)]
    assert len(errors) == 1, results
    assert isinstance(errors[0], ApiError)
    assert (errors[0].status_code, errors[0].code) == (409, "last_owner")
    remaining = owners_of(pg_app, two_orgs.acme)
    assert len(remaining) == 1
    assert remaining <= {alice, bob}


# --- spec 004, T026: base memberships revoked in the same transaction (FR-9) ---


def kb_memberships(world: World, person: Person) -> dict[uuid.UUID, str]:
    rows = world.query(
        world.acme,
        "SELECT knowledge_base_id, role FROM knowledge_base_members"
        " WHERE organization_id = %s AND user_id = %s",
        world.acme,
        person.id,
    )
    return {row["knowledge_base_id"]: row["role"] for row in rows}


@pytest.mark.parametrize("operation", ["remove", "leave", "demote"])
async def test_kb_revocation_in_same_transaction(
    kb_world: World,
    request_db_factory: RequestDbFactory,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    """FR-9 (plan « Départ de l'organisation »): the base memberships of Eve are revoked in the
    transaction that removes her, lets her leave or makes her a Guest. When that operation fails
    AFTER the revocation (its own audit entry here), everything is undone: her organization role,
    her base memberships and the audit log are as before."""
    world = kb_world
    world.kb("Projets", world.acme, members={world.eve: "owner", world.carole: "reader"})
    memberships_before = kb_memberships(world, world.eve)
    audit_before = world.audit(world.acme)
    revoked_inside: list[int] = []
    real_revoke = knowledge_bases.revoke_all_memberships

    async def spy_revoke(
        db: RequestDb, user_id: uuid.UUID, now: datetime, *, settings: Settings
    ) -> None:
        await real_revoke(db, user_id, now, settings=settings)
        rows = await db.connection.execute(
            text("SELECT count(*) FROM knowledge_base_members WHERE user_id = :u"),
            {"u": user_id},
        )
        revoked_inside.append(rows.scalar_one())

    real_record = audit.record

    async def failing_record(db: RequestDb, **entry: Any) -> int:
        if str(entry["action"]).startswith("member."):
            raise RuntimeError("failure after the revocation")
        return await real_record(db, **entry)

    monkeypatch.setattr(knowledge_bases, "revoke_all_memberships", spy_revoke)
    monkeypatch.setattr(audit, "record", failing_record)
    actor = world.eve if operation == "leave" else world.alice
    settings = settings_for_tests()

    with pytest.raises(RuntimeError, match="after the revocation"):
        async with request_db_factory() as db:
            await db.set_user(actor.id, actor.email)
            await db.set_organization(world.acme)
            owner = permissions_for(Role.OWNER)
            if operation == "remove":
                await memberships.remove(
                    db,
                    permissions=owner,
                    user_id=world.eve.id,
                    settings=settings,
                    catalog=TEST_CATALOG,
                    now=NOW,
                )
            elif operation == "leave":
                await memberships.leave(db, settings=settings, catalog=TEST_CATALOG, now=NOW)
            else:
                await memberships.change_role(
                    db,
                    permissions=owner,
                    user_id=world.eve.id,
                    role=Role.GUEST,
                    settings=settings,
                    catalog=TEST_CATALOG,
                    now=NOW,
                )

    assert revoked_inside == [0]  # the revocation did happen, in that transaction
    assert kb_memberships(world, world.eve) == memberships_before
    assert len(memberships_before) == 2
    assert world.role_of(world.acme, world.eve) == "member"
    assert world.audit(world.acme) == audit_before


# --- spec 013, T019: the spending of a person who left ---


@pytest.mark.parametrize("operation", ["remove", "leave"])
async def test_return_keeps_the_spending_of_the_month(
    kb_world: World, request_db_factory: RequestDbFactory, operation: str
) -> None:
    """Plan « Départs »: Eve leaves Acme with 3 $ spent and a limit of her own, then comes back by
    an invitation. The limit left with her membership; the account of the month is hers again."""
    world = kb_world
    spend(world, world.acme, world.eve, 3_000_000)
    world.set_spending_limit(world.acme, world.eve, 20_000_000)
    actor = world.eve if operation == "leave" else world.alice
    async with request_db_factory() as db:
        await db.set_user(actor.id, actor.email)
        await db.set_organization(world.acme)
        if operation == "leave":
            await memberships.leave(
                db, settings=settings_for_tests(), catalog=TEST_CATALOG, now=world.now
            )
        else:
            await memberships.remove(
                db,
                permissions=OWNER_PERMISSIONS,
                user_id=world.eve.id,
                settings=settings_for_tests(),
                catalog=TEST_CATALOG,
                now=world.now,
            )
    assert world.role_of(world.acme, world.eve) is None
    assert world.spending(world.acme) == {world.eve.id: 3_000_000}

    invitation = world.add_invitation(world.acme, world.eve.email, "member", world.alice)
    async with request_db_factory() as db:
        await db.set_user(world.eve.id, world.eve.email)
        await invitations.accept(db, invitation, now=world.now)

    assert world.spending(world.acme) == {world.eve.id: 3_000_000}
    caps = spending.Caps(10**12, 10**12)
    async with request_db_factory() as db:
        await db.set_user(world.eve.id, world.eve.email)
        await db.set_organization(world.acme)
        mine = await spending.my_account(db, caps=caps, now=world.now)
    # The limit of a Member of the tests' world: never reached, and no longer 20 $.
    assert (mine.used_micros, mine.limit_micros) == (3_000_000, 10**12)
