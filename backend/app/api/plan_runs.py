"""The runs that start with a plan to approve, as SSE streams: what the Analyst (spec 012,
`analysis_runs.py`) and the Missions (spec 033, `mission_runs.py`) share (ADR-0014, ADR-0026).

A preparation gives a plan; the run approved gives a result. The route has decided the model and
committed its transaction before: no connection is held here but in short transactions, none during
a call to the model, to Google or to the embedding service.

The calls are paid by the account given with the run (spec 013). That of a preparation holds the
opening of its first call; the next ones pay for themselves, and a limit reached on the way is an
`error` `spending_limit_reached`, with `spending`, without a plan. An approved run is paid in one
go by what its approval set aside: no limit stops it any more, and the rest is given back in the
transaction that writes its end.

The end of a run is written ONCE, with its entry in the usage log, in one transaction protected
from a cancellation: by `_record` with what it gives, by `_close` otherwise. The response itself
sees to it (`events.RunStream`), even if the stream was cut before its first event. An `error` event
comes after that transaction, with a closed code: the text of an exception goes neither to the
client nor to the logs, and `CallFailed` keeps the provider's as its cause, so no trace is logged,
only class names and a line of our code.
"""

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, aclosing
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, Final, Literal
from uuid import UUID

import anyio
from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import State

from app.agents.blocks.limits import (
    AnalysisStopped,
    CallFailed,
    LimitReached,
    Limits,
    Meter,
    ModelNotPermitted,
)
from app.agents.blocks.write import AccessLost
from app.agents.mission.crew import Crew
from app.api.events import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    SPENDING_LIMIT_MESSAGE,
    RunStream,
    line_of,
    model_ref,
    spending_refusal,
    sse,
)
from app.core.aio import whatever_happens
from app.core.authz import OrganizationSuspended, OrgContext
from app.core.llm import ModelEntry, ProviderErrorCategory
from app.db.context import RequestDb, organization_transaction
from app.schemas.agents import PartialAccess
from app.schemas.analyses import AnalysisLimit
from app.schemas.spending import SpendingLimit
from app.services import conversations, model_gateway
from app.services.document_access import DocumentAccess
from app.services.drive_access import CheckBudget
from app.services.model_gateway import AnalysisRunUsage, RunResult, RunStage
from app.services.spending import (
    PrepaidAccount,
    RunAccount,
    SpendingRefused,
    SpendingUnavailable,
)

logger = logging.getLogger("forge.agents")

Unfinished = Literal["interrupted", "failed"]

COMMON_MESSAGES: Final[dict[str, str]] = {
    "model_unavailable": MODEL_UNAVAILABLE_MESSAGE,
    "agent_error": AGENT_ERROR_MESSAGE,
    "conversation_deleted": "The conversation was deleted.",
    "organization_suspended": "The organization is about to be deleted.",
    "spending_limit_reached": SPENDING_LIMIT_MESSAGE,
}


@dataclass(frozen=True)
class PlanRun:
    """A run whose model is decided and whose conversation exists. `knowledge_base_ids`: those of
    the conversation that the person can read when it starts. `still_permitted`, given by the only
    caller of `decide()`, says whether the model may still receive them; it raises `AccessLost`
    when the person can read none of them any more. `free_model_available`: told with a spending
    limit reached (FR-11 of the spec 013). `automatic`: Forge chose the model (spec 038); `crew`: of
    a Mission, whose strong model prepares the plan. `confidential`: the scope that decided of the
    model was."""

    state: State  # of the application
    ctx: OrgContext
    entry: ModelEntry
    free_model_available: bool
    conversation_id: UUID
    knowledge_base_ids: Sequence[UUID]
    partial_access: PartialAccess | None
    drive_may_be_missing: bool  # a folder is mounted, whatever it holds (FR-17)
    still_permitted: Callable[[], Awaitable[bool]]
    preparation_budget: CheckBudget | None = None
    automatic: bool = False
    crew: Crew | None = None
    confidential: bool = False

    @property
    def models(self) -> Crew:
        return self.crew or Crew.alone(self.entry)


