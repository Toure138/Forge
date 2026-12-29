"""One request for a workflow, as an SSE stream (spec 021; plan « Contrat API », P7 and P8; FR-10,
FR-14, FR-15, FR-23, FR-25 to FR-28).

`metadata`, then `final` (one of three outcomes, whole and checked) or `error`, then `done`. Nothing
of the answer is sent before it was checked: there is no draft. The route decided the model, set the
maximum aside and committed: no connection is held here but in short transactions, none during a
call to the model.

The end of a request is written ONCE, in one transaction protected from a cancellation: its entry in
the journal, then the rest given back. The response itself sees to it (`events.RunStream`): a page
closed, even before the first event, is a request « stopped ». If the server dies, the whole
reservation stays counted (spec 013, FR-15).

The need, the answer and the explanations stay in memory. None is written, and none is logged: an
`error` event comes with a closed code, and only the class of an exception and a line of our code go
to the logs, never its text nor a trace (`CallFailed` keeps the provider's as its cause).
"""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal

import anyio
from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import State

from app.agents.blocks.ask_model import PreparationFailed
from app.agents.blocks.limits import (
    ApprovedRun,
    CallFailed,
    LimitReached,
    Limits,
    Meter,
    ModelNotPermitted,
)
from app.agents.blocks.write import AccessLost
from app.agents.proposal.agent import NAME as PROPOSAL_AGENT
from app.api.events import (
    AGENT_ERROR_MESSAGE,
    MODEL_UNAVAILABLE_MESSAGE,
    RunStream,
    line_of,
    model_ref,
    sse,
)
from app.core.authz import OrganizationSuspended, OrgContext
from app.core.errors import ApiError
from app.core.llm import ModelEntry, ProviderErrorCategory
from app.db.context import RequestDb, organization_transaction
from app.schemas.audit import AuditDetailValue, AuditOutcome
from app.schemas.workflow_proposals import ProposalErrorCode
from app.services import audit
from app.services.spending import PrepaidAccount, SpendingUnavailable

logger = logging.getLogger("forge.agents")

DURATION: Final = timedelta(minutes=5)  # of the whole request, both calls and a pause (FR-26)

MESSAGES: Final[dict[ProposalErrorCode, str]] = {
    "proposal_rejected": "The model gave no usable proposal.",
    "model_unavailable": MODEL_UNAVAILABLE_MESSAGE,
    "agent_error": AGENT_ERROR_MESSAGE,
    "access_lost": "You may no longer create a workflow in this organization.",
    "model_not_allowed": "The model may no longer be used.",
    "organization_suspended": "The organization is about to be deleted.",
}

# `result` of the journal (FR-28); « refused » before any call is written by the route.
Result = Literal["proposal", "precisions", "impossible", "rejected", "stopped", "failed", "refused"]
_OUTCOMES: Final[dict[Result, AuditOutcome]] = {
    "proposal": "success",
    "precisions": "success",
    "impossible": "success",
    "stopped": "error",
    "rejected": "error",
    "failed": "error",
    "refused": "denied",
}


@dataclass(frozen=True)
class Asked:
    """A request that was accepted. `still_permitted`, given by the only caller of `decide()`, says
    whether the model may still be used, and raises `AccessLost` without `workflows:use`.
    `account`: the `most_micros` that were set aside. `need` never appears in a `repr`."""

    state: State  # of the application
    ctx: OrgContext
    entry: ModelEntry
    need: str = field(repr=False)
    most_micros: int
    account: PrepaidAccount
    still_permitted: Callable[[], Awaitable[bool]]
    started_at: datetime


def stream(asked: Asked) -> EventSourceResponse:
    """From here on, the request ends with this response."""
    run = _Stream(asked)
    return RunStream(run.events(), run.interrupted)


def not_started(ctx: OrgContext, model_id: str, exc: Exception) -> ApiError:
    """The account cannot be used, for example: nothing is set aside nor called."""
    _log("agent_error", ctx, model_id, exc)
    return ApiError(500, "agent_error", AGENT_ERROR_MESSAGE)


@dataclass(frozen=True)
class _Ending:
    result: Result
    code: ProposalErrorCode | None = None
    reason: str | None = None
    category: ProviderErrorCategory | None = None


def _ending(exc: Exception) -> _Ending:
    match exc:
        case PreparationFailed():
            return _Ending("rejected", "proposal_rejected")
        case OrganizationSuspended() as suspended:
            return _Ending("stopped", "organization_suspended", reason=suspended.code)
        case AccessLost():
            return _Ending("refused", "access_lost", reason="access_lost")
        case ModelNotPermitted():
            return _Ending("refused", "model_not_allowed", reason="model_not_allowed")
        case CallFailed(category=category) if category is not None:
            return _Ending("failed", "model_unavailable", category=category)
        case LimitReached(limit="duration"):
            return _Ending("failed", "model_unavailable", category="timeout")
        case _:
            return _Ending("failed", "agent_error", reason="agent_error")


