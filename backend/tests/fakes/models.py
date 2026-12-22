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
"""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from pydantic import PrivateAttr

from app.core.llm import ModelEntry

Reply = AIMessage | str
# The type of `app.core.llm.factory.ModelFactory`, written out (no import of the real factory).
ModelFactory = Callable[[ModelEntry], BaseChatModel]
Script = Sequence[Reply] | BaseException


class FakeEntryModel(GenericFakeChatModel):
    """Scripted chat model of one catalog entry; accepts `bind_tools` (needed by agents)."""

    model_id: str
    _calls: list[str] = PrivateAttr(default_factory=list)
    _received: list[list[BaseMessage]] = PrivateAttr(default_factory=list)
    _error: BaseException | None = PrivateAttr(default=None)

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "FakeEntryModel":
        return self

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
        try:
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        except StopIteration:
            raise RuntimeError(f"fake model {self.model_id!r}: no scripted reply left") from None


def _messages(replies: Iterable[Reply]) -> Iterator[AIMessage]:
    return iter([r if isinstance(r, AIMessage) else AIMessage(content=r) for r in replies])


class FakeModels:
    """Model factory: `FakeModels(default=replies, by_model={id: replies | exception})`."""

    def __init__(
        self,
        default: Sequence[Reply] = (),
        by_model: Mapping[str, Script] | None = None,
    ) -> None:
        self.default = tuple(default)
        self.by_model = dict(by_model or {})
        self.calls: list[str] = []
        self.built: list[str] = []
        self.received: list[list[BaseMessage]] = []

    def __call__(self, entry: ModelEntry) -> BaseChatModel:
        script = self.by_model.get(entry.id, self.default)
        error = script if isinstance(script, BaseException) else None
        replies: Sequence[Reply] = () if isinstance(script, BaseException) else script
        model = FakeEntryModel(model_id=entry.id, messages=_messages(replies))
        model._calls = self.calls  # shared: the order of the calls across models is kept
        model._received = self.received
        model._error = error
        self.built.append(entry.id)
        return model


def fake_models(*replies: Reply) -> FakeModels:
    """Every model answers with `replies` (each entry with its own copy), like `fake_model()`."""
    return FakeModels(default=replies)
