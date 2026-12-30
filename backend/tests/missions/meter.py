"""What a passage may use, and what it used, the same way for every mode (spec 032, FR-10, FR-15;
plan P3).

`Meter` listens to every model built by `metered(factory, meter)`, whoever calls it: the agents of
Forge, the single model, the witness. Before each call it compares the time and the cost of the
passage with its limit, then the cost of the campaign with its cap; beyond, it raises `Stopped`
from the callback, so the call never leaves, and neither does any later call of the passage. The
cost of a call is known after it only: a limit holds within the error of one estimate (spec 005).
"""

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from app.core.llm import ModelEntry, refused_unbilled, spent_micros
from app.core.llm.factory import ModelFactory
from tests.evaluations.execution import CapReached, CostCap
from tests.evaluations.metrics import Cost

StopReason = Literal["cost", "time", "turns"]


@dataclass(frozen=True)
class Limit:
    usd: float
    seconds: float


Budget = Literal["equal", "capped"]
LIMITS: Final[dict[Budget, Limit]] = {"equal": Limit(0.20, 600), "capped": Limit(1.0, 1_800)}


class Stopped(Exception):
    """The next call would exceed the limit of the passage, or the cap of the campaign."""

    def __init__(self, reason: Literal["cost", "time", "campaign"]) -> None:
        super().__init__(f"stopped before a call: {reason}")
        self.reason = reason


@dataclass(frozen=True)
class Work:
    """What the models did for a passage. Tokens are None once a call did not tell its own, and its
    cost is then its estimate. `repeated`: calls of a model or of a tool identical to an earlier
    one. `retries`: calls made just after an error; `recovered`: those that answered."""

    calls: int = 0
    input_tokens: int | None = 0
    output_tokens: int | None = 0
    usd: float = 0.0
    seconds: float = 0.0
    repeated: int = 0
    errors: int = 0
    retries: int = 0
    recovered: int = 0
    stopped: StopReason | None = None


@dataclass
class _Call:
    entry: ModelEntry
    estimate: Cost
    retry: bool


@dataclass
class _Passage:
    limit: Limit
    began: float
    work: Work = field(default_factory=Work)
    running: dict[UUID, _Call] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    failed: bool = False  # the last call that ended was an error
    campaign_over: bool = False
    written: str = ""  # the last text of a model


