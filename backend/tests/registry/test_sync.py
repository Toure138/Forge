"""The local copy: asked, then once a day, whole or not at all (spec 054, AC-1, AC-2, AC-5)."""

import asyncio
import logging
from typing import Any

import pytest

from app.core.aio import selector_loop_factory
from app.registry.reading import RegistryError
from app.registry.sync import run_if_due
from tests.conftest import create_test_worker_engine
from tests.factories import World
from tests.fakes.reader import FakeReader
from tests.fakes.registry import FakeRegistry, entry
from tests.ingestion.conftest import worker_session
from tests.registry.test_reading import resolver

A, B, C = "com.example/a", "com.example/b", "com.example/c"


def ask(world: World) -> None:
    world.worker_execute(
        world.acme,
        "UPDATE registry_state SET requested_at = %s",
        world.clock.now(),
    )


@pytest.fixture
def asked(world: World, pg_owner: Any) -> World:
    pg_owner.execute("INSERT INTO registry_state (requested_at) VALUES (%s)", (world.clock.now(),))
    pg_owner.commit()
    return world


def run(world: World, fake: FakeRegistry) -> int | None:
    async def once() -> int | None:
        engine = create_test_worker_engine()
        try:
            return await run_if_due(engine, fake.client(resolver=resolver()), world.clock)
        finally:
            await engine.dispose()

    return asyncio.run(once(), loop_factory=selector_loop_factory)


def rows(world: World) -> dict[str, tuple[str, str]]:
    found = world.worker_query(world.acme, "SELECT name, version, status FROM registry_servers")
    return {row["name"]: (row["version"], row["status"]) for row in found}


def state(world: World) -> dict[str, Any]:
    [row] = world.worker_query(world.acme, "SELECT * FROM registry_state")
    return row


def test_nothing_is_read_before_someone_asks(world: World) -> None:
    fake = FakeRegistry()
    assert run(world, fake) is None and fake.requests == []


def test_whole_then_only_what_changed(asked: World) -> None:
    """AC-1, AC-5."""
    world, started = asked, asked.clock.now()
    program = entry("com.example/program", url=None)
    fake = FakeRegistry([entry(A), entry(B, url="https://b.example.com/mcp"), entry(C), program])
    assert run(world, fake) == 4
    assert rows(world) == {name: ("1.0.0", "active") for name in (A, B, C)}
    first = state(world)
    assert (first["left_out"], first["succeeded_at"]) == (1, started)
    assert first["requested_at"] is first["started_at"] is first["problem"] is None

    assert run(world, fake) is None  # not twice the same day
    world.clock.advance(days=1)
    later = world.clock.now().isoformat()
    fake.entries = [
        entry(A, version="2.0.0", updated=later),
        entry(B, status="deleted", updated=later),
        entry(C),
    ]
    fake.requests.clear()
    assert run(world, fake) == 2
    assert "updated_since" in fake.asked()[0]
    assert rows(world) == {
        A: ("2.0.0", "active"),
        B: ("1.0.0", "deleted"),
        C: ("1.0.0", "active"),
    }
    assert state(world)["left_out"] == 1


def test_read_whole_again_a_month_later(asked: World) -> None:
    """Its data may be lost: what is no longer there is withdrawn."""
    world = asked
    run(world, FakeRegistry([entry(A), entry(B)]))
    world.clock.advance(days=30)
    fake = FakeRegistry([entry(B)])
    run(world, fake)
    assert "updated_since" not in fake.asked()[0]
    assert rows(world) == {A: ("1.0.0", "deleted"), B: ("1.0.0", "active")}


def test_a_failure_leaves_the_copy(asked: World) -> None:
    """AC-2: the second page is unreadable."""
    world, done = asked, asked.clock.now()
    run(world, FakeRegistry([entry(A)]))
    world.clock.advance(days=1)
    later = world.clock.now().isoformat()
    many = [entry(name, version="9", updated=later) for name in (A, B, C)]
    with pytest.raises(RegistryError, match="unreadable"):
        run(world, FakeRegistry(many, broken_page=1))
    assert rows(world) == {A: ("1.0.0", "active")}
    failed = state(world)
    assert (failed["succeeded_at"], failed["problem"]) == (done, "unreadable")
    assert failed["started_at"] is None

    fake = FakeRegistry(many)
    assert run(world, fake) is None  # not again and again
    ask(world)
    assert run(world, fake) == 3
    assert state(world)["problem"] is None
    # From the last copy that worked, not from the failure.
    assert fake.asked()[0]["updated_since"] < done.isoformat()


def test_one_worker_at_a_time(asked: World) -> None:
    world, fake = asked, FakeRegistry()
    world.worker_execute(world.acme, "UPDATE registry_state SET started_at = %s", world.clock.now())
    assert run(world, fake) is None and fake.requests == []
    world.clock.advance(minutes=30)  # it was killed
    assert run(world, fake) == 1


@pytest.mark.parametrize("broken", [False, True])
def test_the_worker_does_it_beside_its_jobs(
    asked: World, caplog: pytest.LogCaptureFixture, broken: bool
) -> None:
    """What it writes in the log: a number, or the kind of the failure."""
    fake = FakeRegistry([entry(A), entry(B)], failures=[b"not a page"] if broken else [])
    caplog.set_level(logging.INFO)
    with worker_session(asked, reader=FakeReader({})) as session:
        worker, stopping = session.worker, asyncio.Event()
        worker.registry = fake.client(resolver=resolver())

        async def one_pass() -> None:
            copying = asyncio.create_task(worker._copy_registry(stopping))
            async with asyncio.timeout(20):
                while "registry_cop" not in caplog.text:  # noqa: ASYNC110 (no event to wait for)
                    await asyncio.sleep(0.02)
            stopping.set()
            await copying

        session.run(one_pass())
    assert len(rows(asked)) == (0 if broken else 2)
    assert ("registry_copy_error" in caplog.text) is broken
    assert A not in caplog.text and "example.com" not in caplog.text
