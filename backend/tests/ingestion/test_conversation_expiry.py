"""Conversation expiry uses the worker role and one bounded transaction."""

import asyncio

from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.ingestion.conversation_expiry import expire_batch
from tests.api.test_conversation_reading import seed_rag
from tests.conftest import create_test_worker_engine
from tests.db.conftest import set_context


def test_expiry_erases_old_conversations_and_keeps_recent(world):
    old = seed_rag(world, 1)
    world.clock.advance(days=2)
    recent = seed_rag(world, 1)
    world.clock.advance(days=364)

    async def expire():
        engine = create_test_worker_engine(poolclass=NullPool)
        try:
            return await expire_batch(engine, now=world.clock.now(), retention_days=365)
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=selector_loop_factory) as runner:
        assert runner.run(expire()) == 1
        assert runner.run(expire()) == 0

    set_context(world.conn, org=world.acme, user=world.carole.id)
    rows = world.conn.execute("SELECT id FROM conversations").fetchall()
    world.conn.commit()
    assert [row[0] for row in rows] == [recent]
    assert old != recent
