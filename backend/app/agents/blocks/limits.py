"""« Limiter »: the only way to the model, and what an analysis has left (spec 012; plan « Les cinq
parties », « Coût maximal », « Limites »; FR-11, FR-12, FR-18, FR-25).

`Meter.call` does, in this order: is the model still permitted, is the analysis still running (its
lease extended), is there time, does the most this call can cost fit; then the call, with no
connection held; then the real cost replaces the reservation. A call that the provider refused
without billing it costs nothing (`refused_unbilled`); any other that fails, is cut or does not say
what it used keeps its whole reservation. A `SpendingError` (spec 013: the account of the person
refuses the call, or cannot be used) goes through as it is: that call never took place. Neither the
request, nor the model, nor a document reaches these limits: they come from the settings and from
the approved plan.

The bound relies on a model built from `bounded(entry, OUTPUT_TOKENS)`: one request per call, its
output capped, the reasoning included.
"""

import asyncio
import logging
import math
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.core.clock import Clock
from app.core.config import Settings
from app.core.llm import (
    ModelEntry,
    ProviderErrorCategory,
    Tool,
    bounded,
    classify_provider_error,
    input_bytes,
    refused_unbilled,
    reserved_micros,
    spent_micros,
)
from app.core.llm.errors import SpendingError
from app.db.context import organization_transaction
from app.schemas.analyses import AnalysisLimit
from app.services import analyses
from app.services.spending import PrepaidAccount

logger = logging.getLogger("forge.agents")

# Of one call: the output, reasoning included, and the input, its tools included. Below the
# 100 000 tokens where a provider starts to charge more (plan « Garantie »).
OUTPUT_TOKENS: Final = 16_000
MAX_INPUT_BYTES: Final = 95_000
PART_BYTES: Final = 90_000  # of a document in one reading, escaped and delimited
CALL_TIME: Final = timedelta(minutes=5)  # shorter than the lease of the analysis
WRITING_TIME: Final = timedelta(minutes=5)  # kept at the end of the analysis
MAX_FAILURES: Final = 2  # per document (FR-11)
RETRY_PAUSE: Final = timedelta(seconds=15)  # before trying a provider that is busy again
# The estimate shown in the plan, never the account: a token for two bytes, this output per part,
# and what accents, escaping and delimiters add to a character.
ESTIMATED_OUTPUT_TOKENS: Final = 4_000
ESTIMATED_BYTES_PER_CHARACTER: Final = 1.2
# For the reserve of a reading: the longest character in UTF-8, so that a dense text still fits.
MOST_BYTES_PER_CHARACTER: Final = 4

# `prepare` comes before the approval; `read` and `write` need it.
Stage = Literal["prepare", "read", "write"]
_FATAL: Final = ("authentication", "permission", "not_found")
_NOTHING: Final = {"input_tokens": 0, "output_tokens": 0}  # the usage of a call not billed
_BUSY: Final = ("rate_limit", "provider_error", "connection")


class LimitReached(Exception):
    """Nothing more of this kind: the caller goes on with what it has."""

    def __init__(self, limit: AnalysisLimit) -> None:
        super().__init__(f"limit reached: {limit}")
        self.limit = limit


class ModelNotPermitted(Exception):
    """FR-18: the model may not receive these bases any more. No other one is tried."""


class AnalysisStopped(Exception):
    """The analysis is not running: stopped, over, replaced, or approved by someone else."""


class CallFailed(Exception):
    """The model gave no answer. The provider's exception is the cause; its text is never used."""

    def __init__(self, category: ProviderErrorCategory | None) -> None:
        super().__init__("the call to the model failed")
        self.category = category

    @property
    def fatal(self) -> bool:
        """Another call would fail as well: key refused, permission refused, unknown model."""
        return self.category in _FATAL


@dataclass(frozen=True)
class Limits:
    """What one analysis may use, its preparation included (Q4)."""

    documents: int
    cost_micros: int
    searches: int
    characters: int
    duration: timedelta

    @classmethod
    def from_settings(cls, settings: Settings) -> "Limits":
        return cls(
            documents=settings.analyst_max_documents,
            cost_micros=int(Decimal(str(settings.analyst_max_cost_usd)) * 1_000_000),
            searches=settings.analyst_max_searches,
            characters=settings.analyst_max_characters,
            duration=timedelta(minutes=settings.analyst_max_minutes),
        )


