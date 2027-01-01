"""Runs that go on without the page that started them (spec 059, ADR-0046).

A `FollowedRun` advances in a task of this process, which belongs to no request: a page that goes
away changes nothing, and one that comes back gets what was told before it, then the rest. What was
told stays in memory, until the end of the run only. It may hold texts that are shown to the person
and written nowhere: a question about what may leave (`sending`) is forgotten as soon as it is over.

`RunsAtWork` holds those of the application, by the id of their row; the routes give them to their
own person only. The lifespan closes it before the database: each run is cut, and its end written.
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import aclosing
from typing import Any
from uuid import UUID

from sse_starlette.sse import EventSourceResponse
from starlette.types import Receive, Scope, Send

from app.core.aio import whatever_happens

logger = logging.getLogger("forge.agents")

Event = dict[str, str]


class FollowedRun:
    """`end` is called once, when `events` are over, whatever happened to them. `cut`: what is told
    instead of the rest when the run is cut."""

    def __init__(
        self,
        events: AsyncGenerator[Event],
        end: Callable[[], Coroutine[Any, Any, None]],
        cut: tuple[Event, ...],
    ) -> None:
        self._events, self._end, self._cut = events, end, cut
        self._told: list[Event | None] = []  # None: forgotten
        self._news = asyncio.Event()  # another one each time
        self._over = False
        self._task: asyncio.Task[None] | None = None
        self._then: Callable[[], None] = lambda: None
        self._followers = 0

    @property
    def is_followed(self) -> bool:
        """Whether a page of the person receives it now."""
        return self._followers > 0

    def start(self, then: Callable[[], None]) -> None:
        self._then = then
        self._task = asyncio.create_task(self._advance())

    async def stop(self) -> None:
        """Cut it, with the call to the model in progress, and wait for its end to be written. Only
        once: LangGraph gives up before it stops that call if it is cancelled again."""
        task = self._task
        if task is None or task is asyncio.current_task():
            return
        if not self._over and task.cancelling() == 0:
            task.cancel()
        await asyncio.wait({task})
        if not self._over:  # cut before its first step: nothing of `_advance` ran
            await self._events.aclose()
            await self._end()
            self._close(self._cut)

    async def follow(self) -> AsyncGenerator[Event]:
        at = 0
        self._followers += 1
        try:
            while True:
                while at < len(self._told):
                    event = self._told[at]
                    at += 1
                    if event is not None:
                        yield event
                if self._over:
                    return
                await self._news.wait()
        finally:
            self._followers -= 1

    async def _advance(self) -> None:
        last: tuple[Event, ...] = ()
        try:
            try:
                async with aclosing(self._events) as events:
                    async for event in events:
                        self._tell(event)
            finally:
                await whatever_happens(self._end())
        except asyncio.CancelledError:  # by `stop`, or by a server that stops: this task is ours
            last = self._cut
        except Exception as error:  # an end that could not be written; never its text
            logger.error("followed_run_error exception=%s", type(error).__name__)
        finally:
            self._close(last)

    def _close(self, last: tuple[Event, ...]) -> None:
        for event in last:
            self._tell(event)
        self._over = True
        self._wake()
        self._then()

    def _tell(self, event: Event) -> None:
        if event["event"] == "sending_over":
            over = json.loads(event["data"])["sending_id"]
            for at, told in enumerate(self._told):
                if (
                    told is not None
                    and told["event"] == "sending"
                    and json.loads(told["data"])["sending_id"] == over
                ):
                    self._told[at] = None
        self._told.append(event)
        self._wake()

    def _wake(self) -> None:
        news, self._news = self._news, asyncio.Event()
        news.set()


class RunsAtWork:
    def __init__(self) -> None:
        self._runs: dict[UUID, FollowedRun] = {}

    def start(self, run_id: UUID, run: FollowedRun) -> None:
        def over() -> None:
            self._runs.pop(run_id, None)

        self._runs[run_id] = run
        run.start(over)

    def get(self, run_id: UUID) -> FollowedRun | None:
        """Of whom it is, is for the caller to know."""
        return self._runs.get(run_id)

    async def stop(self, run_id: UUID) -> None:
        """Nothing if it is over."""
        if (run := self._runs.get(run_id)) is not None:
            await run.stop()

    async def close(self) -> None:
        await asyncio.gather(*(run.stop() for run in list(self._runs.values())))


class FollowingResponse(EventSourceResponse):
    """A run, from its first event. `start`: called before anything is sent, even if the page is
    gone: the transaction of the request is then committed."""

    def __init__(self, run: FollowedRun, start: Callable[[], None] | None = None) -> None:
        self._start = start
        super().__init__(run.follow())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._start is not None:
            self._start()
        await super().__call__(scope, receive, send)