class Meter:
    """One per campaign; `start` then `finish` around each passage, one at a time."""

    def __init__(
        self, cap: CostCap | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.cap = cap or CostCap(float("inf"))
        self._clock = clock
        self._passage: _Passage | None = None

    def start(self, limit: Limit) -> None:
        self._passage = _Passage(limit, self._clock())

    def again(self) -> None:
        """What was done so far only prepared the passage: it is not measured, and the limit starts
        afresh. The cap of the campaign keeps what it cost (spec 039)."""
        before = self._now()
        self._passage = _Passage(before.limit, self._clock(), campaign_over=before.campaign_over)

    def finish(self) -> Work:
        """What the passage used. `CapReached` when the campaign stopped it: it does not count."""
        passage = self._now()
        self._passage = None
        if passage.campaign_over:
            raise CapReached("Plafond de la campagne atteint : arrêt avant l'appel suivant.")
        return replace(passage.work, seconds=self._clock() - passage.began)

    @property
    def written(self) -> str:
        """The last text a model wrote for the passage: raw, before any check of its citations."""
        return self._now().written

    @property
    def errors(self) -> int:
        return self._now().work.errors

    def _now(self) -> _Passage:
        if self._passage is None:
            raise RuntimeError("a model was called, or finished, outside of a passage")
        return self._passage

    # --- told by the listeners ---

    def before(self, run: UUID, entry: ModelEntry, messages: list[BaseMessage], tools: Any) -> None:
        passage = self._now()
        estimate = self.cap.estimate(entry, messages)
        pending = sum(call.estimate.usd or 0 for call in passage.running.values())
        wanted = pending + (estimate.usd or 0)
        if passage.campaign_over:
            raise Stopped("campaign")
        if passage.work.stopped == "cost" or passage.work.usd + wanted > passage.limit.usd:
            passage.work = replace(passage.work, stopped="cost")
            raise Stopped("cost")
        if self._clock() - passage.began >= passage.limit.seconds:
            passage.work = replace(passage.work, stopped="time")
            raise Stopped("time")
        try:
            self.cap.before_call(Cost("estimated", wanted))
        except CapReached:
            passage.campaign_over = True
            raise Stopped("campaign") from None
        retry, passage.failed = passage.failed, False
        passage.running[run] = _Call(entry, estimate, retry)
        sent = [(m.type, m.content, getattr(m, "tool_calls", None)) for m in messages]
        passage.work = replace(
            passage.work,
            calls=passage.work.calls + 1,
            retries=passage.work.retries + retry,
            repeated=passage.work.repeated + self._again(passage, ["model", sent, tools]),
        )

    def after(self, run: UUID, answer: AIMessage | None) -> None:
        passage = self._now()
        call = passage.running.pop(run, None)
        if call is None:
            return
        usage = answer.usage_metadata if answer is not None else None
        self._spend(passage, call, usage)
        if answer is not None and answer.text:
            passage.written = answer.text
        asked = answer.tool_calls if answer is not None else []
        repeated = sum(self._again(passage, ["tool", t["name"], t["args"]]) for t in asked)
        passage.work = replace(
            passage.work,
            repeated=passage.work.repeated + repeated,
            recovered=passage.work.recovered + call.retry,
        )

    def failed(self, run: UUID, error: BaseException) -> None:
        passage = self._now()
        call = passage.running.pop(run, None)
        if call is None:
            return
        free = isinstance(error, Exception) and refused_unbilled(call.entry, error)
        self._spend(passage, call, {"input_tokens": 0, "output_tokens": 0} if free else None)
        passage.failed = True
        passage.work = replace(passage.work, errors=passage.work.errors + 1)

    def _spend(self, passage: _Passage, call: _Call, usage: Mapping[str, Any] | None) -> None:
        given = usage["input_tokens"] if usage else None
        written = usage["output_tokens"] if usage else None
        actual = _cost(call.entry, usage)
        self.cap.after_call(actual, estimate=call.estimate)
        if written:
            self.cap.observe(call.entry.id, written)
        spent = actual.usd if actual.status == "estimated" else None
        if actual.status == "unknown":
            spent = call.estimate.usd
        work = passage.work
        passage.work = replace(
            work,
            usd=work.usd + (spent or 0),
            input_tokens=_sum(work.input_tokens, given),
            output_tokens=_sum(work.output_tokens, written),
        )

    @staticmethod
    def _again(passage: _Passage, what: Any) -> bool:
        written = json.dumps(what, sort_keys=True, default=str, ensure_ascii=False)
        digest = hashlib.sha256(written.encode("utf-8", "surrogatepass")).hexdigest()
        seen = digest in passage.seen
        passage.seen.add(digest)
        return seen


def _cost(entry: ModelEntry, usage: Mapping[str, Any] | None) -> Cost:
    """What Forge counts for this call: the price of a long prompt, and that of the cache (spec
    038)."""
    if entry.pricing == "platform":
        return Cost("platform")
    if entry.cost is None or usage is None:
        return Cost("unknown")
    if not usage["input_tokens"] and not usage["output_tokens"]:
        return Cost("estimated", 0.0)
    micros = spent_micros(entry, usage)
    return Cost("unknown") if micros is None else Cost("estimated", micros / 1_000_000)


def _sum(total: int | None, more: int | None) -> int | None:
    return None if total is None or more is None else total + more


class _Listener(BaseCallbackHandler):
    """The calls of one model of the catalog. Inline, and its exceptions are raised: that is what
    keeps a call from leaving."""

    run_inline = True
    raise_error = True

    def __init__(self, meter: Meter, entry: ModelEntry) -> None:
        self._meter, self._entry = meter, entry

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        tools = (kwargs.get("invocation_params") or {}).get("tools")
        self._meter.before(run_id, self._entry, [m for batch in messages for m in batch], tools)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        generation = response.generations[0][0] if response.generations else None
        message = generation.message if isinstance(generation, ChatGeneration) else None
        self._meter.after(run_id, message if isinstance(message, AIMessage) else None)

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._meter.failed(run_id, error)


def metered(factory: ModelFactory, meter: Meter) -> ModelFactory:
    """`factory`, every model of which tells `meter` about its calls."""

    def build(entry: ModelEntry) -> BaseChatModel:
        model = factory(entry)
        assert model.callbacks is None or isinstance(model.callbacks, list)
        model.callbacks = [*(model.callbacks or []), _Listener(meter, entry)]
        return model

    return build
