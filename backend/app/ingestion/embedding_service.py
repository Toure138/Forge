"""The embedding service and its client (spec 004, FR-30, FR-39, FR-52, AC-38; plan P18 and P20,
amended after T001; T038b).

`python -m app.ingestion.embedding_service` is the only process that holds bge-m3: it loads it
once and keeps it. It has no access to the database (no URL, no role), keeps no state and writes
no file. The API (questions) and the worker (passages) reach it through `EmbeddingClient`.

The channel (`multiprocessing.connection`, standard library):

- the service listens on an IPv4 loopback address only (`listen`);
- a connection is served by a thread, at most `MAX_CONNECTIONS` at once; every read and write of
  the service is bounded by `IO_TIMEOUT_SECONDS`, so a silent peer frees its slot;
- first the **mutual** HMAC-SHA256 challenge on `EMBEDDING_SERVICE_KEY`, explicitly
  (`deliver_challenge` then `answer_challenge` on the service, the reverse on the client): a peer
  without the key gets no text read, and a client never sends a text to a process that cannot
  prove it holds the key. The frames are those of the standard library (`#CHALLENGE#{sha256}` and
  40 random bytes, the answer `{sha256}` and the MAC, `#WELCOME#` or `#FAILURE#`), but both
  functions are this module's: the standard library would accept from a peer another digest of
  its list (HMAC-MD5, SHA-1…); here SHA-256 only, both ways, compared in constant time
  (hardening after T038b);
- then one request and one response, UTF-8 JSON frames of at most `MAX_FRAME_BYTES`, by
  `send_bytes` / `recv_bytes`: never `send` / `recv` nor an `authkey` (`pickle`); the connection
  is then closed;
- closed operations: `{"op": "info"}`, `{"op": "query", "text": <1 to 2 000 characters>}`,
  `{"op": "documents", "texts": [<1 to 8 non-empty texts>]}`; any other shape gets
  `{"ok": false, "error": "bad_request"}`; a failure of the model gets `"unavailable"`;
- every success carries the service's `model_id` (and `info` its `dimension`): the client
  compares it with `EMBEDDING_MODEL@EMBEDDING_MODEL_REVISION` (AC-38).

Priority to the questions: the model sits behind a gate (`PriorityGate`); a `documents` request is
computed `MICRO_BATCH` passage at a time (1, measured in T001 5 bis), and lets every waiting
question through before each passage.

The log `forge.embeddings` has closed fields: the operation, the number of texts, the duration, the
class name of an exception; never a text received, nor the key.

This module imports neither PyTorch nor sentence-transformers (the API and the worker import it
for the client): `load_embedder` imports them, after setting the offline variables. Once loaded,
`main` computes the vector of `WARM_UP_TEXT` before accepting any connection (hardening after
T038b), so that the first real question does not pay the model's first run.
"""

import hmac
import ipaddress
import json
import logging
import math
import os
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from multiprocessing import AuthenticationError
from multiprocessing.connection import Connection, Listener
from types import TracebackType
from typing import Any, Final, Literal, Self

from pydantic import ValidationError

from app.core.config import EMBEDDING_SERVICE_KEY_MIN_LENGTH, Settings, get_settings
from app.ingestion import local_models
from app.ingestion.embedder import (
    DOWNLOAD_COMMAND,
    Embedder,
    EmbeddingUnavailable,
    TokenCounter,
    expected_model_id,
    model_dir,
)

MAX_FRAME_BYTES: Final = 1024 * 1024  # a request or a response
MAX_QUERY_CHARS: Final = 2_000  # the longest question (`SearchRequest.query`)
MAX_DOCUMENTS: Final = 8  # passages per request (the worker's batches)
MICRO_BATCH: Final = 1  # passages computed between two looks at the waiting questions (T001)
MAX_CONNECTIONS: Final = 4
IO_TIMEOUT_SECONDS: Final = 10.0  # the service's bound on each read and write
TORCH_THREADS: Final = 2  # measured in T001 5 bis (a question waits less during a reading)
_ACCEPT_POLL_SECONDS: Final = 0.2
# The challenge (frames of `multiprocessing.connection`, digest fixed to SHA-256).
_CHALLENGE: Final = b"#CHALLENGE#"
_WELCOME: Final = b"#WELCOME#"
_FAILURE: Final = b"#FAILURE#"
_DIGEST: Final = b"{sha256}"
CHALLENGE_BYTES: Final = 40  # random bytes of a challenge (the standard library's length)
_MAX_HANDSHAKE_BYTES: Final = 256
# Embedded once at startup, after the loading (never logged).
WARM_UP_TEXT: Final = "Échauffement du modèle d'embeddings."

