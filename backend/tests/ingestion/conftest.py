"""Running the ingestion worker in tests (spec 004, T032).

The worker of a test is the real `app.ingestion.worker.Worker`, on a `forge_worker` engine of
`forge_test`, with the world's clock and store, the fake reader and the fake embedder, the reader
called in the worker's process (`runner="inline"`; the reading child comes with T034). It polls
fast (`FAST_POLL_SECONDS`, `FAST_TICK_SECONDS`): every decision is still taken on the injected
clock, never on the time spent.

- `run_worker_until_idle(world, reader=…)`: process jobs until none can be claimed (or
  `max_jobs`), then return how many were processed;
- `worker_in_background(world, reader=…)`: the worker's loop (`Worker.run`) in a thread, stopped
  and joined at the end of the `with` block, for the cases where the test acts while a document
  is being read (blocked fake reader);
- `wait_until(predicate)`: poll a condition (at most a few seconds of real time).

These are plain functions, importable from other test packages (`tests/api`).
"""

import asyncio
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.ingestion.embedder import Embedder
from app.ingestion.reader import DocumentReader
from app.ingestion.worker import Worker
from tests.conftest import create_test_worker_engine, settings_for_tests
from tests.factories import World

FAST_POLL_SECONDS = 0.02
FAST_TICK_SECONDS = 0.01
JOIN_TIMEOUT_SECONDS = 30


def build_worker(
    world: World,
    engine: Any,
    *,
    reader: DocumentReader,
    embedder: Embedder | None = None,
    runner: str = "inline",
    settings: Mapping[str, Any] | None = None,
) -> Worker:
    assert world.store is not None
    return Worker(
        engine=engine,
        store=world.store,
        reader=reader,
        embedder=embedder if embedder is not None else world.embedder,
        settings=settings_for_tests(**dict(settings or {})),
        clock=world.clock,
        runner=runner,  # type: ignore[arg-type]
        poll_seconds=FAST_POLL_SECONDS,
        tick_seconds=FAST_TICK_SECONDS,
    )


def run_worker_until_idle(
    world: World,
    *,
    reader: DocumentReader,
    embedder: Embedder | None = None,
    runner: str = "inline",
    settings: Mapping[str, Any] | None = None,
    max_jobs: int | None = None,
) -> int:
    """Process jobs, one at a time, until no job can be claimed (or `max_jobs` were processed).
    Returns the number of jobs processed."""

    async def run() -> int:
        engine = create_test_worker_engine(poolclass=NullPool)
        try:
            worker = build_worker(
                world, engine, reader=reader, embedder=embedder, runner=runner, settings=settings
            )
            processed = 0
            while max_jobs is None or processed < max_jobs:
                if not await worker.process_one():
                    break
                processed += 1
            return processed
        finally:
            await engine.dispose()

    return asyncio.run(run(), loop_factory=selector_loop_factory)


@contextmanager
def worker_in_background(
    world: World,
    *,
    reader: DocumentReader,
    embedder: Embedder | None = None,
    runner: str = "inline",
    settings: Mapping[str, Any] | None = None,
) -> Iterator[None]:
    """The worker's loop in a thread for the duration of the block; stopped and joined after it
    (an exception that escaped the loop fails the test)."""
    stop = threading.Event()
    escaped: list[BaseException] = []

    async def loop() -> None:
        engine = create_test_worker_engine(poolclass=NullPool)
        try:
            worker = build_worker(
                world, engine, reader=reader, embedder=embedder, runner=runner, settings=settings
            )
            await worker.run(stop=stop.is_set)
        finally:
            await engine.dispose()

    def target() -> None:
        try:
            asyncio.run(loop(), loop_factory=selector_loop_factory)
        except BaseException as exc:  # reported to the test below
            escaped.append(exc)

    thread = threading.Thread(target=target, name="test-ingestion-worker", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(JOIN_TIMEOUT_SECONDS)
    assert not thread.is_alive(), "the background worker did not stop"
    if escaped:
        raise escaped[0]


def wait_until(predicate: Callable[[], bool], *, timeout: float = 10.0) -> None:
    """Poll `predicate` every 20 ms; fail after `timeout` seconds of real time."""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"condition not met within {timeout} s")
        time.sleep(0.02)
