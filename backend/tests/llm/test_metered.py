"""The metered model (spec 013, T007; plan « Le passage unique »; ADR-0015): nothing that an agent
can do with its model reaches a paid provider before the account has set the cost aside.

The fake account keeps the order of what it is asked; the real clients are pointed at a fake
server on the loopback, so that what is counted is what they really send and report.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import suppress
from typing import Any

import anyio
import pytest
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_core.runnables import RunnableBinding
from langchain_core.tools import tool

from app.agents.assistant import graph as assistant
from app.core.config import Settings
from app.core.llm import (
    MeteredModel,
    ModelEntry,
    SpendingError,
    bounded,
    classify_provider_error,
    get_chat_model,
    input_bytes,
    reserved_micros,
)
from app.services.spending import SpendingRefused, SpendingUnavailable
from tests.fakes.catalog import TEST_CATALOG, TEST_KEYS
from tests.fakes.models import FakeEntryModel, FakeModels, gemini_refusal
from tests.fakes.provider_server import FakeProviderServer
from tests.fakes.spending import FakeAccount

OUTPUT = 16_000
GEMINI = bounded(TEST_CATALOG.require("google_genai:gemini-test"), OUTPUT)
CLAUDE = bounded(TEST_CATALOG.require("anthropic:claude-opus-5-5"), OUTPUT)
GPT = bounded(TEST_CATALOG.require("openai:gpt-test"), OUTPUT)
LOCAL = bounded(TEST_CATALOG.require("ollama:local-test"), OUTPUT)
QUESTION: list[BaseMessage] = [HumanMessage("Quel est le préavis ?")]


class Pauses:
    """The pauses before the new attempts, without waiting."""

    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


def metered(models: FakeModels, account: FakeAccount | None, entry: ModelEntry = GEMINI) -> Any:
    return MeteredModel(models(entry), entry, account, sleep=Pauses())


def real(entry: ModelEntry, server: FakeProviderServer) -> BaseChatModel:
    """The real client of `entry`, on the fake server."""
    url = server.base_url
    settings = Settings(
        _env_file=None,
        **TEST_KEYS,
        anthropic_base_url=url,
        google_base_url=url,
        openai_base_url=url,
    )
    return get_chat_model(entry, settings)


async def read(chunks: AsyncIterator[Any]) -> str:
    return "".join([chunk.text async for chunk in chunks])


# --- every path of the real agent -------------------------------------------------------------

LONG = "Le bail prévoit un préavis de trois mois. " * 1_500


def deep_agent_script(messages: list[BaseMessage]) -> AIMessage:
    """`assistant` first delegates, its sub-agent answers, then it concludes; and it summarizes its
    conversation when asked to."""
    system = messages[0].text
    if not isinstance(messages[0], SystemMessage):
        return AIMessage("Résumé des échanges")
    if "You research one question" in system:
        return AIMessage("Trois mois")
    if isinstance(messages[-1], HumanMessage):
        task = {"description": "Cherche le préavis", "subagent_type": "researcher"}
        return AIMessage("Je délègue", tool_calls=[{"name": "task", "args": task, "id": "t1"}])
    return AIMessage("Le préavis est de trois mois")


@pytest.mark.parametrize("mode", ["invoke", "stream"])
async def test_every_call_reserves_first(mode: str) -> None:
    """FR-6, FR-9, AC-4: the real `assistant` of deepagents, with a sub-agent AND an automatic
    summary (which calls the model outside of the middlewares): four calls, each reserved before it
    leaves, for the exact size of what is sent, and settled at its real cost."""
    account = FakeAccount()
    before: list[tuple[int, int]] = []

    def answer(messages: list[BaseMessage]) -> AIMessage:
        before.append((len(account.reserved), len(account.open)))
        return deep_agent_script(messages)

    models = FakeModels(default=answer, usage=(1_000, 50))
    contained = models(GEMINI)
    contained.profile = {"max_input_tokens": 50_000}
    agent = assistant.build(MeteredModel(contained, GEMINI, account))
    turns: list[Any] = [HumanMessage(LONG), AIMessage(LONG), HumanMessage(LONG), AIMessage(LONG)]
    asked = {"messages": [*turns, HumanMessage("Quel est le préavis ?")]}

    if mode == "invoke":
        shown = (await agent.ainvoke(asked))["messages"][-1].text
    else:
        chunks = agent.astream(asked, stream_mode="messages")
        shown = "".join([chunk.text async for chunk, _ in chunks if chunk.type.startswith("AI")])

    assert shown.endswith("Le préavis est de trois mois")
    kinds = [type(messages[0]).__name__ for messages in models.received]
    assert kinds.count("SystemMessage") == 3 and len(kinds) == 4  # the summary has no system
    assert before == [(1, 1), (2, 1), (3, 1), (4, 1)]
    for amount, messages in zip(account.reserved, models.received, strict=True):
        assert amount >= reserved_micros(GEMINI, input_bytes(messages))
    assert account.settled == [1_000 * 1 + 50 * 2] * 4
    assert not account.open


# --- what the real clients send and report ----------------------------------------------------


def _events(*bodies: dict[str, Any]) -> str:
    return "".join(f"data: {json.dumps(body)}\n\n" for body in bodies)


def _gemini(text: str, usage: dict[str, int], **more: Any) -> dict[str, Any]:
    candidate = {"content": {"role": "model", "parts": [{"text": text}]}, **more}
    return {"candidates": [candidate], "usageMetadata": usage, "modelVersion": "gemini-test"}


def _google_usage(written: int, thought: int) -> dict[str, int]:
    return {
        "promptTokenCount": 1_000,
        "candidatesTokenCount": written,
        "thoughtsTokenCount": thought,
        "totalTokenCount": 1_000 + written + thought,
    }


# Google repeats the total so far in every event; its client turns it into differences.
GEMINI_PARTS = (
    _gemini("Trois ", _google_usage(2, 300)),
    _gemini("mois, ", _google_usage(5, 300)),
    _gemini("au plus.", _google_usage(9, 320), finishReason="STOP"),
)
CLAUDE_EVENTS: tuple[dict[str, Any], ...] = (
    {
        "type": "message_start",
        "message": {
            "id": "m",
            "type": "message",
            "role": "assistant",
            "content": [],
            "model": "claude",
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 1_000, "output_tokens": 1},
        },
    },
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    {
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "text_delta", "text": "Trois mois, au plus."},
    },
    {"type": "content_block_stop", "index": 0},
    {
        "type": "message_delta",
        "delta": {"stop_reason": "end_turn", "stop_sequence": None},
        "usage": {"input_tokens": 1_000, "output_tokens": 329},
    },
    {"type": "message_stop"},
)
CLAUDE_BODY = "".join(
    f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in CLAUDE_EVENTS
)


def _gpt(choices: list[dict[str, Any]], usage: dict[str, int] | None = None) -> dict[str, Any]:
    chunk = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "gpt"}
    return {**chunk, "choices": choices, "usage": usage}


GPT_BODY = (
    _events(
        _gpt([{"index": 0, "delta": {"role": "assistant", "content": "Trois mois, au plus."}}]),
        _gpt([{"index": 0, "delta": {}, "finish_reason": "stop"}]),
        _gpt([], {"prompt_tokens": 1_000, "completion_tokens": 329, "total_tokens": 1_329}),
    )
    + "data: [DONE]\n\n"
)
SSE = "text/event-stream"


@tool
def search(question: str) -> str:
    """Cherche une réponse dans les contrats."""
    return ""


@pytest.mark.parametrize("mode", ["ainvoke", "astream"])
@pytest.mark.parametrize(
    ("entry", "body"),
    [(GEMINI, _events(*GEMINI_PARTS)), (CLAUDE, CLAUDE_BODY), (GPT, GPT_BODY)],
    ids=["google", "anthropic", "openai"],
)
async def test_streamed_usage_is_the_sum_of_the_chunks(
    entry: ModelEntry, body: str, mode: str
) -> None:
    """FR-7, R1: 1 000 tokens read and 329 written, reasoning included, as each provider spreads
    them over its stream. What is reserved covers what the real client sends, tools included, in
    one request; the answer is the one that the client would give without the account."""
    account = FakeAccount()
    with FakeProviderServer(200, body, content_type=SSE) as server:
        model = MeteredModel(real(entry, server), entry, account).bind_tools([search])
        if mode == "ainvoke":
            answer = (await model.ainvoke(QUESTION)).text
        else:
            answer = await read(model.astream(QUESTION))
        (request,) = server.requests

    assert answer == "Trois mois, au plus."
    assert entry.cost is not None
    price = entry.cost
    assert account.settled == [1_000 * price.input_usd_per_mtok + 329 * price.output_usd_per_mtok]
    # A token covers at least a byte: were every byte sent one of them, the reservation holds.
    keys = ("system", "systemInstruction", "messages", "contents", "tools")
    sent = json.dumps({key: request.json[key] for key in keys if key in request.json})
    assert "Cherche une r" in sent and "answer" not in request.json
    assert account.reserved[0] >= (
        len(sent) * price.input_usd_per_mtok + OUTPUT * price.output_usd_per_mtok
    )


# --- what stays counted -----------------------------------------------------------------------


class Scripted(FakeEntryModel):
    """Streams what `parts` gives, one fragment or one failure at a time."""

    parts: list[Any]

    async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[ChatGenerationChunk]:
        self._calls.append(self.model_id)
        for part in self.parts:
            if isinstance(part, BaseException):
                raise part
            if callable(part):
                await part()
                continue
            yield part.model_copy(deep=True)


def fragments(usage: tuple[int, int] | None) -> list[ChatGenerationChunk]:
    """The chunks of an answer that said why it ended."""

    class Keep(FakeEntryModel):
        pass

    model = Keep(model_id="x", messages=iter([AIMessage("Trois mois")]))
    model._usage = usage
    return list(model._stream(QUESTION))


def scripted(parts: Sequence[Any], account: FakeAccount) -> MeteredModel:
    contained = Scripted(model_id=GEMINI.id, messages=iter(()), parts=list(parts))
    return MeteredModel(contained, GEMINI, account, sleep=Pauses())


async def test_cut_or_silent_call_keeps_the_whole_reservation() -> None:
    """FR-7, FR-15, AC-5: the whole reservation stays counted when the provider does not say what
    it used, when the stream breaks off or stops without saying why, even after a partial usage,
    when the reader goes away, and when the run is cancelled; the account is told in every case."""
    whole = fragments((1_000, 50))
    partial = whole[0].model_copy(deep=True)
    partial.message.usage_metadata = {  # type: ignore[attr-defined]
        "input_tokens": 1_000,
        "output_tokens": 1,
        "total_tokens": 1_001,
    }
    broken: dict[str, list[Any]] = {
        "no usage": fragments(None),
        "broken off": [partial, ConnectionError("cut")],
        "no end": [partial],
    }
    for name, parts in broken.items():
        account = FakeAccount()
        with suppress(ConnectionError):
            await read(scripted(parts, account).astream(QUESTION))
        assert account.settled == [None], name

    account = FakeAccount()
    silent = metered(FakeModels(default=["Trois mois"]), account)
    assert (await silent.ainvoke(QUESTION)).text == "Trois mois"
    assert account.settled == [None]

    account = FakeAccount()
    reading = scripted(whole, account).astream(QUESTION)
    await anext(reading)
    await reading.aclose()  # type: ignore[attr-defined]
    assert account.settled == [None]


class SlowAccount(FakeAccount):
    """Settles as the real one does: it waits for the database."""

    async def settle(self, reservation_id: Any, spent_micros: int | None) -> None:
        await asyncio.sleep(0.01)
        await super().settle(reservation_id, spent_micros)


@pytest.mark.parametrize("mode", ["ainvoke", "astream"])
async def test_cancelled_call_is_settled(mode: str) -> None:
    """AC-5: the person closes the page while the model writes: the account is still told, by a
    write that the cancellation does not reach."""
    account = SlowAccount()
    writing = asyncio.Event()

    async def hangs() -> None:
        writing.set()
        await asyncio.sleep(30)

    model = scripted([fragments(None)[0], hangs], account)
    if mode == "ainvoke":
        model.streaming = True

    async def ask() -> None:
        if mode == "ainvoke":
            await model.ainvoke(QUESTION)
        else:
            await read(model.astream(QUESTION))

    async with anyio.create_task_group() as group:
        group.start_soon(ask)
        await writing.wait()
        group.cancel_scope.cancel()
    assert account.settled == [None] and not account.open


# --- a busy provider --------------------------------------------------------------------------


def refusals(entry: ModelEntry, status: int, provider_class: Any = None) -> Exception:
    """The refusal of a whole request, as the clients raise it."""
    error = gemini_refusal(429 if status == 429 else 503)
    if provider_class is None:
        return error
    raised: Exception = provider_class("fake")
    raised.response = getattr(error, "response", None)  # type: ignore[attr-defined]
    raised.__cause__ = error.__cause__
    return raised


@pytest.mark.parametrize("mode", ["ainvoke", "astream"])
async def test_only_a_busy_provider_is_tried_again(mode: str) -> None:
    """R3: a 429, or a 5xx of Google, sends the same request again, twice at most, after a pause,
    under the same reservation. Nothing else does: a refused key, a 5xx that may be billed, a
    lost connection, an answer that began. The Analyst tries again by itself: never here."""

    async def ask(model: Any) -> str:
        return (
            (await model.ainvoke(QUESTION)).text
            if mode == "ainvoke"
            else await read(model.astream(QUESTION))
        )

    async def outcome(
        error: Callable[[], Exception], failures: int, entry: ModelEntry = GEMINI, **more: Any
    ) -> tuple[bool, int, list[float], FakeAccount]:
        left = [failures]
        account, pauses = FakeAccount(), Pauses()

        def script(messages: list[BaseMessage]) -> AIMessage:
            if left[0]:
                left[0] -= 1
                raise error()
            return AIMessage("Trois mois")

        models = FakeModels(default=script, usage=(1_000, 50))
        model = MeteredModel(models(entry), entry, account, sleep=pauses, **more)
        try:
            answered = await ask(model) == "Trois mois"
        except Exception as raised:
            assert getattr(raised, "is_retryable", False) is False  # nor by LangChain
            answered = False
        assert len(account.reserved) == 1 and not account.open
        return answered, len(models.calls), pauses.seconds, account

    busy = lambda: gemini_refusal(429)  # noqa: E731
    answered, calls, pauses, account = await outcome(busy, 2)
    assert (answered, calls, len(pauses)) == (True, 3, 2)
    assert account.settled == [1_100]  # one answer, one cost
    assert 0 < sum(pauses) <= 10
    answered, calls, _, account = await outcome(lambda: gemini_refusal(503), 1)
    assert (answered, calls) == (True, 2)
    answered, calls, _, account = await outcome(busy, 9)
    assert (answered, calls, account.settled) == (False, 3, [0])
    answered, calls, pauses, account = await outcome(busy, 9, retries=0)
    assert (answered, calls, pauses, account.settled) == (False, 1, [], [0])

    # A 5xx of another provider may be billed; its 429 is not.
    failed = lambda: refusals(CLAUDE, 503, ModelAPIError)  # noqa: E731
    answered, calls, _, account = await outcome(failed, 1, CLAUDE)
    assert (answered, calls, account.settled) == (False, 1, [None])
    limited = lambda: refusals(CLAUDE, 429, ModelRateLimitError)  # noqa: E731
    answered, calls, _, _ = await outcome(limited, 1, CLAUDE)
    assert (answered, calls) == (True, 2)
    answered, calls, _, account = await outcome(lambda: ConnectionError("lost"), 1)
    assert (answered, calls, account.settled) == (False, 1, [None])

    # A refused key: not billed, not tried again, by the real client.
    with FakeProviderServer(401, {"error": {"code": 401, "message": "fake"}}) as server:
        account = FakeAccount()
        with pytest.raises(Exception, match="fake"):
            await ask(MeteredModel(real(GEMINI, server), GEMINI, account, sleep=Pauses()))
        assert (server.request_count, account.settled) == (1, [0])


async def test_answer_that_began_is_not_asked_again() -> None:
    """The text shown would be written twice, and the first part may be billed."""
    account = FakeAccount()
    model = scripted([fragments(None)[0], gemini_refusal(429)], account)
    with pytest.raises(Exception, match="fake refusal"):
        await read(model.astream(QUESTION))
    assert (len(account.reserved), account.settled) == (1, [None])
    assert len(model._model._calls) == 1  # type: ignore[attr-defined]


# --- who pays ---------------------------------------------------------------------------------


def test_paid_model_without_account_is_refused() -> None:
    """FR-8, AC-6: such a model does not even exist: no agent can receive it. Nor one whose price
    is not known, nor one whose client would hide several requests in a call."""
    models = FakeModels(default=["Trois mois"])
    unpriced = bounded(TEST_CATALOG.require("openai:gpt-unpriced-test"), OUTPUT)
    with pytest.raises(ValueError, match="needs an account"):
        MeteredModel(models(GEMINI), GEMINI, None)
    with pytest.raises(ValueError, match="no known price"):
        MeteredModel(models(unpriced), unpriced, FakeAccount())
    insistent = TEST_CATALOG.require("google_genai:gemini-test")  # three requests in a call
    with pytest.raises(ValueError, match="one request"):
        MeteredModel(models(insistent), insistent, FakeAccount())
    assert models.calls == []


async def test_platform_model_opens_no_account() -> None:
    """FR-8, AC-6: 0 $, even when the account is not there or cannot be used."""
    for account in (None, FakeAccount(unavailable=True), FakeAccount(calls_left=0)):
        model = metered(FakeModels(default=["Un", "Deux"], usage=(9, 9)), account, LOCAL)
        assert (await model.ainvoke(QUESTION)).text == "Un"
        assert await read(model.astream(QUESTION)) == "Deux"
        assert account is None or account.events == []


def test_synchronous_call_is_refused() -> None:
    """An account waits for the database: only asynchronous calls can be counted."""
    models, account = FakeModels(default=["Trois mois"]), FakeAccount()
    model = metered(models, account)
    for call in (
        model.invoke,
        lambda asked: list(model.stream(asked)),
        model.bind_tools([search]).invoke,
    ):
        with pytest.raises(RuntimeError, match="asynchronous"):
            call(QUESTION)
    assert (models.calls, account.events) == ([], [])


async def test_settings_that_change_the_price_are_refused() -> None:
    """Another model, a longer output or an input that is not measured would leave the bound."""
    models, account = FakeModels(default=["Trois mois"]), FakeAccount()
    for setting in ({"model": "other"}, {"max_tokens": 128_000}, {"cached_content": "c"}):
        with pytest.raises(ValueError, match="settings that a metered call does not take"):
            await metered(models, account).bind(**setting).ainvoke(QUESTION)
    assert (models.calls, account.events) == ([], [])


# --- a refusal of the account -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("account", "error"),
    [
        (FakeAccount(calls_left=0), SpendingRefused),
        (FakeAccount(unavailable=True), SpendingUnavailable),
    ],
    ids=["limit", "unavailable"],
)
async def test_refusal_is_neither_retried_nor_a_provider_error(
    account: FakeAccount, error: type[SpendingError]
) -> None:
    """R2, FR-10, AC-15: the summary of deepagents tries every other exception three times. A
    refusal is raised once, as it is, without any call; and it is not told as a failure of the
    provider, whatever caused it."""
    asked: list[int] = []

    class Counting(FakeAccount):
        async def reserve(self, amount_micros: int, *, answer: bool) -> Any:
            asked.append(amount_micros)
            return await account.reserve(amount_micros, answer=answer)

    models = FakeModels(default=deep_agent_script)
    contained = models(GEMINI)
    contained.profile = {"max_input_tokens": 50_000}
    agent = assistant.build(MeteredModel(contained, GEMINI, Counting()))
    turns: list[Any] = [HumanMessage(LONG), AIMessage(LONG), HumanMessage(LONG), AIMessage(LONG)]
    with pytest.raises(error) as raised:
        await agent.ainvoke({"messages": [*turns, HumanMessage("Et le préavis ?")]})
    assert (len(asked), models.calls) == (1, [])
    assert classify_provider_error(raised.value) is None

    caused = SpendingUnavailable("no account")
    caused.__cause__ = ModelAPIError("the database, or anything else")
    assert classify_provider_error(caused) is None


# --- the marked copy, and what is read on the model -------------------------------------------


async def test_answer_is_marked_for_the_account_alone() -> None:
    """R4: the copy marked as the answer is the same model on the same account. The mark reaches
    neither the provider nor the original."""
    received: list[dict[str, Any]] = []

    class Seen(FakeEntryModel):
        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            received.append({name: value for name, value in kwargs.items() if name != "stop"})
            return super()._generate(*args, **kwargs)

    account = FakeAccount()
    contained = Seen(model_id=GEMINI.id, messages=iter([AIMessage("a")] * 4))
    model = MeteredModel(contained, GEMINI, account)
    answering = model.for_answer()
    await answering.ainvoke(QUESTION)
    await read(answering.bind_tools([search]).astream(QUESTION))
    await model.ainvoke(QUESTION)
    assert account.answers == [True, True, False]
    assert [sorted(kwargs.keys() - {"run_manager"}) for kwargs in received] == [[], ["tools"], []]


def test_model_is_read_as_the_contained_one() -> None:
    """R12: deepagents chooses when to summarize from the profile, and its instructions from the
    provider and the name; the evaluations observe the calls through the callbacks. The contained
    model itself is given to nobody, not even with the tools."""
    with FakeProviderServer() as server:
        for entry in (GEMINI, CLAUDE, GPT):
            contained = real(entry, server)
            listener = AsyncCallbackHandler()
            contained.callbacks, contained.profile = [listener], {"max_input_tokens": 1_000}
            model = MeteredModel(contained, entry, FakeAccount())
            assert model.callbacks == [listener]
            assert model.profile == contained.profile
            assert model.model_name == entry.model_name
            assert model._llm_type == contained._llm_type
            assert model._get_ls_params() == contained._get_ls_params()
            assert model.max_output_tokens == OUTPUT
            bound = model.bind_tools([search])
            assert isinstance(bound, RunnableBinding) and bound.bound is model
            assert bound.kwargs == contained.bind_tools([search]).kwargs  # type: ignore[attr-defined]
            shown = repr(model) + repr(model._get_invocation_params())
            assert not any(key in shown for key in TEST_KEYS.values())


async def test_each_fragment_is_told_once() -> None:
    """The callbacks of the run hear each fragment once: the contained model tells them nothing."""

    class Listener(AsyncCallbackHandler):
        heard: list[str] = []  # noqa: RUF012

        async def on_llm_new_token(self, token: Any, **kwargs: Any) -> None:
            self.heard.append(token)

    listener = Listener()
    model = metered(FakeModels(default=["Trois mois"]), FakeAccount())
    await read(model.astream(QUESTION, config={"callbacks": [listener]}))
    assert "".join(listener.heard) == "Trois mois"
