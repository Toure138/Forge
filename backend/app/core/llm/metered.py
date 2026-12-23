"""The chat model that every agent receives: no call leaves before its cost is set aside (spec 013,
plan « Le passage unique »; ADR-0015).

`MeteredModel` CONTAINS the model of the provider and never gives it out. Whatever an agent does
with it (`ainvoke`, `astream`, tools, a sub-agent, an automatic summary), LangChain ends in
`_agenerate` or `_astream`. Each does, in this order: measure the call, reserve the most it can
cost, call, settle its real cost. A call that was cut, or that does not say what it used, keeps its
whole reservation.

The usage of a stream is the SUM of its chunks: the client of Google puts only the difference with
the previous ones in each. It counts only once the provider said why its answer ended.

One call is one request (`bounded`). The same request is sent again, under the same reservation,
only when the provider refused it without billing it because it was busy, before anything was
received. A refusal of the account is a `SpendingError`: nobody tries it again.

A model hosted by the platform costs nothing and asks no account.
"""

import asyncio
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Coroutine,
    Mapping,
    Sequence,
)
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from typing import Any, Final, Protocol, Self, cast
from uuid import UUID

import anyio
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.language_models.base import LangSmithParams
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata, add_usage
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable, RunnableBinding
from pydantic import PrivateAttr

from app.core.llm.catalog import ModelEntry
from app.core.llm.costs import (
    Tool,
    bounded,
    input_bytes,
    refused_unbilled,
    reserved_micros,
    spent_micros,
    told_its_end,
)
from app.core.llm.errors import refusal_status

# In seconds, before each new attempt: two at most (plan, P6).
RETRY_PAUSES: Final = (1.0, 3.0)
# What the contained model was given and LangChain reads on the model it is handed: the callbacks
# (the evaluations observe the calls through them), the profile (when deepagents summarizes)...
_SHARED: Final = (
    "cache",
    "callbacks",
    "custom_get_token_ids",
    "disable_streaming",
    "metadata",
    "output_version",
    "profile",
    "rate_limiter",
    "tags",
    "verbose",
)
# The only settings a call may carry. Any other could change its price: another model, a longer
# output, an input that is not measured.
_SETTINGS: Final = frozenset({"tools", "tool_choice", "parallel_tool_calls", "strict"})


class Account(Protocol):
    """Who pays for the calls of a run (`app/services/spending.py`)."""

    async def reserve(self, amount_micros: int, *, answer: bool) -> UUID:
        """Set the most a call can cost aside, or raise a `SpendingError`: the call must not take
        place. `answer`: the call whose cost may have been set aside before the run."""

    async def settle(self, reservation_id: UUID, spent_micros: int | None) -> None:
        """Replace the reservation by the real cost; None: not known, the whole of it is spent. It
        never raises: the answer is there."""


async def _whatever_happens(work: Coroutine[Any, Any, None]) -> None:
    """Run `work` to its end even if the run is cancelled, then let the cancellation go on.

    `ainvoke` runs each call in a task of its own, which receives the cancellation of the request
    again and again, and which a shield of anyio alone does not cover: hence the separate task."""
    task = asyncio.ensure_future(work)
    cancelled: asyncio.CancelledError | None = None
    with anyio.CancelScope(shield=True):
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError as error:
                cancelled = error
    if cancelled is not None:
        raise cancelled
    task.result()


@dataclass
class _Call:
    attempts: int = 1
    spent: int | None = None  # None: not known


