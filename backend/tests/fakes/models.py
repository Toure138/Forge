"""Fake chat models, one per catalog entry (spec 003, plan P13, FR-34).

`FakeModels` is a model factory (`ModelEntry -> BaseChatModel`, the type of
`app.core.llm.factory.ModelFactory`, written out here so as not to import the real factory). Each
entry gets its OWN fake model, which answers with its scripted replies in order, or raises the
exception scripted for it. `calls` lists the model id of every model turn (so a test knows WHICH
model answered, AC-19), `built` the id of every model built, `received` the messages of every
model turn (what the model was given: spec 004, the context of a RAG run).

    models = FakeModels(default=["Bonjour"], by_model={"google_genai:gemini-test": ["Salut"]})
    client = world.client_as(world.carole, world.acme, models=models)
    ...
    assert models.calls == ["google_genai:gemini-test"]

Spec 012: a script may also be a function of the messages received, called at every turn (a model
that never stops asking); `usage` declares the tokens of every reply that does not carry its own;
`entries` lists the whole entry of every model built (its output cap, its attempts).

Spec 013: a streamed reply keeps its tool calls and its usage, and `bind_tools` gives a binding
that keeps the tools, like the real clients. A usage is declared only by `usage` or by the reply.
"""

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

import httpx
from google.genai.errors import ClientError
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.messages.tool import tool_call_chunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_google_genai.chat_models import GoogleAPIError, GoogleRateLimitError
from pydantic import PrivateAttr

from app.core.llm import ModelEntry

Reply = AIMessage | str
# The type of `app.core.llm.factory.ModelFactory`, written out (no import of the real factory).
ModelFactory = Callable[[ModelEntry], BaseChatModel]
ComputedReply = Callable[[list[BaseMessage]], Reply]
Script = Sequence[Reply] | BaseException | ComputedReply
Tokens = tuple[int, int]  # input, output (reasoning included)
Usage = Tokens | Callable[[list[BaseMessage]], Tokens]


class FakeEntryModel(GenericFakeChatModel):
    """Scripted chat model of one catalog entry; accepts `bind_tools` (needed by agents)."""

    model_id: str
    _calls: list[str] = PrivateAttr(default_factory=list)
    _received: list[list[BaseMessage]] = PrivateAttr(default_factory=list)
    _error: BaseException | None = PrivateAttr(default=None)
    _compute: ComputedReply | None = PrivateAttr(default=None)
    _usage: Usage | None = PrivateAttr(default=None)

    def bind_tools(
        self, tools: Sequence[Any], **kwargs: Any
    ) -> Runnable[LanguageModelInput, AIMessage]:
        given = {name: value for name, value in kwargs.items() if value is not None}
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools], **given)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        # One model turn, whether invoked or streamed (`_stream` calls `_generate`).
        self._calls.append(self.model_id)
        self._received.append(list(messages))
        if self._error is not None:
            raise self._error
        if self._compute is not None:
            (reply,) = _messages([self._compute(list(messages))])
            result = ChatResult(generations=[ChatGeneration(message=reply)])
        else:
            try:
                result = super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
            except StopIteration:
                raise RuntimeError(
                    f"fake model {self.model_id!r}: no scripted reply left"
                ) from None
        return self._with_usage(result, messages)

    def _pieces(self, text: str) -> list[str]:
        """The fragments a streamed text is cut into: one per word."""
        return [piece for piece in re.split(r"(\s)", text) if piece]

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        result = self._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        reply = result.generations[0].message
        assert isinstance(reply, AIMessage)
        fragments = [AIMessageChunk(content=piece) for piece in self._pieces(reply.text)]
        fragments += [
            AIMessageChunk(
                content="",
                tool_call_chunks=[
                    tool_call_chunk(
                        name=call["name"], args=json.dumps(call["args"]), id=call["id"], index=index
                    )
                ],
            )
            for index, call in enumerate(reply.tool_calls)
        ]
        last = fragments[-1] if fragments else AIMessageChunk(content="")
        last.response_metadata = dict(reply.response_metadata)
        last.chunk_position = "last"
        if reply.usage_metadata:
            # A stream that says what it used also says why it ended, as the providers do.
            last.usage_metadata = reply.usage_metadata
            last.response_metadata = {"finish_reason": "stop", **reply.response_metadata}
        for fragment in fragments or [last]:
            fragment.id = reply.id
            chunk = ChatGenerationChunk(message=fragment)
            if run_manager is not None:
                run_manager.on_llm_new_token(fragment.text, chunk=chunk)
            yield chunk

    def _with_usage(self, result: ChatResult, messages: list[BaseMessage]) -> ChatResult:
        message = result.generations[0].message
        if self._usage is None or not isinstance(message, AIMessage) or message.usage_metadata:
            return result
        tokens = self._usage(list(messages)) if callable(self._usage) else self._usage
        usage = UsageMetadata(
            input_tokens=tokens[0], output_tokens=tokens[1], total_tokens=sum(tokens)
        )
        # A copy: a scripted message may be shared by several models.
        counted = message.model_copy(update={"usage_metadata": usage})
        return ChatResult(generations=[ChatGeneration(message=counted)])


def _messages(replies: Iterable[Reply]) -> Iterator[AIMessage]:
    return iter([r if isinstance(r, AIMessage) else AIMessage(content=r) for r in replies])


class FakeModels:
    """Model factory: `FakeModels(default=script, by_model={id: script})`; a script is a list of
    replies, a function of the messages or (`by_model`) an exception."""

    def __init__(
        self,
        default: Sequence[Reply] | ComputedReply = (),
        by_model: Mapping[str, Script] | None = None,
        *,
        usage: Usage | None = None,
    ) -> None:
        self.default: Script = default if callable(default) else tuple(default)
        self.usage = usage
        self.entries: list[ModelEntry] = []
        self.by_model = dict(by_model or {})
        self.calls: list[str] = []
        self.built: list[str] = []
        self.received: list[list[BaseMessage]] = []

    def __call__(self, entry: ModelEntry) -> BaseChatModel:
        script = self.by_model.get(entry.id, self.default)
        error = script if isinstance(script, BaseException) else None
        compute = script if callable(script) else None
        replies = () if isinstance(script, BaseException) or callable(script) else script
        model = FakeEntryModel(model_id=entry.id, messages=_messages(replies))
        model._calls = self.calls  # shared: the order of the calls across models is kept
        model._received = self.received
        model._error = error
        model._compute = compute
        model._usage = self.usage
        self.entries.append(entry)
        self.built.append(entry.id)
        return model


def gemini_refusal(status: int, text: str = "fake refusal") -> Exception:
    """What the client of Google raises when a whole request is refused with HTTP `status`: 429 or
    5xx (`tests/agents/test_blocks_limits.py` sees the real one do it)."""
    body = {"error": {"code": status, "message": text}}
    response = httpx.Response(status, json=body)
    if status >= 500:
        return GoogleAPIError(status, body, response)
    error = GoogleRateLimitError(text)
    error.__cause__ = ClientError(status, body, response)
    return error


def fake_models(*replies: Reply) -> FakeModels:
    """Every model answers with `replies` (each entry with its own copy), like `fake_model()`."""
    return FakeModels(default=replies)