@dataclass(frozen=True)
class ApprovedAnalysis:
    """The analysis that a person approved, and when. The meter asks the database about it before
    each call, as this person: an approval given by anyone else is worth nothing."""

    engine: AsyncEngine
    principal: Principal
    organization_id: UUID
    analysis_id: UUID
    approved_at: datetime


class Meter:
    """The account of one preparation (`analysis` None) or of one analysis. `still_permitted` reads
    the levels of the bases and the rules again: given by the route, the only caller of
    `decide()`. `spent_micros` and `searches_used` are what the preparation already used.

    `account`, which pays for the calls of an analysis, tells what they cost: it knows better than
    their usage when a call broke off (spec 013). Its reservation is what `limits` leave, so the
    meter always stops first, with enough left to write."""

    def __init__(
        self,
        entry: ModelEntry,
        limits: Limits,
        *,
        still_permitted: Callable[[], Awaitable[bool]],
        analysis: ApprovedAnalysis | None,
        clock: Clock,
        spent_micros: int = 0,
        searches_used: int = 0,
        account: PrepaidAccount | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._entry = bounded(entry, OUTPUT_TOKENS)
        self._limits = limits
        self._still_permitted = still_permitted
        self._analysis = analysis
        self._clock = clock
        self._sleep = sleep
        self._writing_reserve = reserved_micros(self._entry, MAX_INPUT_BYTES)
        self._failures: Counter[UUID] = Counter()
        self._account, self._spent_before = account, spent_micros
        self.spent_micros = spent_micros
        self.searches_used = searches_used
        self.characters_left = limits.characters
        self.max_documents = limits.documents
        # For the usage log; the tokens are None once a call did not tell them.
        self.calls = 0
        self.input_tokens: int | None = 0
        self.output_tokens: int | None = 0

    async def check(self) -> None:
        """The model is still permitted, then the analysis still running, its lease extended."""
        if not await self._still_permitted():
            raise ModelNotPermitted
        analysis = self._analysis
        if analysis is None:
            return
        async with organization_transaction(
            analysis.engine, analysis.principal, analysis.organization_id
        ) as db:
            running = await analyses.keep_running(db, analysis.analysis_id, now=self._clock.now())
        if not running:
            raise AnalysisStopped

    async def call(
        self,
        model: BaseChatModel,
        messages: Sequence[BaseMessage],
        *,
        stage: Stage,
        tools: Sequence[Tool] = (),
    ) -> AIMessage:
        """One answer of `model`, once (module docstring). `tools` are only described to it."""
        size = _size(messages, tools)
        await self.check()
        seconds, last = self._seconds(stage)
        reserve = reserved_micros(self._entry, size)
        kept = self._writing_reserve if stage == "read" else 0
        if self.spent_micros + reserve + kept > self._limits.cost_micros:
            raise LimitReached("cost")

        self.spent_micros += reserve
        self.calls += 1
        # Unknown until this call tells its own: the run may be cut and logged meanwhile.
        tokens = self.input_tokens, self.output_tokens
        self.input_tokens = self.output_tokens = None
        asked = model.bind_tools(tools) if tools else model
        usage: Any = None
        timer = asyncio.timeout(seconds)
        try:
            async with timer:
                answer = await asked.ainvoke(list(messages))
            usage = answer.usage_metadata
        except SpendingError:
            self.calls -= 1
            usage = _NOTHING
            raise
        except Exception as error:
            if last and timer.expired():
                raise LimitReached("duration") from None
            if not timer.expired() and refused_unbilled(self._entry, error):
                usage = _NOTHING
            category = "timeout" if timer.expired() else classify_provider_error(error)
            logger.warning(
                "analysis_call_failed stage=%s model_id=%s category=%s error_class=%s",
                stage,
                self._entry.id,
                category,
                type(error).__name__,
            )
            raise CallFailed(category) from error
        finally:
            spent = 0 if usage is _NOTHING else spent_micros(self._entry, usage)
            if spent is not None:
                self.spent_micros += spent - reserve
                if tokens[0] is not None and tokens[1] is not None:
                    self.input_tokens = tokens[0] + usage["input_tokens"]
                    self.output_tokens = tokens[1] + usage["output_tokens"]
            if self._account is not None:
                self.spent_micros = self._spent_before + self._account.spent_micros
        return answer

    async def pause(self, failed: CallFailed, stage: Stage) -> None:
        """Before a second attempt: a provider that is saturated or unavailable is given a moment;
        any other failure is tried again at once. Nothing is held meanwhile, and the next `call`
        asks again whether the analysis is still running. `LimitReached`: no time left for it."""
        if failed.category not in _BUSY:
            return
        seconds, _ = self._seconds(stage)
        if seconds <= RETRY_PAUSE.total_seconds():
            raise LimitReached("duration")
        await self._sleep(RETRY_PAUSE.total_seconds())

    def _seconds(self, stage: Stage) -> tuple[float, bool]:
        """How long the call may last, and whether the time of the analysis ends it."""
        most = CALL_TIME.total_seconds()
        if self._analysis is None:
            if stage != "prepare":
                raise AnalysisStopped  # nothing is read nor written before the approval
            return most, False
        end = self._analysis.approved_at + self._limits.duration
        if stage == "read":
            end -= WRITING_TIME
        left = (end - self._clock.now()).total_seconds()
        if left <= 0:
            raise LimitReached("duration")
        return min(left, most), left < most

    def announce(self, shares: Sequence[int]) -> tuple[int, bool]:
        """The maximum cost to show for a plan that reads `shares` characters of its documents, in
        their order, and whether it may be reached before the last one (plan « Maximum annoncé »):
        what was spent, an estimate of the readings, then the writing and two attempts at the
        largest reading, at their most: the cost of the first one may stay unknown.
        `LimitReached`: the first reading would already be refused, the plan could only fail."""
        most = self._limits.cost_micros
        first = reserved_micros(self._entry, min(shares[0], PART_BYTES))
        if self.spent_micros + first + self._writing_reserve > most:
            raise LimitReached("cost")
        sizes = [math.ceil(share * ESTIMATED_BYTES_PER_CHARACTER) for share in shares]
        parts = sum(math.ceil(size / PART_BYTES) for size in sizes)
        # Priced as calls of the average part: all of them as one call would be a long prompt, at
        # a price that none of them has.
        tokens = {
            "input_tokens": math.ceil(sum(sizes) / 2 / parts),
            "output_tokens": ESTIMATED_OUTPUT_TOKENS,
        }
        reading_estimate = spent_micros(self._entry, tokens)
        assert reading_estimate is not None  # the usage is given
        estimate = parts * reading_estimate
        around = MAX_INPUT_BYTES - PART_BYTES  # the prompt
        largest = min(max(shares) * MOST_BYTES_PER_CHARACTER, PART_BYTES)
        reading = reserved_micros(self._entry, largest + around)
        wanted = self.spent_micros + estimate + MAX_FAILURES * reading + self._writing_reserve
        return min(wanted, most), wanted > most

    def count_search(self, *, ranking: bool = False) -> None:
        """Counted before it is launched. The last one is kept for `ranking`: the order of the
        passages in the documents that are too long."""
        if self.searches_used >= self._limits.searches - (0 if ranking else 1):
            raise LimitReached("searches")
        self.searches_used += 1

    def count_characters(self, characters: int) -> None:
        """The text of documents given to the model."""
        self.characters_left -= characters

    def may_try(self, document_id: UUID) -> bool:
        return self._failures[document_id] < MAX_FAILURES

    def count_failure(self, document_id: UUID) -> None:
        self._failures[document_id] += 1


def _size(messages: Sequence[BaseMessage], tools: Sequence[Tool]) -> int:
    """The bytes of a call, its tools included (`input_bytes`, the measure of every paid call).
    Only plain texts of the system and of the user: the Analyst sends nothing else."""
    if not all(
        isinstance(message, SystemMessage | HumanMessage) and isinstance(message.content, str)
        for message in messages
    ):
        raise ValueError("a call holds only texts of the system and of the user")
    size = input_bytes(messages, tools)
    if size > MAX_INPUT_BYTES:
        raise ValueError("a call is larger than the maximum its cost is reserved for")
    return size