class MeteredModel(BaseChatModel):
    """`model`, built from `entry` (given by `bounded`), at the expense of `account`. `retries`: how
    many times a busy provider is asked again, 0 for whoever does it alone (the Analyst)."""

    streaming: bool = False
    _model: BaseChatModel = PrivateAttr()
    _entry: ModelEntry = PrivateAttr()
    _account: Account | None = PrivateAttr()
    _retries: int = PrivateAttr()
    _sleep: Callable[[float], Awaitable[None]] = PrivateAttr()
    _answer: bool = PrivateAttr(default=False)

    def __init__(
        self,
        model: BaseChatModel,
        entry: ModelEntry,
        account: Account | None,
        *,
        retries: int = len(RETRY_PAUSES),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if entry.pricing == "platform":
            account = None
        elif entry.cost is None:
            raise ValueError(f"Model {entry.id!r} has no known price: it cannot be called.")
        elif account is None:
            raise ValueError(f"Model {entry.id!r} is paid: it needs an account.")
        elif bounded(entry, entry.max_output_tokens) != entry:
            raise ValueError(f"Model {entry.id!r}: one call must be one request (`bounded`).")
        shared = {name: getattr(model, name) for name in _SHARED}
        if getattr(model, "streaming", False):  # `ainvoke` then streams, as it does with `model`
            shared["streaming"] = True
        super().__init__(**shared)
        self._model, self._entry, self._account = model, entry, account
        self._retries, self._sleep = retries, sleep

    def for_answer(self) -> Self:
        """The same model, whose calls are marked as the answer of the run. The mark is told to
        the account alone: it is no setting of the call, so the provider never receives it."""
        marked = self.model_copy()
        marked._answer = True
        return marked

    # --- what is read on a model, answered as by the contained one ---

    @property
    def _llm_type(self) -> str:
        return self._model._llm_type

    @property
    def _identifying_params(self) -> Mapping[str, Any]:
        return self._model._identifying_params

    def _get_ls_params(self, stop: list[str] | None = None, **kwargs: Any) -> LangSmithParams:
        return self._model._get_ls_params(stop=stop, **kwargs)

    @property
    def model_name(self) -> str:
        for name in ("model_name", "model"):  # the clients do not agree on it
            if isinstance(value := getattr(self._model, name, None), str):
                return value
        return self._entry.model_name

    @property
    def max_output_tokens(self) -> int:
        """Read by deepagents, which keeps that room in the context."""
        return self._entry.max_output_tokens

    # --- the calls ---

    def bind_tools(
        self, tools: Sequence[Tool], **kwargs: Any
    ) -> Runnable[LanguageModelInput, AIMessage]:
        """The tools put in the form of the provider by its own client, then kept on this model."""
        bound = self._model.bind_tools(tools, **kwargs)
        if not isinstance(bound, RunnableBinding) or bound.bound is not self._model:
            raise TypeError("the tools of a metered model must be plain settings of the call")
        return self.bind(**bound.kwargs)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        raise RuntimeError("a metered model only answers asynchronous calls")

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        async with self._reserved(messages, kwargs) as call:
            while True:
                try:
                    result = await self._model._agenerate(
                        messages, stop=stop, run_manager=run_manager, **kwargs
                    )
                except Exception as error:
                    if not await self._again(call, error):
                        raise
                else:
                    answer = result.generations[0].message
                    self._count(call, getattr(answer, "usage_metadata", None))
                    return result

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        # `run_manager` stays here: LangChain tells the callbacks of each chunk it receives from
        # this method. The contained model would tell them a second time.
        async with self._reserved(messages, kwargs) as call:
            received = False
            while True:
                usage: UsageMetadata | None = None
                ended = False
                stream = self._model._astream(messages, stop=stop, **kwargs)
                try:
                    async with aclosing(
                        cast(AsyncGenerator[ChatGenerationChunk], stream)
                    ) as chunks:
                        async for chunk in chunks:
                            received = True
                            told = getattr(chunk.message, "usage_metadata", None)
                            usage = add_usage(usage, told) if usage or told else None
                            ended = (
                                ended
                                or told_its_end(chunk.generation_info or {})
                                or told_its_end(chunk.message.response_metadata)
                            )
                            yield chunk
                except Exception as error:
                    if received or not await self._again(call, error):
                        raise
                else:
                    self._count(call, usage if ended else None)
                    return

    @asynccontextmanager
    async def _reserved(
        self, messages: Sequence[BaseMessage], settings: Mapping[str, Any]
    ) -> AsyncIterator[_Call]:
        """One call, its most set aside before the block, its cost settled after it, even if the
        run is cancelled meanwhile."""
        if unknown := settings.keys() - _SETTINGS:
            raise ValueError(f"settings that a metered call does not take: {sorted(unknown)}")
        call = _Call()
        if self._account is None:
            yield call
            return
        size = input_bytes(messages, settings.get("tools") or ())
        reservation = await self._account.reserve(
            reserved_micros(self._entry, size), answer=self._answer
        )
        try:
            yield call
        finally:
            await _whatever_happens(self._account.settle(reservation, call.spent))

    def _count(self, call: _Call, usage: Mapping[str, Any] | None) -> None:
        if self._account is not None:
            call.spent = spent_micros(self._entry, usage)

    async def _again(self, call: _Call, error: Exception) -> bool:
        """Whether the request that failed is sent again: a provider that is busy (429, or 5xx of
        Google) and bills nothing. A refused key would be refused again."""
        unbilled = refused_unbilled(self._entry, error)
        call.spent = 0 if unbilled else None
        status = refusal_status(error)
        busy = status is not None and (status == 429 or status >= 500)
        if not unbilled or not busy or call.attempts > self._retries:
            if isinstance(error, ModelError):
                error.is_retryable = False  # not by LangChain either: tried enough, or billed
            return False
        await self._sleep(RETRY_PAUSES[call.attempts - 1])
        call.attempts += 1
        call.spent = None
        return True
