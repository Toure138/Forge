"""The worker closes the support accesses that are over (spec 031, FR-6, FR-8, FR-13; AC-6): beside
its other passes, at the date they were to end, told to the organization alone."""

import logging
from datetime import timedelta
from typing import Any

import pytest

from app.ingestion import support_end
from tests.factories import World
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import worker_session
from tests.ingestion.test_worker import records
from tests.support import Support, told


def rows(world: World) -> list[tuple[Any, ...]]:
    return [
        (r["status"], r["end_reason"], r["ended_at"])
        for r in world.query(
            world.acme,
            "SELECT status, end_reason, ended_at FROM support_requests ORDER BY created_at",
        )
    ]


def test_the_worker_closes_what_is_over(world: World, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="forge.ingestion")
    support = Support(world)
    support.opened(hours=1)
    until = world.now + timedelta(hours=1)
    with worker_session(world, reader=FakeReader({}), settings=support.settings) as session:
        session.run(session.worker._end_support())
        assert rows(world) == [("open", None, None)]
        world.clock.advance(hours=1, minutes=4)
        session.run(session.worker._end_support())
        assert rows(world) == [("ended", "expired", until)]
        support.opened()
        assert len(told(world, world.acme)) == 5
        # Told once, whatever the number of passes.
        session.run(session.worker._end_support())
    with worker_session(world, reader=FakeReader({})) as session:  # nobody is designated any more
        session.run(session.worker._end_support())
    assert rows(world)[1] == ("ended", "operator_removed", world.now)
    person = {"user_id": str(support.omar.id)}
    assert [entry for entry in told(world, world.acme) if entry[0] == "ended"] == [
        ("ended", None, person | {"reason": "expired"}),
        ("ended", None, person | {"reason": "operator_removed"}),
    ]
    assert told(world, world.globex) == []


def test_a_failure_stops_nothing_else(
    world: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any, **__: Any) -> int:
        raise RuntimeError("omar@forge.test")

    monkeypatch.setattr(support_end, "end_support_accesses", broken)
    with worker_session(world, reader=FakeReader({})) as session:
        session.run(session.worker._end_support())
    (told_once,) = records(caplog, "support_end_error")
    assert "error_class=RuntimeError" in told_once.getMessage()
    assert "omar" not in caplog.text