async def _nothing_to_keep() -> bool:
    """No run is written anywhere: nothing can stop one but its page."""
    return True


class _Stream:
    def __init__(self, asked: Asked) -> None:
        self.asked = asked
        self.meter = Meter(
            asked.entry,
            Limits(
                documents=0,
                cost_micros=asked.most_micros,
                searches=0,
                characters=0,
                duration=DURATION,
            ),
            still_permitted=asked.still_permitted,
            run=ApprovedRun(asked.started_at, _nothing_to_keep),
            clock=asked.state.clock,
            account=asked.account,
        )
        self._ending = _Ending("stopped")  # unless told otherwise, the client went away
        self._ended = False

    async def events(self) -> AsyncGenerator[dict[str, str]]:
        asked = self.asked
        yield sse("metadata", {"model": model_ref(asked.entry).model_dump(mode="json")})
        try:
            agent = asked.state.registry.get(PROPOSAL_AGENT, asked.entry, asked.account)
            final = await agent.answer(asked.need, self.meter)
            self._ending = _Ending(final.outcome)
            last = sse("final", final.model_dump(mode="json"))
        except Exception as exc:
            self._ending = ending = _ending(exc)
            if ending.result == "failed":
                self._log_failure(exc, ending)
            code = ending.code or "agent_error"
            last = sse("error", {"code": code, "message": MESSAGES[code]})
        await self._end()
        yield last
        yield sse("done", {})

    async def interrupted(self) -> None:
        """The stream is over: write its end if that is not done."""
        if not self._ended:
            await self._end()

    async def _end(self) -> None:
        """One that cannot be written is not lost: `interrupted` tries again. What was paid for is
        shown all the same, and the reservation stays counted."""
        asked = self.asked
        with anyio.CancelScope(shield=True):
            try:
                async with organization_transaction(
                    asked.state.engine, asked.ctx.principal, asked.ctx.organization_id
                ) as db:
                    await self._close(db)
                self._ended = True
            except Exception as error:
                _log("usage_log_error", asked.ctx, asked.entry.id, error)

    async def _close(self, db: RequestDb) -> None:
        """The entry, then the rest of what was set aside is given back: the last steps of the
        transaction. If it cannot be, the entry tells the whole reservation, which stays counted."""
        try:
            async with db.connection.begin_nested():
                await self._journal(db)
                await self.asked.account.close(db, now=self.asked.state.clock.now())
        except SpendingUnavailable:
            await self._journal(db)

    async def _journal(self, db: RequestDb) -> None:
        asked, meter, ending = self.asked, self.meter, self._ending
        details: dict[str, AuditDetailValue] = {
            "user_id": str(asked.ctx.principal.user_id),
            "model_id": asked.entry.id,
            "provider": asked.entry.provider,
            "result": ending.result,
            "model_calls": meter.calls,
            "input_tokens": meter.input_tokens,
            "output_tokens": meter.output_tokens,
            "cost_micros": asked.account.spent_micros,
        }
        if ending.reason is not None:
            details["reason"] = ending.reason
        if ending.category is not None:
            details["category"] = ending.category
        await audit.record(
            db,
            action="workflow.proposed",
            outcome=_OUTCOMES[ending.result],
            now=asked.state.clock.now(),
            target_type="workflow",
            details=details,
        )

    def _log_failure(self, exc: Exception, ending: _Ending) -> None:
        name = "agent_error" if ending.category is None else "model_error"
        _log(name, self.asked.ctx, self.asked.entry.id, exc, category=ending.category)


def _log(name: str, ctx: OrgContext, model_id: str, exc: Exception, **more: str | None) -> None:
    """Who, where, which model, and the kind of the exception; neither its text nor a trace."""
    cause = exc.__cause__
    fields = {
        "agent": PROPOSAL_AGENT,
        "mode": "stream",
        "organization_id": str(ctx.organization_id),
        "user_id": str(ctx.principal.user_id),
        "model_id": model_id,
        "exception": type(exc).__name__,
        "cause": None if cause is None else type(cause).__name__,
        "at": line_of(exc),
        **more,
    }
    shown = {key: value for key, value in fields.items() if value is not None}
    text = " ".join(f"{key}={value}" for key, value in shown.items())
    logger.error("%s %s", name, text, extra={name: shown})