@dataclass(frozen=True)
class Ending:
    """How a run ended without what it was for."""

    code: str
    result: RunResult
    category: ProviderErrorCategory | None = None
    limit: SpendingLimit | None = None  # of `spending_limit_reached`

    @property
    def tells_why(self) -> bool:
        """Whether its code says more than its result, in the usage log."""
        return self.result in ("stopped", "agent_error") and self.code != "agent_error"


@dataclass(frozen=True)
class Codes:
    """The codes of an agent for the ends that they all have."""

    stopped: str
    access_lost: str
    model_not_allowed: str


def response(stream: "PlanStream") -> EventSourceResponse:
    return RunStream(stream.events(), stream.interrupted)


class PlanStream(ABC):
    agent_name: ClassVar[str]
    stage: ClassVar[RunStage]
    outputs: ClassVar[tuple[str, ...]]  # what the graph gives, among the values of its state
    codes: ClassVar[Codes]
    messages: ClassVar[Mapping[str, str]]
    told: ClassVar[frozenset[str]] = frozenset({"step"})  # the events of the graph that are shown

    account: RunAccount | PrepaidAccount

    def __init__(self, run: PlanRun, meter: Meter) -> None:
        self.run, self.meter = run, meter
        self._reached: list[AnalysisLimit] = []
        self._ended = False
        self._stopped = Ending(self.codes.stopped, "interrupted")
        self._ending = self._stopped  # unless told otherwise, the client went away

    def _open_access(self, knowledge_base_ids: Sequence[UUID] | None = None) -> DocumentAccess:
        """An access of the person of the run to its bases, or to some of them."""
        run, state = self.run, self.run.state
        return DocumentAccess(
            state.engine,
            run.ctx.principal,
            run.ctx.organization_id,
            run.knowledge_base_ids
            if knowledge_base_ids is None
            else [base for base in run.knowledge_base_ids if base in knowledge_base_ids],
            drive=state.drive,
            embedder=state.embedder,
            settings=state.settings,
            clock=state.clock,
            preparation_budget=run.preparation_budget,
            store=state.store,
        )

    @abstractmethod
    def _context(self) -> Any: ...

    async def _before_recording(self, output: Mapping[str, Any]) -> None:
        """A last check, once the graph is over and before the transaction."""
        await self._alive()

    async def _alive(self) -> None:
        async with self._transaction() as db:
            await conversations.require_alive(db, self.run.conversation_id)

    async def _before_ending(self) -> None:
        """Before the transaction that writes the end, whatever that end."""
        return None

    @abstractmethod
    async def _record(self, db: RequestDb, output: dict[str, Any]) -> dict[str, str]:
        """Write what the graph gave, with its entry in the usage log; the event that shows it."""

    async def _close(self, db: RequestDb, status: Unfinished) -> Unfinished | None:
        """End the run without a result: how it ended, None if that is already logged."""
        return status

    def _usage(self, **more: Any) -> AnalysisRunUsage:
        meter = self.meter
        return AnalysisRunUsage(
            self.stage,
            self.run.knowledge_base_ids,
            model_calls=meter.calls,
            input_tokens=meter.input_tokens,
            output_tokens=meter.output_tokens,
            cost_micros=self.account.spent_micros,
            models=sorted(meter.models) if self.run.automatic else None,
            **more,
        )

    def _ending_of(self, exc: Exception) -> Ending:
        codes = self.codes
        match exc:
            case AnalysisStopped():
                return self._stopped
            case conversations.ConversationGone():
                return Ending("conversation_deleted", "stopped")
            case OrganizationSuspended():
                return Ending("organization_suspended", "stopped")
            case AccessLost():
                return Ending(codes.access_lost, "stopped")
            case ModelNotPermitted():
                return Ending(codes.model_not_allowed, "stopped")
            case SpendingRefused(limit=limit):
                return Ending("spending_limit_reached", "stopped", limit=limit)
            case CallFailed(category=category) if category is not None:
                return Ending("model_unavailable", "provider_error", category)
            case _:
                return Ending("agent_error", "agent_error")

    def _told(self, exc: Exception) -> dict[str, Any]:
        """What the `error` event says besides its code."""
        if not isinstance(exc, SpendingRefused):
            return {}
        refusal = spending_refusal(exc, free_model_available=self.run.free_model_available)
        return {"spending": refusal.model_dump(mode="json", exclude_none=True)}

    async def events(self) -> AsyncGenerator[dict[str, str]]:
        run = self.run
        model = model_ref(run.entry).model_dump()
        yield sse("metadata", {"thread_id": str(run.conversation_id), "model": model})
        if run.partial_access is not None:
            yield sse("notice", {"code": "partial_access", **run.partial_access.model_dump()})
        if run.drive_may_be_missing:
            yield sse("notice", {"code": "drive_may_be_missing"})
        try:
            output: dict[str, Any] = {}
            graph = run.state.registry.get(self.agent_name, self.meter.entry, self.account)
            # Never the mode `messages`: it would show the notes and the draft.
            chunks = graph.astream({}, context=self._context(), stream_mode=["custom", "values"])
            async with aclosing(chunks):
                async for mode, chunk in chunks:
                    if mode == "values":  # texts of documents: only what the run gives is kept
                        output = {k: chunk[k] for k in self.outputs if k in chunk}
                    elif chunk.get("event") in self.told:
                        yield sse(chunk["event"], chunk["data"])
            await self._before_recording(output)
            with anyio.CancelScope(shield=True):
                await self._before_ending()
                async with self._transaction() as db:
                    last = await self._record(db, output)
                self._ended = True
        except Exception as exc:
            code = await self._fail(exc)
            last = sse("error", {"code": code, "message": self.messages[code], **self._told(exc)})
        yield last
        yield sse("done", {})

    async def interrupted(self) -> None:
        """The stream is over: write its end if that is not done."""
        if not self._ended:
            await self._end()

    async def _fail(self, exc: Exception) -> str:
        self._ending = ending = self._ending_of(exc)
        if isinstance(exc, LimitReached):
            self._reached.append(exc.limit)
        if ending.code in ("agent_error", "model_unavailable"):
            self._report(ending, exc)
        return ending.code if self._ended else await self._end()

    async def _end(self) -> str:
        """Write the end of the run, once; the code to tell. An end that cannot be written is not
        lost: `interrupted` tries again, then the next approval does (`person_runs.at_work`)."""
        ending = self._ending
        with anyio.CancelScope(shield=True):
            try:
                await self._before_ending()
                async with self._transaction() as db:
                    # Spec 030: as if its person had stopped it.
                    stopped = (
                        ending.result == "interrupted" or ending.code == "organization_suspended"
                    )
                    status: Unfinished = "interrupted" if stopped else "failed"
                    written = await self._close(db, status)
                    if written != status and ending.code != "conversation_deleted":
                        ending = self._stopped
                    if written is not None or ending.code == "conversation_deleted":
                        await self._journal(db, ending)
                self._ended = True
            except Exception as error:
                self._log("usage_log_error", error)
        return ending.code

    async def _journal(self, db: RequestDb, ending: Ending | None, **more: Any) -> None:
        """The `agent.run` entry of the run, with `more` of its usage; `ending` None: completed. The
        last step of its transaction."""
        result = "completed" if ending is None else ending.result
        details = model_gateway.run_details(
            self.run.entry, "stream", result, None if ending is None else ending.category
        ) | model_gateway.analysis_run_details(self._usage(**more))
        if ending is not None and ending.tells_why:
            details["reason"] = ending.code
            if ending.limit is not None:
                details |= model_gateway.spending_stop_details(ending.limit)
        await model_gateway.journal_run(
            db,
            agent=self.agent_name,
            result=result,
            details=details,
            now=self.run.state.clock.now(),
        )

    def _transaction(self) -> AbstractAsyncContextManager[RequestDb]:
        ctx = self.run.ctx
        return organization_transaction(self.run.state.engine, ctx.principal, ctx.organization_id)

    def _report(self, ending: Ending, exc: Exception) -> None:
        name = "agent_error" if ending.category is None else "model_error"
        self._log(name, exc, category=ending.category)

    def _log(self, name: str, exc: Exception, **more: str | None) -> None:
        """Who, where, which model, and the kind of the exception, on `forge.agents`; neither its
        text nor a trace (module docstring)."""
        cause = exc.__cause__
        fields = {
            "agent": self.agent_name,
            "mode": "stream",
            "stage": self.stage,
            "organization_id": str(self.run.ctx.organization_id),
            "user_id": str(self.run.ctx.principal.user_id),
            "model_id": self.meter.entry.id,
            "provider": self.meter.entry.provider,
            "exception": type(exc).__name__,
            "cause": None if cause is None else type(cause).__name__,
            "at": line_of(exc),
            **more,
        }
        shown = {key: value for key, value in fields.items() if value is not None}
        text = " ".join(f"{key}={value}" for key, value in shown.items())
        logger.error("%s %s", name, text, extra={name: shown})


