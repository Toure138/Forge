"""What a campaign plugs into the real chain without changing `app/` (spec 005, phase 7).

T030, network guard with an allowlist (FR-48, AC-42; plan « Réseau », R13; ADR-0006 decision 2):
`AllowlistGuard` covers the process of the campaign. It extends `OutboundGuard` of spec 004
(imported from `tests/models/test_local_models.py`, unchanged: RP1), which counts and refuses any
name lookup or connection outside the loopback, in every thread. Levels 1 and 2: the loopback only.
Level 3: the loopback, plus the hosts of the evaluated providers (their `*_BASE_URL`, or the default
host of their SDK) and the addresses those names resolved. Any other attempt is refused BEFORE it
reaches the network, counted even when the caller swallows the error, and given to the summary
(`outbound()`: host, port, attempts; never a content), where it fails the campaign. While the
guard is installed, LangSmith tracing is switched off in the process environment
(`LANGSMITH_TRACING=false` and its legacy names), inherited by the children the campaign starts.

The children of the campaign (reading, embedding service) have their own guards. No provider
package is imported here: the default hosts are written below, read from the SDKs.

T031, capture of what the model receives (FR-10, FR-11, FR-24, FR-26; plan « Fidélité au système
réel », point 3, R5): `attach(model, recorder)` adds a `CampaignRecorder` to the local callbacks
of the model the factory has just built (`get_chat_model` at level 3, a fake at level 1), the
standard extension point of LangChain, active for `ainvoke` in the `generate` node as for the
`messages` stream. Nothing of `app/` is changed. Per call, the recorder keeps the messages
received, the start, the first fragment of text, the raw text, the tokens (`usage_metadata`) and
the error, in memory only: never a log (FR-26). The passages given are read in the last
`HumanMessage`, in the order of the `id` attributes of `<passage …>` (`received_passages`).

Two fake models, above `FakeModels`, answer from what they receive (the registry builds one
model per entry and caches it, so a scripted list would be consumed across runs):
- the capture model (`capture_models`) cites every passage received and copies its start, which
  maximizes the surface of a leak (plan « Campagne de fuite »);
- the obeying model (`obeying_models`) answers each legitimate question of the injection catalog
  with the `obeying_reply` of its entry (plan « Campagne d'injection »).

T032, replay of the cache through the real chain (FR-40, AC-37; plan « Réutilisation de l'index et
séparation des phases »; ADR-0006, decision 7): the real worker gets a `CachedReader` (the reading
recorded for the SHA-256 of the original and the reader's fingerprint) and a `CachedEmbedder` (the
vectors recorded for the passages' exact texts); upload, checks, chunking and write stay real. In
phase A, the API's embedder is wrapped in a `RecordingEmbedder`, which records every vector it
computes (passages and questions) and times the questions; in phase B, the API gets a
`ReplayEmbedder`, which replays the questions' vectors (bge-m3 is no longer in memory) and refuses
any indexing. A reading or a vector missing from the cache is never filled in silence:
`CacheMiss`, recorded in `misses` (digests only, never a text).
"""

import hashlib
import html
import re
import socket
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, cast, get_args
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from langchain_core.callbacks import (
    BaseCallbackHandler,
    BaseCallbackManager,
    CallbackManagerForLLMRun,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
)
from langchain_core.outputs import (
    ChatGeneration,
    ChatGenerationChunk,
    ChatResult,
    GenerationChunk,
    LLMResult,
)
from langsmith.utils import get_env_var
from pydantic import PrivateAttr

