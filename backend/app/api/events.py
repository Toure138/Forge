"""What the runs of the agents share (`routes/agents.py`, `analysis_runs.py`): the form of an SSE
event, the model of a conversation, the messages of the errors of every agent, the account that
pays for the calls, and the end of a run, which is written whatever happens."""

import asyncio
import json
import traceback
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine, Sequence
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import Any, Final
from uuid import UUID

from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import State
from starlette.types import Receive, Scope, Send

from app.core.aio import whatever_happens
from app.core.authz import OrgContext
from app.core.llm import ModelEntry
from app.schemas.models import ModelRef
from app.schemas.spending import SpendingRefusal
from app.services import drive_access
from app.services.attached_tables import AnswerOriginals, AttachedOriginals
from app.services.document_access import DocumentAccess
from app.services.drive_access import DriveScope
from app.services.search import AttachedTo
from app.services.spending import (
    MICROS_PER_DOLLAR,
    Caps,
    Opening,
    RunAccount,
    SpendingRefused,
)

APP_DIR: Final = Path(__file__).resolve().parents[1]
AGENT_ERROR_MESSAGE: Final = "The agent encountered an error."
MODEL_UNAVAILABLE_MESSAGE: Final = (
    "The model is temporarily unavailable. Try again later or start a conversation with another "
    "model."
)
SPENDING_LIMIT_MESSAGE: Final = "The spending limit of the month is reached."


def sse(event: str, data: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(data)}


def model_ref(entry: ModelEntry) -> ModelRef:
    """The model of a conversation, as shown to its user (FR-21)."""
    return ModelRef(id=entry.id, display_name=entry.display_name, provider=entry.provider)


async def drive_scope(
    state: State, ctx: OrgContext, knowledge_base_ids: Sequence[UUID]
) -> DriveScope:
    """Spec 006: the reader of a run, or why there is none, before its graph runs (no connection
    held: Google may be asked for an access token). The notice is then known before the steps
    (FR-43)."""
    return await drive_access.drive_scope(
        state.engine,
        ctx.principal,
        ctx.organization_id,
        knowledge_base_ids,
        drive=getattr(state, "drive", None),
        permitted="drive:connect" in ctx.permissions,
    )


def answer_originals(
    state: State, ctx: OrgContext, knowledge_base_ids: Sequence[UUID], attached: AttachedTo | None
) -> AnswerOriginals:
    """The sheets that the calculation of an answer may open (specs 048 and 061), with the rights of
    the moment: of these bases, and among the files of its conversation."""
    of = state.engine, ctx.principal, ctx.organization_id
    documents = DocumentAccess(
        *of,
        knowledge_base_ids,
        drive=getattr(state, "drive", None),
        embedder=state.embedder,
        settings=state.settings,
        clock=state.clock,
        store=state.store,
    )
    files = None if attached is None else AttachedOriginals(*of, attached, state.store)
    return AnswerOriginals(files, documents, *of)


def run_account(
    state: State, ctx: OrgContext, opening: Opening | None = None, *, parallel: bool = False
) -> RunAccount:
    """The account of one run: the person who asks, in their active organization (spec 013, FR-6).
    `state`: of the application; `opening`: the call already set aside, if any; `parallel`: of an
    agent that makes several calls at once (`AgentSpec.parallel_calls`)."""
    return RunAccount(
        state.engine,
        ctx.principal,
        ctx.organization_id,
        caps=Caps.from_settings(state.settings),
        clock=state.clock,
        opening=opening,
        parallel=parallel,
    )


def spending_refusal(
    refused: SpendingRefused, *, free_model_available: bool, needed_micros: int | None = None
) -> SpendingRefusal:
    """What the person is told of a limit reached by a message (FR-11): never an amount. By the
    approval of an analysis (`needed_micros`): what it needs, and what is left to them if the limit
    is their own; nothing about the organization nor the platform (FR-17, FR-20)."""

    def dollars(micros: int | None) -> float | None:
        return None if needed_micros is None or micros is None else micros / MICROS_PER_DOLLAR

    return SpendingRefusal(
        limit=refused.limit,
        renews_on=refused.renews_on,
        free_model_available=free_model_available,
        needed_usd=dollars(needed_micros),
        available_usd=dollars(refused.available_micros),  # the schema refuses that of the others
    )


@asynccontextmanager
async def paying(account: RunAccount) -> AsyncIterator[None]:
    """The calls of a run. After it, whatever its end, what was set aside for nothing is given
    back."""
    try:
        yield
    finally:
        await whatever_happens(account.close())


def line_of(exc: BaseException) -> str | None:
    """The last line of our code that the exception went through."""
    for frame in reversed(traceback.extract_tb(exc.__traceback__)):
        path = Path(frame.filename)
        if path.is_relative_to(APP_DIR):
            return f"{path.relative_to(APP_DIR).as_posix()}:{frame.lineno}"
    return None


class RunStream(EventSourceResponse):
    """The stream of a run, whose `end` is written whatever happens to the stream: finished, cut by
    the client, cancelled with the request, or never started. It is called once, when `events` are
    over: those of the Analyst wrote their own end already, and it then changes nothing.

    The run advances in a task of its own, cancelled once when the client goes away. In the task of
    the response, anyio would cancel it again at every turn of the loop: LangGraph would then give
    up before it stops the call to the model, which would go on, paid, with nobody to wait for it.
    """

    def __init__(
        self,
        events: AsyncGenerator[dict[str, str]],
        end: Callable[[], Coroutine[Any, Any, None]],
    ) -> None:
        self._events, self._end = events, end
        self._run: asyncio.Task[None] | None = None
        self._gone = False
        self.done_delivered = False
        # One event at most: the run never gets ahead of the client. None: the run is over.
        self._ready: asyncio.Queue[dict[str, str] | None] = asyncio.Queue(maxsize=1)
        super().__init__(self._sent())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await whatever_happens(self._finish())

    async def _sent(self) -> AsyncGenerator[dict[str, str]]:
        self._run = asyncio.create_task(self._advance())
        while (event := await self._ready.get()) is not None:
            yield event
            if event.get("event") == "done":
                self.done_delivered = True
        await self._run  # its error, if any

    async def _advance(self) -> None:
        try:
            async with aclosing(self._events) as events:
                async for event in events:
                    if self._gone:
                        return
                    await self._ready.put(event)
        finally:
            if not self._gone:
                await self._ready.put(None)

    async def _finish(self) -> None:
        self._gone = True
        try:
            if self._run is None:
                await self._events.aclose()
            elif not self._run.done():
                self._run.cancel()  # with the call to the model, if any
                await asyncio.wait({self._run})
                if not self._run.cancelled():
                    self._run.result()  # an end that failed is not silent
        finally:
            await self._end()