logger = logging.getLogger("forge.embeddings")

ServiceEvent = Literal[
    "ready", "request", "bad_request", "auth_failed", "embedder_error", "connection_error"
]
Request = tuple[Literal["info"], None] | tuple[Literal["query", "documents"], tuple[str, ...]]


def log_event(
    event: ServiceEvent,
    *,
    level: int = logging.INFO,
    operation: str | None = None,
    texts: int | None = None,
    duration_ms: int | None = None,
    error_class: str | None = None,
    port: int | None = None,
) -> None:
    """One `forge.embeddings` record; the fields are closed by this signature (no free text)."""
    fields = (
        ("op", operation),
        ("texts", texts),
        ("duration_ms", duration_ms),
        ("error_class", error_class),
        ("port", port),
    )
    given = [(name, value) for name, value in fields if value is not None]
    message = " ".join([event, *(f"{name}=%s" for name, _ in given)])
    logger.log(level, message, *(value for _, value in given))


def _set_io_timeout(connection: Connection, seconds: float) -> None:
    """Bound every blocking read and write of `connection` (`SO_RCVTIMEO`, `SO_SNDTIMEO`): a
    timed-out call raises `TimeoutError`. The socket object only borrows the handle."""
    milliseconds = max(1, math.ceil(seconds * 1000))
    if sys.platform == "win32":
        value = struct.pack("I", milliseconds)
    else:
        value = struct.pack("ll", milliseconds // 1000, (milliseconds % 1000) * 1000)
    borrowed = socket.socket(fileno=connection.fileno())
    try:
        borrowed.setsockopt(socket.SOL_SOCKET, socket.SO_RCVTIMEO, value)
        borrowed.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, value)
    finally:
        borrowed.detach()


def _mac(key: bytes, message: bytes) -> bytes:
    return _DIGEST + hmac.new(key, message, "sha256").digest()


def deliver_challenge(connection: Connection, key: bytes) -> None:
    """Challenge the peer: it must answer `{sha256}` + HMAC-SHA256(key, challenge), and nothing
    else (no other digest, no legacy HMAC-MD5). `AuthenticationError` otherwise, after telling it
    (`#FAILURE#`)."""
    message = _DIGEST + os.urandom(CHALLENGE_BYTES)
    connection.send_bytes(_CHALLENGE + message)
    answer = connection.recv_bytes(_MAX_HANDSHAKE_BYTES)
    if not hmac.compare_digest(answer, _mac(key, message)):
        connection.send_bytes(_FAILURE)
        raise AuthenticationError("the peer's answer is not HMAC-SHA256 with the key")
    connection.send_bytes(_WELCOME)


def answer_challenge(connection: Connection, key: bytes) -> None:
    """Answer the peer's challenge, a `{sha256}` one only (anything else gets no answer at all),
    then require its welcome. `AuthenticationError` otherwise."""
    challenge = connection.recv_bytes(_MAX_HANDSHAKE_BYTES)
    prefix = _CHALLENGE + _DIGEST
    if not challenge.startswith(prefix) or len(challenge) != len(prefix) + CHALLENGE_BYTES:
        raise AuthenticationError("expected an HMAC-SHA256 challenge")
    connection.send_bytes(_mac(key, challenge[len(_CHALLENGE) :]))
    if connection.recv_bytes(_MAX_HANDSHAKE_BYTES) != _WELCOME:
        raise AuthenticationError("the peer refused our answer")