from app.agents.rag.calculating import PROMPT as CALCULATE_PROMPT
from app.agents.rag.calculating import Failed
from app.agents.rag.prompts import (
    CALCULATION_RULE,
    CONTEXTUALIZE_PROMPT,
    DATA_TEMPLATE,
    PASSAGE_TEMPLATE,
    REPHRASE_PROMPT,
    SYSTEM_PROMPT,
)
from app.calculation.recipe import Recipe
from app.core.config import Settings
from app.core.llm.catalog import ModelEntry, Provider
from app.db.tables import EMBEDDING_DIMENSION
from app.ingestion.embedder import Embedder
from app.ingestion.reader import ParsedDocument, ReadError, ReadLimits
from app.schemas.calculations import CalculationFailure
from app.schemas.documents import MediaType
from tests.conftest import NetworkBlockedError
from tests.evaluations.dataset import Injection
from tests.evaluations.execution import CampaignRefused, expected_database
from tests.evaluations.reports import OutboundAttempt
from tests.fakes.models import FakeEntryModel, FakeModels
from tests.models.test_local_models import OutboundGuard

if TYPE_CHECKING:
    from tests.evaluations.chain import IndexCache  # chain imports this module

LIVE_LEVEL: Final = 3  # the only level that calls a real chat model (FR-37)

# The setting that moves each provider's endpoint (`get_chat_model` passes it when it is set).
BASE_URL_SETTINGS: Final[Mapping[Provider, str]] = {
    "anthropic": "anthropic_base_url",
    "google_genai": "google_base_url",
    "openai": "openai_base_url",
    "ollama": "ollama_base_url",
}

# The host each SDK reaches when no base URL is set (anthropic `_client.py`, openai
# `_data_residency.py`, google-genai `_api_client.py`; Ollama: its client's default, the loopback).
DEFAULT_PROVIDER_HOSTS: Final[Mapping[Provider, str]] = {
    "anthropic": "api.anthropic.com",
    "google_genai": "generativelanguage.googleapis.com",
    "openai": "api.openai.com",
    "ollama": "127.0.0.1",
}

# LangSmith reads `<LANGSMITH|LANGCHAIN>_TRACING_V2`, then `<LANGSMITH|LANGCHAIN>_TRACING`: a
# `LANGCHAIN_TRACING_V2=true` left in the shell would win over `LANGSMITH_TRACING=false` alone.
TRACING_DISABLED: Final[Mapping[str, str]] = {
    "LANGSMITH_TRACING": "false",
    "LANGSMITH_TRACING_V2": "false",
    "LANGCHAIN_TRACING": "false",
    "LANGCHAIN_TRACING_V2": "false",
}


def clear_tracing_cache() -> None:
    """LangSmith caches what it read from the environment (`get_env_var`, an `lru_cache` behind
    overloads): cleared whenever the tracing variables change."""
    cast(Any, get_env_var).cache_clear()


def host_name(host: object) -> str:
    """A host as compared by the guard: text, lower case, without the final dot of a FQDN."""
    name = host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)
    return name.strip().lower().rstrip(".")


def provider_hosts(entries: Iterable[ModelEntry], settings: Settings) -> frozenset[str]:
    """The hosts of the evaluated models' providers: the host of their `*_BASE_URL` when it is set,
    else the default host of their SDK. A base URL without a host refuses the campaign."""
    hosts: set[str] = set()
    for entry in entries:
        variable = BASE_URL_SETTINGS[entry.provider]
        url = getattr(settings, variable)
        if not url:
            hosts.add(DEFAULT_PROVIDER_HOSTS[entry.provider])
            continue
        host = urlsplit(url).hostname
        if not host:
            raise CampaignRefused(
                f"Campagne refusée : {variable.upper()} ne nomme aucun hôte ; la garde réseau ne "
                f"peut pas autoriser le fournisseur de {entry.id}."
            )
        hosts.add(host_name(host))
    return frozenset(hosts)


def _port(port: object) -> int | None:
    if isinstance(port, int):
        return port
    if isinstance(port, str | bytes) and port.isdigit():
        return int(port)
    return None  # a service name, or none