class PreparationStream(PlanStream):
    """An interrupted or failed preparation records nothing but its entry in the usage log."""

    stage = "preparation"
    account: RunAccount

    def __init__(self, run: PlanRun, account: RunAccount) -> None:
        state = run.state

        async def still_permitted() -> bool:
            await self._alive()
            return await run.still_permitted()

        meter = Meter(
            run.models.strong,
            Limits.from_settings(state.settings),
            still_permitted=still_permitted,
            run=None,
            clock=state.clock,
        )
        super().__init__(run, meter)
        self.account = account

    async def _before_recording(self, output: Mapping[str, Any]) -> None:
        # The rights lost since the last call: not the same thing as « no document found ».
        await self.meter.check()
        await super()._before_recording(output)

    async def _before_ending(self) -> None:
        # The opening, if it paid for nothing: in a transaction of its own.
        await whatever_happens(self.account.close())


class ApprovedStream(PlanStream):
    """The row of an approved run leaves `running` with its entry in the usage log, whatever the
    end: a result (`_record`) or none (`_close_row`)."""

    account: PrepaidAccount

    async def _still_running(self) -> bool:
        """Asked as the person of the run, in a transaction of its own (`Meter.check`)."""
        async with self._transaction() as db:
            await conversations.require_alive(db, self.run.conversation_id)
            return await self._keep_row(db, self.run.state.clock.now())

    @abstractmethod
    async def _keep_row(self, db: RequestDb, now: datetime) -> bool:
        """Whether the run is still at work, its lease then extended."""

    @abstractmethod
    async def _close_row(
        self, db: RequestDb, status: Unfinished, now: datetime
    ) -> Unfinished | None:
        """End the run without a result: how it ended, None if that is already logged."""

    async def _close(self, db: RequestDb, status: Unfinished) -> Unfinished | None:
        now = self.run.state.clock.now()
        written = await self._close_row(db, status, now)
        if written is None:  # its end was logged by an approval, which could not give the rest back
            await self.account.close(db, now=now)
        return written

    async def _journal(self, db: RequestDb, ending: Ending | None, **more: Any) -> None:
        """With its entry, the rest of what was set aside is given back. If that cannot be, the end
        is written all the same, the result was paid for: the entry then tells the whole
        reservation, which stays counted."""
        try:
            async with db.connection.begin_nested():
                await super()._journal(db, ending, **more)
                await self.account.close(db, now=self.run.state.clock.now())
        except SpendingUnavailable:
            await super()._journal(db, ending, **more)
