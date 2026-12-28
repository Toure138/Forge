"""Conversation expiry uses the worker role and one bounded transaction."""

import asyncio
import logging

import pytest
from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.ingestion import conversation_expiry
from app.ingestion.conversation_expiry import expire_batch
from tests.api.test_conversation_reading import seed_rag
from tests.conftest import create_test_worker_engine
from tests.db.conftest import set_context
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import wait_until, worker_in_background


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


def test_failed_pass_retries_next_day(world, monkeypatch: pytest.MonkeyPatch, caplog):
    attempts = []

    async def flaky(engine, *, now, retention_days):
        attempts.append(now)
        if len(attempts) == 1:
            raise RuntimeError("PRIVATE_CONVERSATION_CONTENT")
        return 0

    monkeypatch.setattr(conversation_expiry, "expire_batch", flaky)
    with (
        caplog.at_level(logging.ERROR, logger="forge.ingestion"),
        worker_in_background(world, reader=FakeReader({})),
    ):
        wait_until(lambda: len(attempts) == 1)
        world.clock.advance(days=1)
        wait_until(lambda: len(attempts) == 2)
    assert "PRIVATE_CONVERSATION_CONTENT" not in caplog.text
    assert "error_class=RuntimeError" in caplog.text