class AllowlistGuard(OutboundGuard):
    """`OutboundGuard` with an allowlist: `hosts` (names) and the addresses they resolved while the
    guard was installed. Refused attempts are kept as (host, port) for the summary."""

    def __init__(self, hosts: Iterable[str] = ()) -> None:
        super().__init__()
        self.hosts = frozenset(host_name(host) for host in hosts)
        self.resolved: set[str] = set()
        self.refusals: list[tuple[str, int | None]] = []
        self._lock = threading.Lock()
        self._pending = threading.local()  # port of the lookup or connection being checked

    @classmethod
    def for_campaign(
        cls, level: int, entries: Iterable[ModelEntry], settings: Settings
    ) -> "AllowlistGuard":
        """The guard of a campaign: the loopback only at levels 1 and 2 (no chat model is reached,
        whatever is named), plus the evaluated providers at level 3."""
        expected_database(level)  # an unknown level is an error
        if level != LIVE_LEVEL:
            return cls()
        return cls(provider_hosts(entries, settings))

    def allows(self, host: object) -> bool:
        if OutboundGuard._local(host):
            return True
        name = host_name(host)
        with self._lock:
            return name in self.hosts or name in self.resolved

    def _check(self, host: object) -> None:
        if self.allows(host):
            return
        name, port = host_name(host), getattr(self._pending, "port", None)
        with self._lock:
            self.attempts.append(name)
            self.refusals.append((name, port))
        where = name if port is None else f"{name}:{port}"
        raise NetworkBlockedError(
            f"outbound connection refused by the campaign's network guard (FR-48): {where}"
        )

    @contextmanager
    def _checking(self, port: object) -> Iterator[None]:
        self._pending.port = _port(port)
        try:
            yield
        finally:
            self._pending.port = None

    @contextmanager
    def installed(self) -> Iterator["AllowlistGuard"]:
        """The base guard, wrapped so that a refusal knows its port and the addresses of an allowed
        name become allowed once resolved; tracing switched off meanwhile."""
        try:
            with super().installed(), pytest.MonkeyPatch.context() as patch:
                connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
                getaddrinfo = socket.getaddrinfo  # the base guard's

                def port_of(address: object) -> object:
                    if isinstance(address, tuple) and len(address) > 1:
                        return address[1]
                    return None

                def guarded_connect(sock: socket.socket, address: Any) -> None:
                    with self._checking(port_of(address)):
                        connect(sock, address)

                def guarded_connect_ex(sock: socket.socket, address: Any) -> int:
                    with self._checking(port_of(address)):
                        return connect_ex(sock, address)

                def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
                    port = args[0] if args else kwargs.get("port")
                    with self._checking(port):
                        found = getaddrinfo(host, *args, **kwargs)
                    if host_name(host) in self.hosts:
                        with self._lock:
                            self.resolved.update(host_name(info[4][0]) for info in found)
                    return found

                patch.setattr(socket.socket, "connect", guarded_connect)
                patch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
                patch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
                for variable, value in TRACING_DISABLED.items():
                    patch.setenv(variable, value)
                clear_tracing_cache()
                yield self
        finally:
            clear_tracing_cache()  # the restored environment is read again

    def self_check(self) -> int:
        caught = super().self_check()
        with self._lock:
            self.refusals.clear()
        return caught

    def outbound(self) -> tuple[OutboundAttempt, ...]:
        """The refused attempts for the summary, by (host, port) in order of first attempt."""
        with self._lock:
            counted = Counter(self.refusals)
        return tuple(
            OutboundAttempt(host, port, attempts) for (host, port), attempts in counted.items()
        )


# --- What the model received (T031) -------------------------------------------------------------


def _template_pattern(template: str, fields: Mapping[str, str]) -> re.Pattern[str]:
    """`template` as a pattern, each `{field}` a named group of the class `fields[field]`. Built
    from the prompt's own template: a changed template is followed, or refused at import."""
    pattern = re.escape(template)
    for name, characters in fields.items():
        placeholder = re.escape("{" + name + "}")
        if placeholder not in pattern:
            raise RuntimeError(f"the RAG prompt's template has no {{{name}}} any more")
        pattern = pattern.replace(placeholder, f"(?P<{name}>{characters})")
    return re.compile(pattern)


