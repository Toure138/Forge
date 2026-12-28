import uuid
from datetime import timedelta

import pytest
from sqlalchemy import insert, select

from app.core.authz import OrgContext, Role, permissions_for
from app.core.errors import ApiError
from app.db import tables
from app.services import conversations
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.services.test_drive_access import principal_of
from tests.services.test_search import as_user


async def test_visible_by_role_and_expiration(world, request_db_factory):
    now = world.clock.now()
    person = world.carole
    async with request_db_factory() as db:
        await as_user(db, person, world.acme)
        recent = await conversations.create(
            db, "assistant", DEFAULT_MODEL_ID, now - timedelta(days=364)
        )
        old = await conversations.create(
            db, "assistant", DEFAULT_MODEL_ID, now - timedelta(days=366)
        )
        boundary = await conversations.create(
            db, "assistant", DEFAULT_MODEL_ID, now - timedelta(days=365)
        )
        configured = await conversations.create(db, "configured", DEFAULT_MODEL_ID, now)
        await db.connection.commit()
    async with request_db_factory() as db:
        await as_user(db, person, world.acme)
        ctx = OrgContext(
            principal_of(person), world.acme, "Acme", Role.MEMBER, permissions_for(Role.MEMBER)
        )
        c = tables.conversations
        ids = set(
            (
                await db.connection.execute(
                    select(c.c.id).where(conversations.visible(ctx, now, 365))
                )
            ).scalars()
        )
        assert ids == {recent, configured}
        guest = OrgContext(
            principal_of(person), world.acme, "Acme", Role.GUEST, permissions_for(Role.GUEST)
        )
        assert set(
            (
                await db.connection.execute(
                    select(c.c.id).where(conversations.visible(guest, now, 365))
                )
            ).scalars()
        ) == {configured}
        for thread in (old, boundary):
            with pytest.raises(ApiError) as error:
                await conversations.find(
                    db, thread, "assistant", ctx=ctx, now=now, retention_days=365
                )
            assert error.value.code == "conversation_not_found"
        with pytest.raises(ApiError) as error:
            await conversations.open_citation(
                db, ctx, old, uuid.uuid4(), 1, now=now, retention_days=365
            )
        assert error.value.code == "conversation_not_found"


async def test_listed_requires_a_kept_exchange(world, request_db_factory):
    now = world.clock.now()
    person = world.carole
    ctx = OrgContext(
        principal_of(person), world.acme, "Acme", Role.MEMBER, permissions_for(Role.MEMBER)
    )
    async with request_db_factory() as db:
        await as_user(db, person, world.acme)
        empty = await conversations.create(db, "rag", DEFAULT_MODEL_ID, now)
        kept = await conversations.create(db, "rag", DEFAULT_MODEL_ID, now)
        discarded = await conversations.create(db, "rag", DEFAULT_MODEL_ID, now)
        for thread, ignored in ((kept, False), (discarded, True)):
            await db.connection.execute(
                insert(tables.conversation_messages).values(
                    id=uuid.uuid4(),
                    organization_id=world.acme,
                    user_id=person.id,
                    conversation_id=thread,
                    seq=0,
                    role="assistant",
                    content="answer",
                    outcome="no_source",
                    citations=[],
                    created_at=now,
                    discarded=ignored,
                )
            )
        ids = set(
            (
                await db.connection.execute(
                    select(tables.conversations.c.id).where(conversations.listed(ctx, now, 365))
                )
            ).scalars()
        )
        assert ids == {kept}
        assert empty not in ids and discarded not in ids
