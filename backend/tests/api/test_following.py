"""A run that goes on without its pages (spec 059, T002; AC-3, AC-4, AC-8), without a database."""

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator

import anyio
import pytest

from app.api.events import sse
from app.api.following import Event, FollowedRun, RunsAtWork

CUT = (sse("error", {"code": "mission_stopped"}), sse("done", {}))


class Probe:
    """A run whose events are given by the test."""

    def __init__(self, fails: bool = False) -> None:
        self.given: asyncio.Queue[Event | None] = asyncio.Queue()
        self.ends = 0
        self._fails = fails
        self.run = FollowedRun(self._events(), self._end, CUT)
        self.at_work, self.id = RunsAtWork(), uuid.uuid4()

    async def _events(self) -> AsyncGenerator[Event]:
        while (event := await self.given.get()) is not None:
            yield event

    async def _end(self) -> None:
        await asyncio.sleep(0)
        self.ends += 1
        if self._fails:
            raise RuntimeError("SECRET")

    def start(self) -> None:
        self.at_work.start(self.id, self.run)

    def tell(self, *events: Event | None) -> None:
        for event in events:
            self.given.put_nowait(event)

    async def read(self) -> list[Event]:
        with anyio.fail_after(5):
            return [event async for event in self.run.follow()]


def step(n: int) -> Event:
    return sse("step", {"task": n})


async def test_every_page_gets_everything_from_the_start() -> None:
    probe = Probe()
    probe.start()
    first = asyncio.create_task(probe.read())
    probe.tell(step(0), step(1))
    await asyncio.sleep(0.01)
    assert probe.run.is_followed
    second = asyncio.create_task(probe.read())
    await asyncio.sleep(0.01)
    first.cancel()  # its page is closed
    await asyncio.wait({first})
    probe.tell(step(2), None)
    assert await second == [step(0), step(1), step(2)]
    assert not probe.run.is_followed
    assert (probe.ends, probe.at_work.get(probe.id)) == (1, None)


async def test_what_was_asked_is_forgotten_once_it_is_over() -> None:
    """AC-4: one that still waits comes back whole; one that is over left the memory."""
    probe = Probe()
    asked = [sse("sending", {"sending_id": str(n), "texts": [f"SECRET {n}"]}) for n in range(2)]
    over = sse("sending_over", {"sending_id": "0"})
    probe.start()
    probe.tell(step(0), asked[0], over, asked[1])
    await asyncio.sleep(0.01)
    assert "SECRET 0" not in str(vars(probe.run))
    page = asyncio.create_task(probe.read())
    await asyncio.sleep(0.01)
    probe.tell(None)
    assert await page == [step(0), over, asked[1]]


@pytest.mark.parametrize("when", ["at once", "at work"])
async def test_a_server_that_stops_writes_every_end(when: str) -> None:
    """AC-8: once each, and whoever follows is told."""
    probe = Probe()
    probe.start()
    page = asyncio.create_task(probe.read())
    if when == "at work":
        probe.tell(step(0))
        await asyncio.sleep(0.01)
    await asyncio.gather(probe.at_work.close(), probe.at_work.stop(probe.id))
    assert (await page)[-2:] == list(CUT)
    assert (probe.ends, probe.at_work.get(probe.id)) == (1, None)
    await probe.at_work.stop(probe.id)
    assert probe.ends == 1


async def test_an_end_that_fails_lets_the_pages_go(caplog: pytest.LogCaptureFixture) -> None:
    probe = Probe(fails=True)
    with caplog.at_level(logging.ERROR, logger="forge.agents"):
        probe.start()
        probe.tell(step(0), None)
        assert await probe.read() == [step(0)]
    assert "RuntimeError" in caplog.text and "SECRET" not in caplog.text