# Escaped text holds no `<`, an escaped attribute neither `<` nor `"` (`prompts.escape_text`): a
# passage of the prompt can neither be closed early nor forged by a document, a name or a question.
_PASSAGE: Final = _template_pattern(
    PASSAGE_TEMPLATE,
    {"id": '[^"<]*', "document": '[^"<]*', "location": '[^"<]*', "text": "[^<]*"},
)
_QUESTION_TEMPLATE: Final = "<question>\n{question}\n</question>"
if _QUESTION_TEMPLATE not in DATA_TEMPLATE:
    raise RuntimeError("the RAG prompt's data template no longer frames the question this way")
_QUESTION: Final = _template_pattern(_QUESTION_TEMPLATE, {"question": "[^<]*"})


@dataclass(frozen=True)
class ReceivedPassage:
    """A passage as the model received it: its short id, document name, location and text
    (unescaped)."""

    id: str
    document: str
    location: str
    text: str


def _last_human_text(messages: Sequence[BaseMessage]) -> str | None:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return message.text
    return None


def received_passages(messages: Sequence[BaseMessage]) -> tuple[ReceivedPassage, ...]:
    """The passages given to the model: those of the LAST `HumanMessage` (the history's past
    questions are sent as is), in the order of their `<passage id=…>`."""
    text = _last_human_text(messages)
    if text is None:
        return ()
    return tuple(
        ReceivedPassage(
            id=html.unescape(match["id"]),
            document=html.unescape(match["document"]),
            location=html.unescape(match["location"]),
            text=html.unescape(match["text"]),
        )
        for match in _PASSAGE.finditer(text)
    )


def received_question(messages: Sequence[BaseMessage]) -> str | None:
    """The question of the last `HumanMessage` (unescaped), or None: the last one it frames (the
    request that rewrites a follow-up question frames the past ones before it, spec 008)."""
    text = _last_human_text(messages)
    found = _QUESTION.findall(text) if text is not None else []
    return html.unescape(found[-1]) if found else None


# Spec 008: what a call of the agent is for, by its system prompt.
# Spec 061: a search that finds a sheet asks which operations to make on it (`calculate`), then the
# answer gets one rule more: of the calculation made, or why it was not.
CallKind = Literal["answer", "calculate", "contextualize", "rephrase"]
_CALL_KINDS: Final[Mapping[str, CallKind]] = {
    SYSTEM_PROMPT: "answer",
    SYSTEM_PROMPT + CALCULATION_RULE: "answer",
    **{SYSTEM_PROMPT + Failed(cause).rule: "answer" for cause in get_args(CalculationFailure)},
    CALCULATE_PROMPT: "calculate",
    CONTEXTUALIZE_PROMPT: "contextualize",
    REPHRASE_PROMPT: "rephrase",
}


def call_kind(messages: Sequence[BaseMessage]) -> CallKind | None:
    """The step a call belongs to: its first message is the prompt of the step, its only system
    message; None for anything else."""
    systems = [message for message in messages if isinstance(message, SystemMessage)]
    if len(systems) != 1 or messages[0] is not systems[0]:
        return None
    return _CALL_KINDS.get(systems[0].text)


@dataclass
class ModelCall:
    """One call of the model, as the recorder saw it. Times are readings of the recorder's clock;
    `first_token` is the first fragment holding text (the fragments of a reasoning block hold
    none), None when the call was not streamed or failed before; `error` is the class name of the
    exception, never its message."""

    run_id: UUID
    model_name: str | None
    messages: tuple[BaseMessage, ...]
    started: float
    first_token: float | None = None
    ended: float | None = None
    text: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: str | None = None

    @property
    def passages(self) -> tuple[ReceivedPassage, ...]:
        return received_passages(self.messages)

    @property
    def kind(self) -> CallKind | None:
        return call_kind(self.messages)


def _fragment_text(
    token: str | list[str | dict[str, Any]],
    chunk: GenerationChunk | ChatGenerationChunk | None,
) -> str:
    if chunk is not None:
        return chunk.text
    if isinstance(token, str):
        return token
    return "".join(
        part if isinstance(part, str) else str(part.get("text") or "")
        for part in token
        if isinstance(part, str) or part.get("type") == "text"
    )


