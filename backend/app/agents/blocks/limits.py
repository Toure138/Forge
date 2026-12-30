"""« Limiter »: the only way to the model, and what a run has left, an analysis of the Analyst or a
segment of a workflow (spec 012; plan « Les cinq parties », « Coût maximal », « Limites »; FR-11,
FR-12, FR-18, FR-25; spec 018, FR-22, FR-23).

`Meter.call` does, in this order: is the model still permitted, is the run still at work (its lease
extended), is there time, does the most this call can cost fit; then the call, with no
connection held; then the real cost replaces the reservation. A call that the provider refused
without billing it costs nothing (`refused_unbilled`); any other that fails, is cut or does not say
what it used keeps its whole reservation. A `SpendingError` (spec 013: the account of the person
refuses the call, or cannot be used) goes through as it is: that call never took place. Neither the
request, nor the model, nor a document reaches these limits: they come from the settings and from
the approved plan.

Several calls may run at the same time (spec 034, plan P2). Each keeps its own reservation; one that
does not fit in what is left waits for the others, which give back what they did not spend, and is
refused only when none is under way: the limits stay those of one call after the other. `halt`
refuses every call that follows, and lets those under way end, to count their real cost.

The bound relies on a model built from `bounded(entry, OUTPUT_TOKENS)`: one request per call, its
output capped, the reasoning included. A run may call several models (spec 038): each call is
counted at the price of the one it is given, which a `MeteredModel` tells; any other is that of the
meter.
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

from app.core.clock import Clock
from app.core.config import Settings
from app.core.llm import (
    MeteredModel,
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
from app.schemas.analyses import AnalysisLimit
from app.services.spending import PrepaidAccount

logger = logging.getLogger("forge.agents")

# Of one call: the output, reasoning included, and the input, its tools included. Below the
# 100 000 tokens where a provider starts to charge more (plan « Garantie »).
OUTPUT_TOKENS: Final = 16_000
MAX_INPUT_BYTES: Final = 95_000
PART_BYTES: Final = 90_000  # of a document in one reading, escaped and delimited
CALL_TIME: Final = timedelta(minutes=5)  # shorter than the lease of a run
WRITING_TIME: Final = timedelta(minutes=5)  # kept at the end for one writing
MAX_FAILURES: Final = 2  # per document (FR-11)
RETRY_PAUSE: Final = timedelta(seconds=15)  # before trying a provider that is busy again
# The estimate shown in the plan, never the account: a token for two bytes, this output per part,
# and what accents, escaping and delimiters add to a character.
ESTIMATED_OUTPUT_TOKENS: Final = 4_000
ESTIMATED_BYTES_PER_CHARACTER: Final = 1.2
PAGE_CHARACTERS: Final = 3_000  # a document has no page once extracted: this many make one
SUPPOSED_PAGES: Final = 20  # of a document whose size is not known yet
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
    """The run is not at work: stopped, over, replaced, or approved by someone else."""


class Halted(AnalysisStopped):
    """The run needs nothing more: another part of it is over (`Meter.halt`)."""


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
    """What one run may use; for an analysis, its preparation included (Q4)."""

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
class ApprovedRun:
    """A run that its person started or approved, `started_at`. `keep_running`, given by the
    caller, tells whether it is still at work, and extends its lease: the meter asks before each
    call. It must ask the database AS this person: an approval given by anyone else is worth
    nothing. `worked`: the time it already used before (spec 018: what came before a wait)."""

    started_at: datetime
    keep_running: Callable[[], Awaitable[bool]]
    worked: timedelta = timedelta(0)


class Meter:
    """The account of one preparation (`run` None) or of one run. `still_permitted` reads the
    levels of the bases and the rules again: given by the route, the only caller of `decide()`.
    `spent_micros` and `searches_used` are what was already used before, while preparing.

    A reading always leaves enough for the `writings` still to come, each at the most one call can
    cost, and `writing_time` for all of them.

    `account`, which pays for the calls of a run, tells what they cost: it knows better than
    their usage when a call broke off (spec 013). Its reservation is what `limits` leave, so the
    meter always stops first, with enough left to write."""

    def __init__(
        self,
        entry: ModelEntry,
        limits: Limits,
        *,
        still_permitted: Callable[[], Awaitable[bool]],
        run: ApprovedRun | None,
        clock: Clock,
        spent_micros: int = 0,
        searches_used: int = 0,
        account: PrepaidAccount | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        writings: int = 1,
        writing_time: timedelta = WRITING_TIME,
    ) -> None:
        self._entry = bounded(entry, OUTPUT_TOKENS)
        self._limits = limits
        self._still_permitted = still_permitted
        self._run = run
        self._clock = clock
        self._sleep = sleep
        self.entry, self.limits = entry, limits  # as they were given
        self._largest_call = largest_call(entry)
        self.keep_for_writings(writings, writing_time)
        self._failures: Counter[UUID] = Counter()
        self._account, self._spent_before = account, spent_micros
        self.spent_micros = spent_micros
        self.searches_used = searches_used
        self.characters_left = limits.characters
        self.max_documents = limits.documents
        # For the usage log; the tokens are None once a call did not tell them.
        self.calls = 0
        self.models: set[str] = set()  # those called
        self._tokens = [0, 0]
        self._untold = 0  # calls under way, or that never told what they used
        self._under_way = 0
        self._ended = asyncio.Event()  # one of them, since it was last cleared
        self._halted = False

    @property
    def input_tokens(self) -> int | None:
        return None if self._untold else self._tokens[0]

    @property
    def output_tokens(self) -> int | None:
        return None if self._untold else self._tokens[1]

    def halt(self) -> None:
        """No call follows (`Halted`), until `resume`."""
        self._halted = True

    def resume(self) -> None:
        self._halted = False

    def keep_for_writings(self, writings: int, time: timedelta) -> None:
        """What the next readings leave: a run that knows its writings to come says so again as they
        are done (spec 033)."""
        self.keep(writings * self._largest_call, time)

    def keep(self, micros: int, time: timedelta) -> None:
        """The same, when the writings to come do not all have the same model (spec 038)."""
        self._writing_reserve, self._writing_time = micros, time

    def has_room(self, micros: int) -> bool:
        """Whether that much is left now, beside the calls under way and what is kept."""
        return self.spent_micros + micros + self._writing_reserve <= self._limits.cost_micros

    async def check(self) -> None:
        """The model is still permitted, then the run still at work, its lease extended."""
        if self._halted:
            raise Halted
        if not await self._still_permitted():
            raise ModelNotPermitted
        if self._run is not None and not await self._run.keep_running():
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
        entry = self._entry_of(model)
        size = _size(messages, tools)
        reserve = reserved_micros(entry, size)
        while True:
            await self.check()
            seconds, last = self._seconds(stage)
            kept = self._writing_reserve if stage == "read" else 0
            if self.spent_micros + reserve + kept <= self._limits.cost_micros:
                break
            if not self._under_way:
                raise LimitReached("cost")
            self._ended.clear()
            await self._ended.wait()

        self.spent_micros += reserve
        self.calls += 1
        self.models.add(entry.id)
        self._under_way += 1
        self._untold += 1  # until this call tells its own: the run may be cut and logged meanwhile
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
            if not timer.expired() and refused_unbilled(entry, error):
                usage = _NOTHING
            category = "timeout" if timer.expired() else classify_provider_error(error)
            logger.warning(
                "analysis_call_failed stage=%s model_id=%s category=%s error_class=%s",
                stage,
                entry.id,
                category,
                type(error).__name__,
            )
            raise CallFailed(category) from error
        finally:
            spent = 0 if usage is _NOTHING else spent_micros(entry, usage)
            if spent is not None:
                self.spent_micros += spent - reserve
                self._untold -= 1
                self._tokens[0] += usage["input_tokens"]
                self._tokens[1] += usage["output_tokens"]
            self._under_way -= 1
            # Only once alone: the account does not hold yet what the others are about to reserve.
            if self._account is not None and not self._under_way:
                self.spent_micros = self._spent_before + self._account.spent_micros
            self._ended.set()
        return answer

    def _entry_of(self, model: BaseChatModel) -> ModelEntry:
        if isinstance(model, MeteredModel) and model.entry.id != self._entry.id:
            return bounded(model.entry, OUTPUT_TOKENS)
        return self._entry

    @property
    def seconds_left(self) -> float:
        """Before the time of the run is over; 0 when nothing was approved."""
        if self._run is None:
            return 0
        end = self._run.started_at + self._limits.duration - self._run.worked
        return max(0, (end - self._clock.now()).total_seconds())

    async def pay(self, micros: int, work: Callable[[], Awaitable[bool]]) -> None:
        """Something else than a call to a model, at a known price (spec 037): set aside, then done.
        `work` tells whether it is to be paid; it is when that is not known. `LimitReached`: it is
        not done."""
        await self.check()
        if self.spent_micros + micros > self._limits.cost_micros:
            raise LimitReached("cost")
        paid = None if self._account is None else await self._account.reserve(micros, answer=False)
        self.spent_micros += micros
        if not await work():
            self.spent_micros -= micros
            if self._account is not None and paid is not None:
                await self._account.settle(paid, 0)

    async def pause(self, failed: CallFailed, stage: Stage) -> None:
        """Before a second attempt: a provider that is saturated or unavailable is given a moment;
        any other failure is tried again at once. Nothing is held meanwhile, and the next `call`
        asks again whether the run is still at work. `LimitReached`: no time left for it."""
        if failed.category not in _BUSY:
            return
        seconds, _ = self._seconds(stage)
        if seconds <= RETRY_PAUSE.total_seconds():
            raise LimitReached("duration")
        await self._sleep(RETRY_PAUSE.total_seconds())

    def _seconds(self, stage: Stage) -> tuple[float, bool]:
        """How long the call may last, and whether the time of the run ends it."""
        most = CALL_TIME.total_seconds()
        if self._run is None:
            if stage != "prepare":
                raise AnalysisStopped  # nothing is read nor written before the approval
            return most, False
        end = self._run.started_at + self._limits.duration - self._run.worked
        if stage == "read":
            end -= self._writing_time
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
        estimate = estimated_readings(self._entry, shares)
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


def estimated_readings(entry: ModelEntry, shares: Sequence[int]) -> int:
    """What reading `shares` characters of as many documents should cost: shown, never the account.
    Priced as calls of the average part: all of them as one call would be a long prompt, at a price
    that none of them has."""
    sizes = [math.ceil(share * ESTIMATED_BYTES_PER_CHARACTER) for share in shares]
    parts = sum(math.ceil(size / PART_BYTES) for size in sizes)
    tokens = {
        "input_tokens": math.ceil(sum(sizes) / 2 / parts),
        "output_tokens": ESTIMATED_OUTPUT_TOKENS,
    }
    estimate = spent_micros(entry, tokens)
    assert estimate is not None  # the usage is given
    return parts * estimate


def largest_call(entry: ModelEntry) -> int:
    """The most one call can cost."""
    return reserved_micros(bounded(entry, OUTPUT_TOKENS), MAX_INPUT_BYTES)


def _size(messages: Sequence[BaseMessage], tools: Sequence[Tool]) -> int:
    """The bytes of a call, its tools included (`input_bytes`, the measure of every paid call).
    Only plain texts of the system and of the user: the parts send nothing else."""
    if not all(
        isinstance(message, SystemMessage | HumanMessage) and isinstance(message.content, str)
        for message in messages
    ):
        raise ValueError("a call holds only texts of the system and of the user")
    size = input_bytes(messages, tools)
    if size > MAX_INPUT_BYTES:
        raise ValueError("a call is larger than the maximum its cost is reserved for")
    return size