def listen(host: str, port: int) -> Listener:
    """The service's listening socket: an IPv4 loopback address only (it receives the texts of
    every organization; the deployment, spec 010, will revisit). `port=0` takes a free port."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is None or address.version != 4 or not address.is_loopback:
        raise ValueError(
            "The embedding service listens on an IPv4 loopback address only, such as 127.0.0.1."
        )
    return Listener((host, port))


class PriorityGate:
    """One computation at a time on the model; a waiting question goes before the next passage."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._busy = False
        self._waiting_queries = 0

    @property
    def waiting_queries(self) -> int:
        with self._condition:
            return self._waiting_queries

    @contextmanager
    def query(self) -> Iterator[None]:
        with self._condition:
            self._waiting_queries += 1
            try:
                self._condition.wait_for(lambda: not self._busy)
            finally:
                self._waiting_queries -= 1
            self._busy = True
        try:
            yield
        finally:
            self._release()

    @contextmanager
    def passage(self) -> Iterator[None]:
        with self._condition:
            self._condition.wait_for(lambda: not self._busy and not self._waiting_queries)
            self._busy = True
        try:
            yield
        finally:
            self._release()

    def _release(self) -> None:
        with self._condition:
            self._busy = False
            self._condition.notify_all()


def parse_request(frame: bytes) -> Request | None:
    """The request a frame holds, or None for anything outside the closed operations."""
    try:
        request = json.loads(frame.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(request, dict):
        return None
    operation = request.get("op")
    if operation == "info" and request.keys() == {"op"}:
        return ("info", None)
    if operation == "query" and request.keys() == {"op", "text"}:
        text = request["text"]
        if isinstance(text, str) and 1 <= len(text) <= MAX_QUERY_CHARS:
            return ("query", (text,))
        return None
    if operation == "documents" and request.keys() == {"op", "texts"}:
        texts = request["texts"]
        if (
            isinstance(texts, list)
            and 1 <= len(texts) <= MAX_DOCUMENTS
            and all(isinstance(text, str) and text for text in texts)
        ):
            return ("documents", tuple(texts))
    return None


class LocalModelService:
    """Bounded local connections and mutual authentication for a model process."""

    def __init__(
        self,
        key: bytes,
        listener: Listener,
        *,
        name: str,
        service_logger: logging.Logger,
        max_connections: int = MAX_CONNECTIONS,
        io_timeout_seconds: float = IO_TIMEOUT_SECONDS,
    ) -> None:
        if len(key) < EMBEDDING_SERVICE_KEY_MIN_LENGTH:
            listener.close()
            raise ValueError(
                f"The key needs at least {EMBEDDING_SERVICE_KEY_MIN_LENGTH} characters."
            )
        self._name = name
        self._logger = service_logger
        self._key = key
        self._listener = listener
        self.address: tuple[str, int] = listener.address
        self._slots = threading.BoundedSemaphore(max_connections)
        self._io_timeout = io_timeout_seconds
        self._stopping = threading.Event()
        self._handlers: set[threading.Thread] = set()
        self._handlers_lock = threading.Lock()
        self._acceptor: threading.Thread | None = None

    def start(self) -> Self:
        self._acceptor = threading.Thread(
            target=self._accept_loop, name=f"{self._name}-service", daemon=True
        )
        self._acceptor.start()
        return self

    @property
    def running(self) -> bool:
        return self._acceptor is not None and self._acceptor.is_alive()

    def close(self) -> None:
        """Stop accepting (a connection to itself wakes the blocked `accept`), close the listening
        socket, then wait a little for the connections being served."""
        self._stopping.set()
        if self._acceptor is not None:
            with suppress(OSError):
                socket.create_connection(self.address, timeout=1).close()
            self._acceptor.join(5)
        else:
            self._listener.close()
        with self._handlers_lock:
            handlers = list(self._handlers)
        for handler in handlers:
            handler.join(self._io_timeout)

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _accept_loop(self) -> None:
        try:
            while not self._stopping.is_set():
                if not self._slots.acquire(timeout=_ACCEPT_POLL_SECONDS):
                    continue  # every slot taken: the next connection waits in the backlog
                try:
                    connection = self._listener.accept()
                except OSError:
                    self._slots.release()
                    continue  # a peer gone before `accept`
                if self._stopping.is_set():
                    connection.close()
                    self._slots.release()
                    break
                handler = threading.Thread(
                    target=self._serve,
                    args=(connection,),
                    name=f"{self._name}-request",
                    daemon=True,
                )
                with self._handlers_lock:
                    self._handlers.add(handler)
                handler.start()
        finally:
            self._listener.close()  # no other thread waits on it

    def _serve(self, connection: Connection) -> None:
        try:
            _set_io_timeout(connection, self._io_timeout)
            deliver_challenge(connection, self._key)
            answer_challenge(connection, self._key)
            self._exchange(connection)
        except AuthenticationError as exc:
            self._logger.warning("auth_failed error_class=%s", type(exc).__name__)
        except Exception as exc:  # never kill the service; the class name only (no content)
            self._logger.warning("connection_error error_class=%s", type(exc).__name__)
        finally:
            connection.close()
            self._slots.release()
            with self._handlers_lock:
                self._handlers.discard(threading.current_thread())

    def _exchange(self, connection: Connection) -> None:
        raise NotImplementedError

    @staticmethod
    def _answer(connection: Connection, response: dict[str, Any]) -> None:
        with suppress(OSError):  # the client may be gone (gave up waiting)
            connection.send_bytes(_encode(response))


class EmbeddingService(LocalModelService):
    """Serve the embedder behind a gate that gives questions priority."""

    def __init__(
        self,
        embedder: Embedder,
        key: bytes,
        listener: Listener,
        *,
        max_connections: int = MAX_CONNECTIONS,
        io_timeout_seconds: float = IO_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__(
            key,
            listener,
            name="embedding",
            service_logger=logger,
            max_connections=max_connections,
            io_timeout_seconds=io_timeout_seconds,
        )
        self.embedder = embedder
        self.gate = PriorityGate()

    def _exchange(self, connection: Connection) -> None:
        try:
            frame = connection.recv_bytes(MAX_FRAME_BYTES)
        except (EOFError, TimeoutError, ConnectionError):
            return
        except OSError:  # over `MAX_FRAME_BYTES`: refused unread
            frame = None
        began = time.monotonic()
        request = parse_request(frame) if frame is not None else None
        if request is None:
            log_event("bad_request", level=logging.WARNING)
            self._answer(connection, {"ok": False, "error": "bad_request"})
            return
        operation, texts = request
        count = len(texts) if texts is not None else 0
        try:
            response = self._execute(operation, texts)
        except Exception as exc:  # the model failed: its message may hold the text, never logged
            log_event(
                "embedder_error",
                level=logging.ERROR,
                operation=operation,
                texts=count,
                error_class=type(exc).__name__,
            )
            response = {"ok": False, "error": "unavailable"}
        else:
            log_event(
                "request",
                operation=operation,
                texts=count,
                duration_ms=int((time.monotonic() - began) * 1000),
            )
        self._answer(connection, response)

    def _execute(
        self, operation: Literal["info", "query", "documents"], texts: tuple[str, ...] | None
    ) -> dict[str, Any]:
        response: dict[str, Any] = {"ok": True, "model_id": self.embedder.model_id}
        if operation == "info":
            response["dimension"] = self.embedder.dimension
        elif operation == "query":
            assert texts is not None
            with self.gate.query():
                response["vector"] = _floats(self.embedder.embed_query(texts[0]))
        else:
            assert texts is not None
            vectors: list[list[float]] = []
            for start in range(0, len(texts), MICRO_BATCH):
                with self.gate.passage():
                    batch = self.embedder.embed_documents(texts[start : start + MICRO_BATCH])
                vectors.extend(_floats(vector) for vector in batch)
            response["vectors"] = vectors
        return response


def _floats(vector: Sequence[float]) -> list[float]:
    return [float(x) for x in vector]


def _encode(message: dict[str, Any]) -> bytes:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class EmbeddingClient:
    """`Embedder` for the API and the worker: vectors from the embedding service, tokens counted
    locally (`token_counter`, or bge-m3's `TokenCounter` loaded at the first count; the API never
    counts). One connection per call, so the client is thread-safe. Every failure (service
    stopped, starting or silent, key missing or refused, another model version, malformed
    answer) raises `EmbeddingUnavailable`, within `EMBEDDING_QUERY_TIMEOUT_SECONDS` for a
    question and for `available()`, `INGESTION_LEASE_SECONDS` for passages. A request the
    service would refuse (empty or too long text) raises `ValueError` before anything is sent."""

    def __init__(
        self, settings: Settings, token_counter: Callable[[str], int] | None = None
    ) -> None:
        from app.db.tables import EMBEDDING_DIMENSION  # the column the vectors go to

        self.model_id: str = expected_model_id(settings)
        self.dimension: int = EMBEDDING_DIMENSION
        self._address = (settings.embedding_service_host, settings.embedding_service_port)
        key = settings.embedding_service_key
        self._key = key.get_secret_value().encode("utf-8") if key is not None else None
        self._query_timeout = settings.embedding_query_timeout_seconds
        self._documents_timeout = float(settings.ingestion_lease_seconds)
        self._model_dir = model_dir(settings)
        self._token_counter = token_counter if isinstance(token_counter, TokenCounter) else None
        self._chunk_token_counter = token_counter if self._token_counter is None else None
        self._counter_lock = threading.Lock()

    def available(self) -> bool:
        try:
            response = self._call({"op": "info"}, self._query_timeout)
        except EmbeddingUnavailable:
            return False
        return response.get("dimension") == self.dimension

    def count_tokens(self, text: str, *, add_special_tokens: bool = False) -> int:
        if not add_special_tokens and self._chunk_token_counter is not None:
            return self._chunk_token_counter(text)
        counter = self._token_counter
        if counter is None:
            with self._counter_lock:
                if self._token_counter is None:
                    self._token_counter = TokenCounter(self._model_dir)
                counter = self._token_counter
        return counter.count_tokens(text, add_special_tokens=add_special_tokens)

    def embed_query(self, text: str) -> list[float]:
        if not 1 <= len(text) <= MAX_QUERY_CHARS:
            raise ValueError(f"A question holds 1 to {MAX_QUERY_CHARS} characters.")
        response = self._call({"op": "query", "text": text}, self._query_timeout)
        return self._vector(response.get("vector"))

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if any(not text for text in texts):
            raise ValueError("A passage is never empty.")
        vectors: list[list[float]] = []
        for start in range(0, len(texts), MAX_DOCUMENTS):
            batch = list(texts[start : start + MAX_DOCUMENTS])
            response = self._call({"op": "documents", "texts": batch}, self._documents_timeout)
            received = response.get("vectors")
            if not isinstance(received, list) or len(received) != len(batch):
                raise EmbeddingUnavailable("Réponse du service d'embeddings invalide.")
            vectors.extend(self._vector(vector) for vector in received)
        return vectors

    def _vector(self, value: object) -> list[float]:
        if (
            not isinstance(value, list)
            or len(value) != self.dimension
            or not all(
                isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)
                for x in value
            )
        ):
            raise EmbeddingUnavailable("Réponse du service d'embeddings invalide.")
        return [float(x) for x in value]

    def _call(self, request: dict[str, Any], timeout: float) -> dict[str, Any]:
        frame = _encode(request)
        if len(frame) > MAX_FRAME_BYTES:
            raise ValueError("Request too large for the embedding service.")
        if self._key is None:
            raise EmbeddingUnavailable(
                "EMBEDDING_SERVICE_KEY n'est pas défini : le service d'embeddings est injoignable."
            )
        deadline = time.monotonic() + timeout
        try:
            connection = _connect(self._address, deadline)
        except OSError:
            raise EmbeddingUnavailable("Service d'embeddings injoignable.") from None
        try:
            _set_io_timeout(connection, _remaining(deadline))
            answer_challenge(connection, self._key)
            _set_io_timeout(connection, _remaining(deadline))
            deliver_challenge(connection, self._key)  # the service proves it holds the key too
            _set_io_timeout(connection, _remaining(deadline))
            connection.send_bytes(frame)
            answer = connection.recv_bytes(MAX_FRAME_BYTES)
        except AuthenticationError:
            raise EmbeddingUnavailable("Clé du service d'embeddings refusée.") from None
        except (OSError, EOFError):
            raise EmbeddingUnavailable("Service d'embeddings injoignable.") from None
        finally:
            connection.close()
        try:
            response = json.loads(answer.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise EmbeddingUnavailable("Réponse du service d'embeddings invalide.") from None
        if not isinstance(response, dict) or response.get("ok") is not True:
            raise EmbeddingUnavailable("Le service d'embeddings n'a pas pu calculer les vecteurs.")
        if response.get("model_id") != self.model_id:
            raise EmbeddingUnavailable(
                "Le service d'embeddings sert une autre version du modèle que celle attendue."
            )
        return response


def _remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError()
    return left


def _connect(address: tuple[str, int], deadline: float) -> Connection:
    """A blocking connection to the service, the TCP connection itself bounded by `deadline`
    (a closed local port takes ≈ 2 s to fail under Windows)."""
    sock = socket.create_connection(address, timeout=_remaining(deadline))
    sock.settimeout(None)
    return Connection(sock.detach())


def load_embedder(settings: Settings) -> Embedder:
    """bge-m3, loaded once in this process: offline (`HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` set
    before PyTorch and sentence-transformers are imported), on the CPU, `TORCH_THREADS` threads.
    Raises `EmbeddingUnavailable` (a message for the operator) when it cannot."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch

    from app.ingestion.embedder import SentenceTransformerEmbedder

    torch.set_num_threads(TORCH_THREADS)
    return SentenceTransformerEmbedder(model_dir(settings), expected_model_id(settings))


def main(settings: Settings | None = None) -> int:
    """`python -m app.ingestion.embedding_service`: checks the key and bge-m3 (FR-30: exit code 1
    and what to do), binds its port (a taken port fails before the loading), loads bge-m3 once
    (`load_embedder`), warms it up on `WARM_UP_TEXT`, then accepts connections and serves until
    interrupted."""
    if settings is None:
        try:
            settings = get_settings()
        except ValidationError as error:
            names = sorted({str(item["loc"][0]).upper() for item in error.errors() if item["loc"]})
            print(
                f"Configuration invalide ({', '.join(names)}) : corrigez le .env de la racine "
                f"(voir .env.example ; EMBEDDING_SERVICE_KEY demande au moins "
                f"{EMBEDDING_SERVICE_KEY_MIN_LENGTH} caractères aléatoires).",
                file=sys.stderr,
            )
            return 1
    key = settings.embedding_service_key
    if key is None:
        print(
            "EMBEDDING_SERVICE_KEY n'est pas défini : ajoutez au .env de la racine une clé d'au "
            f"moins {EMBEDDING_SERVICE_KEY_MIN_LENGTH} caractères aléatoires (voir .env.example), "
            "la même pour l'API et le worker.",
            file=sys.stderr,
        )
        return 1
    bge = next(s for s in local_models.check(settings).states if s.component.key == "bge-m3")
    if not bge.present:
        print(
            f"Modèle d'embeddings absent ou incomplet ({model_dir(settings)}) : lancez "
            f"`{DOWNLOAD_COMMAND}`.",
            file=sys.stderr,
        )
        return 1
    try:
        listener = listen(settings.embedding_service_host, settings.embedding_service_port)
    except (ValueError, OSError) as error:
        print(
            f"Le service d'embeddings ne peut pas écouter sur {settings.embedding_service_host}:"
            f"{settings.embedding_service_port} ({type(error).__name__}) : port déjà pris ou "
            "adresse refusée.",
            file=sys.stderr,
        )
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    began = time.monotonic()
    try:
        embedder = load_embedder(settings)
    except EmbeddingUnavailable as error:
        listener.close()
        print(str(error), file=sys.stderr)
        return 1
    try:
        embedder.embed_query(WARM_UP_TEXT)  # the first run of the model, before any question
    except Exception as error:  # its message may hold the text: the class name only
        listener.close()
        print(
            f"Le modèle d'embeddings a échoué à l'échauffement ({type(error).__name__}) : "
            f"vérifiez son dossier, ou relancez `{DOWNLOAD_COMMAND}`.",
            file=sys.stderr,
        )
        return 1
    service = EmbeddingService(embedder, key.get_secret_value().encode("utf-8"), listener)
    service.start()
    log_event(
        "ready",
        duration_ms=int((time.monotonic() - began) * 1000),
        port=service.address[1],
    )
    try:
        while service.running:
            time.sleep(0.5)  # interruptible by Ctrl+C under Windows, unlike a join
    except KeyboardInterrupt:
        pass
    finally:
        service.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