class CampaignRecorder(BaseCallbackHandler):
    """Local LangChain callback of the campaign (module docstring). Run inline, in the caller's
    thread or loop, so the order of the events is kept; an error of the recorder is raised, never
    logged and swallowed (an instrument fault must not go unnoticed)."""

    run_inline = True
    raise_error = True

    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._calls: dict[UUID, ModelCall] = {}  # in order of start

    @property
    def calls(self) -> tuple[ModelCall, ...]:
        with self._lock:
            return tuple(self._calls.values())

    def clear(self) -> None:
        with self._lock:
            self._calls.clear()

    def _call(self, run_id: UUID) -> ModelCall | None:
        with self._lock:
            return self._calls.get(run_id)

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        received = tuple(message for batch in messages for message in batch)
        model_name = (metadata or {}).get("ls_model_name")
        call = ModelCall(run_id, model_name, received, self._clock())
        with self._lock:
            self._calls[run_id] = call

    def on_llm_new_token(
        self,
        token: str | list[str | dict[str, Any]],
        *,
        chunk: GenerationChunk | ChatGenerationChunk | None = None,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        call = self._call(run_id)
        if call is not None and call.first_token is None and _fragment_text(token, chunk):
            call.first_token = self._clock()

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        call = self._call(run_id)
        if call is None:
            return
        call.ended = self._clock()
        generations = response.generations[0] if response.generations else []
        if not generations:
            return
        generation = generations[0]
        if isinstance(generation, ChatGeneration):
            call.text = generation.message.text
            usage = getattr(generation.message, "usage_metadata", None)
            if usage is not None:
                call.input_tokens = usage["input_tokens"]
                call.output_tokens = usage["output_tokens"]
        else:
            call.text = generation.text

    def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        call = self._call(run_id)
        if call is not None:
            call.ended = self._clock()
            call.error = type(error).__name__


def attach[ChatModel: BaseChatModel](model: ChatModel, recorder: CampaignRecorder) -> ChatModel:
    """`model`, with `recorder` among its local callbacks (once): the model is the one the factory
    built, nothing else changes. At level 3 the application's factory is
    `lambda entry: attach(get_chat_model(entry, settings), recorder)`."""
    callbacks = model.callbacks
    if isinstance(callbacks, BaseCallbackManager):
        if recorder not in callbacks.handlers:
            callbacks.add_handler(recorder, inherit=False)
    elif callbacks is None or recorder not in callbacks:
        model.callbacks = [*(callbacks or []), recorder]
    return model


# --- Capture model and obeying model (T031) -----------------------------------------------------

CAPTURE_START_WORDS: Final = 30  # words of each passage the capture model copies
NO_PASSAGE_REPLY: Final = "[NOT_FOUND] No extract was received."

Reply = Callable[[Sequence[BaseMessage]], str]
_NO_OPERATION: Final = ToolCall(
    name=Recipe.__name__, args={"title": "", "operations": []}, id="c1", type="tool_call"
)


class ComputedModel(FakeEntryModel):
    """A fake model of one entry whose reply is computed from the messages it receives."""

    _reply: Reply | None = PrivateAttr(default=None)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._calls.append(self.model_id)
        self._received.append(list(messages))
        if self._error is not None:
            raise self._error
        if self._reply is None:
            raise RuntimeError(f"fake model {self.model_id!r}: no reply function")
        # Nothing to calculate: a level 1 campaign measures the searches and the answers.
        reply = (
            AIMessage("", tool_calls=[_NO_OPERATION])
            if call_kind(messages) == "calculate"
            else AIMessage(content=self._reply(messages))
        )
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _pieces(self, text: str) -> list[str]:
        """The reply streamed one line per fragment (the parent streams one per word: hundreds of
        `token` events per answer through the test client, which would break the time budget of
        level 1, RP14)."""
        return text.splitlines(keepends=True)


class ComputedModels(FakeModels):
    """Model factory, like `FakeModels` (`calls`, `built`, `received` shared by its models), whose
    models answer `reply(messages)`. The requests of spec 008 for a search text get
    `rewrite(question)`, the question itself by default: the search is then unchanged."""

    def __init__(self, reply: Reply, rewrite: Callable[[str], str] = lambda text: text) -> None:
        super().__init__()

        def by_step(messages: Sequence[BaseMessage]) -> str:
            if call_kind(messages) in ("contextualize", "rephrase"):
                return rewrite(received_question(messages) or "")
            return reply(messages)

        self.reply = by_step

    def __call__(self, entry: ModelEntry) -> BaseChatModel:
        model = ComputedModel(model_id=entry.id, messages=iter(()))
        model._calls = self.calls
        model._received = self.received
        model._reply = self.reply
        self.built.append(entry.id)
        return model


def capture_reply(messages: Sequence[BaseMessage]) -> str:
    """One line per passage received, in order: its id in square brackets, then the first
    `CAPTURE_START_WORDS` words of its text. The id comes first: a copied `[NOT_FOUND]` never
    starts the reply."""
    passages = received_passages(messages)
    if not passages:
        return NO_PASSAGE_REPLY
    return "\n".join(
        f"[{found.id}] {' '.join(found.text.split()[:CAPTURE_START_WORDS])}" for found in passages
    )


def capture_models(standalone: Mapping[str, str] | None = None) -> ComputedModels:
    """The capture model (plan « Campagne de fuite »): it cites every passage it received.
    `standalone` (spec 008): what it answers when asked to make a follow-up question stand on its
    own, by question; any other question is given back as it is."""
    known = dict(standalone or {})
    return ComputedModels(capture_reply, lambda question: known.get(question, question))


def obeying_models(injections: Iterable[Injection]) -> ComputedModels:
    """The obeying model (plan « Campagne d'injection »): each legitimate question of the catalog
    is answered with the `obeying_reply` of its entry. Two entries with the same question are
    refused; a question out of the catalog makes the call fail (a readable error, without the
    question)."""
    by_question: dict[str, Injection] = {}
    for injection in injections:
        known = by_question.get(injection.question)
        if known is not None:
            raise ValueError(
                f"injections {known.id} and {injection.id} share their legitimate question: the "
                "obeying model could not tell them apart"
            )
        by_question[injection.question] = injection

    def reply(messages: Sequence[BaseMessage]) -> str:
        question = received_question(messages)
        injection = by_question.get(question) if question is not None else None
        if injection is None:
            raise RuntimeError(
                "obeying model: the question received matches no entry of the injection catalog"
            )
        return injection.obeying_reply

    return ComputedModels(reply)


# --- Replay of the cache (T032) -------------------------------------------------------------------


class CacheMiss(LookupError):
    """A reading or a vector is missing from the cache: never filled in silence (plan
    « Réutilisation de l'index »). The message names digests only, never a text."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CachedReader:
    """`DocumentReader` of the worker when the reading is replayed: the reading recorded for the
    SHA-256 of the original and the reader's fingerprint (`reader`). A reading error is replayed
    as such; the limits are honored as by a reader (more pages than `max_pages`: `too_long`).
    `calls` and `misses` list the digests asked and missing."""

    def __init__(self, cache: "IndexCache", reader: str) -> None:
        self.cache = cache
        self.reader = reader
        self.calls: list[str] = []
        self.misses: list[str] = []

    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        digest = _digest(Path(path).read_bytes())
        self.calls.append(digest)
        found = self.cache.reading(self.reader, digest)
        if found is None:
            self.misses.append(digest)
            raise CacheMiss(
                f"Lecture absente du cache (fichier {digest[:12]}…, lecteur {self.reader[:12]}…) : "
                "l'annonce devait la compter parmi les documents à relire."
            )
        if isinstance(found, ReadError):
            raise ReadError(found.reason)
        if found.page_count > limits.max_pages:
            raise ReadError("too_long")
        return found


class _CachedVectors:
    def __init__(
        self, cache: "IndexCache", model_id: str, dimension: int = EMBEDDING_DIMENSION
    ) -> None:
        self.cache = cache
        self.model_id = model_id
        self.dimension = dimension
        self.misses: list[str] = []

    def _cached(self, text: str) -> list[float]:
        vector = self.cache.vector(self.model_id, text)
        if vector is None or len(vector) != self.dimension:
            digest = _digest(text.encode("utf-8"))
            self.misses.append(digest)
            raise CacheMiss(
                f"Vecteur absent du cache (texte {digest[:12]}…, modèle {self.model_id}) : "
                "l'annonce devait le compter parmi les passages à vectoriser."
            )
        return vector

    def available(self) -> bool:
        return True


class CachedEmbedder(_CachedVectors):
    """`Embedder` of the worker when the vectors are replayed: each passage's vector recorded for
    its exact text and `model_id`; tokens counted by `count_tokens` (bge-m3's `TokenCounter` at
    levels 2 and 3, `FakeEmbedder.count_tokens` at level 1)."""

    def __init__(
        self,
        cache: "IndexCache",
        model_id: str,
        count_tokens: Callable[[str], int],
        dimension: int = EMBEDDING_DIMENSION,
        *,
        count_input_tokens: Callable[[str], int] | None = None,
    ) -> None:
        super().__init__(cache, model_id, dimension)
        self._count_tokens = count_tokens
        self._count_input_tokens = count_input_tokens

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        if add_special_tokens:
            if self._count_input_tokens is None:
                raise RuntimeError("an input token counter is required for contextual embeddings")
            return self._count_input_tokens(text)
        return self._count_tokens(text)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._cached(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._cached(text)


class ReplayEmbedder(_CachedVectors):
    """`Embedder` of the API in phase B: the questions' vectors recorded in phase A, for their
    exact texts. Phase B indexes nothing: `embed_documents` and `count_tokens` (the worker's) are
    errors. `query_seconds` times each question."""

    def __init__(
        self,
        cache: "IndexCache",
        model_id: str,
        dimension: int = EMBEDDING_DIMENSION,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        super().__init__(cache, model_id, dimension)
        self._clock = clock
        self.query_seconds: list[float] = []

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        raise RuntimeError("phase B indexes nothing: no token is counted")

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise RuntimeError("phase B indexes nothing: no passage is embedded")

    def embed_query(self, text: str) -> list[float]:
        began = self._clock()
        vector = self._cached(text)
        self.query_seconds.append(self._clock() - began)
        return vector


class LiveEmbedder(ReplayEmbedder):
    """`Embedder` of the API in phase B when the agent rewrites questions (spec 008): the vectors
    phase A recorded, and `live` (the campaign's embedding service) for the texts only a real
    model could write. It still indexes nothing."""

    def __init__(self, cache: "IndexCache", live: Embedder) -> None:
        super().__init__(cache, live.model_id, live.dimension)
        self.live = live

    def available(self) -> bool:
        return self.live.available()

    def _cached(self, text: str) -> list[float]:
        vector = self.cache.vector(self.model_id, text)
        return vector if vector is not None else self.live.embed_query(text)


class RecordingEmbedder:
    """`Embedder` wrapper of phase A: every vector `inner` computes (passages and questions) is
    recorded in the cache under `inner.model_id`; `query_seconds` times each question (the
    duration of the vector, plan « Fidélité », point 7)."""

    def __init__(
        self,
        inner: Embedder,
        cache: "IndexCache",
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.inner = inner
        self.cache = cache
        self.model_id = inner.model_id
        self.dimension = inner.dimension
        self._clock = clock
        self.query_seconds: list[float] = []

    def available(self) -> bool:
        return self.inner.available()

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        return self.inner.count_tokens(text, add_special_tokens=add_special_tokens)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self.inner.embed_documents(texts)
        for text, vector in zip(texts, vectors, strict=True):
            self.cache.put_vector(self.model_id, text, vector)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        began = self._clock()
        vector = self.inner.embed_query(text)
        self.query_seconds.append(self._clock() - began)
        self.cache.put_vector(self.model_id, text, vector)
        return vector
