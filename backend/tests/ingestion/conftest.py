"""Running the ingestion worker in tests (spec 004, T032, T034).

The worker of a test is the real `app.ingestion.worker.Worker`, on a `forge_worker` engine of
`forge_test`, with the world's clock and store and the fake embedder. The reader is either called
in the worker's process (`runner="inline"`, a `FakeReader`), or in a real reading child
(`runner="process"`, a `ReaderFactory` such as `"tests.fakes.reader:create_scripted"`; `spawn`, no
PyTorch). It polls fast (`FAST_POLL_SECONDS`, `FAST_TICK_SECONDS`): every decision is still taken
on the injected clock, never on the time spent. The worker is always closed at the end (its
reading child, if any, stopped): no process survives a test.

- `run_worker_until_idle(world, reader=…)`: process jobs until none can be claimed (or
  `max_jobs`), then return how many were processed;
- `worker_session(world, reader=…)`: the same worker, on the same event loop, for several steps
  (`until_idle`, `process_one`): its reading child lives across them;
- `worker_in_background(world, reader=…)`: the worker's loop (`Worker.run`) in a thread, stopped
  and joined at the end of the `with` block (it yields the worker), for the cases where the test
  acts while a document is being read;
- `wait_until(predicate)`: poll a condition (at most a few seconds of real time).

These are plain functions, importable from other test packages (`tests/api`).
"""

import asyncio
import threading
import time
from collections.abc import Callable, Coroutine, Iterator, Mapping
from contextlib import contextmanager
from typing import Any, TypeVar

from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.ingestion.embedder import Embedder
from app.ingestion.reader import DocumentReader
from app.ingestion.reader_process import ReaderFactory
from app.ingestion.worker import Worker
from tests.conftest import create_test_worker_engine, settings_for_tests
from tests.factories import World

FAST_POLL_SECONDS = 0.02
FAST_TICK_SECONDS = 0.01
JOIN_TIMEOUT_SECONDS = 30

T = TypeVar("T")


def build_worker(
    world: World,
    engine: Any,
    *,
    reader: DocumentReader | ReaderFactory,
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


class WorkerSession:
    """One worker on one event loop (`asyncio.Runner`), driven step by step by the test."""

    def __init__(self, runner: asyncio.Runner, worker: Worker) -> None:
        self._runner = runner
        self.worker = worker

    def run(self, coroutine: Coroutine[Any, Any, T]) -> T:
        return self._runner.run(coroutine)

    def process_one(self) -> bool:
        return self.run(self.worker.process_one())

    def until_idle(self, max_jobs: int | None = None) -> int:
        """Process jobs until none can be claimed (or `max_jobs`); returns how many."""
        processed = 0
        while max_jobs is None or processed < max_jobs:
            if not self.process_one():
                break
            processed += 1
        return processed


@contextmanager
def worker_session(
    world: World,
    *,
    reader: DocumentReader | ReaderFactory,
    embedder: Embedder | None = None,
    runner: str = "inline",
    settings: Mapping[str, Any] | None = None,
) -> Iterator[WorkerSession]:
    """A worker for several steps; closed (reading child stopped) and its engine disposed after
    the block."""
    with asyncio.Runner(loop_factory=selector_loop_factory) as loop:

        async def build() -> Worker:
            engine = create_test_worker_engine(poolclass=NullPool)
            return build_worker(
                world, engine, reader=reader, embedder=embedder, runner=runner, settings=settings
            )

        worker = loop.run(build())
        try:
            yield WorkerSession(loop, worker)
        finally:
            loop.run(worker.aclose())
            loop.run(worker.engine.dispose())


def run_worker_until_idle(
    world: World,
    *,
    reader: DocumentReader | ReaderFactory,
    embedder: Embedder | None = None,
    runner: str = "inline",
    settings: Mapping[str, Any] | None = None,
    max_jobs: int | None = None,
) -> int:
    """Process jobs, one at a time, until no job can be claimed (or `max_jobs` were processed).
    Returns the number of jobs processed."""
    with worker_session(
        world, reader=reader, embedder=embedder, runner=runner, settings=settings
    ) as session:
        return session.until_idle(max_jobs)


@contextmanager
def worker_in_background(
    world: World,
    *,
    reader: DocumentReader | ReaderFactory,
    embedder: Embedder | None = None,
    runner: str = "inline",
    settings: Mapping[str, Any] | None = None,
) -> Iterator[Worker]:
    """The worker's loop in a thread for the duration of the block (yields the worker); stopped,
    closed and joined after it (an exception that escaped the loop fails the test)."""
    stop = threading.Event()
    built = threading.Event()
    holder: list[Worker] = []
    escaped: list[BaseException] = []

    async def loop() -> None:
        engine = create_test_worker_engine(poolclass=NullPool)
        try:
            worker = build_worker(
                world, engine, reader=reader, embedder=embedder, runner=runner, settings=settings
            )
            holder.append(worker)
            built.set()
            try:
                await worker.run(stop=stop.is_set)
            finally:
                await worker.aclose()
        finally:
            await engine.dispose()

    def target() -> None:
        try:
            asyncio.run(loop(), loop_factory=selector_loop_factory)
        except BaseException as exc:  # reported to the test below
            escaped.append(exc)
        finally:
            built.set()

    thread = threading.Thread(target=target, name="test-ingestion-worker", daemon=True)
    thread.start()
    built.wait(JOIN_TIMEOUT_SECONDS)
    try:
        if not holder:
            raise AssertionError(f"the background worker was not built: {escaped!r}")
        yield holder[0]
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
