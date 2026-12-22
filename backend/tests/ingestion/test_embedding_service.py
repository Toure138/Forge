"""The embedding service and its client (spec 004, T038b; plan P20, P18; FR-30, FR-39, FR-52, AC-38;
constitution IX to XI for the channel).

The real server runs in a thread of the test, on a free port of the loopback, with a test key and
a `FakeEmbedder` behind it: no model is ever loaded. `EmbeddingClient` talks to it exactly as the
API and the worker do. The channel is `multiprocessing.connection` with an explicit, mutual HMAC
challenge, then one JSON request and one JSON response by `send_bytes` / `recv_bytes`: never
`pickle`.
"""

import ast
import hmac
import inspect
import json
import logging
import os
import pickle
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from multiprocessing import AuthenticationError
from multiprocessing.connection import (
    Client,
    Connection,
    Listener,
    answer_challenge,
    deliver_challenge,
)
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.ingestion import embedding_service
from app.ingestion.embedder import EmbeddingUnavailable
from app.ingestion.embedding_service import (
    MAX_DOCUMENTS,
    MAX_FRAME_BYTES,
    MAX_QUERY_CHARS,
    EmbeddingClient,
    EmbeddingService,
    listen,
)
from tests.conftest import BACKEND_DIR, settings_for_tests
from tests.fakes.embedder import FakeEmbedder

TEST_KEY = "test-embedding-service-key-0123456789abcdef"
OTHER_KEY = "another-embedding-service-key-fedcba9876543210"
DOWNLOAD_COMMAND = "uv run python -m app.ingestion.local_models download"
SECRET_TEXT = "Clause-confidentielle-7Q4Z du contrat Globex"


class SpyEmbedder(FakeEmbedder):
    """A `FakeEmbedder` that records every call it receives (texts included)."""

    def __init__(self, model_id: str = "fake-embedder@1") -> None:
        super().__init__(model_id)
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(("documents", tuple(texts)))
        return super().embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.calls.append(("query", (text,)))
        return super().embed_query(text)


@contextmanager
def running_service(
    embedder: Any, key: str = TEST_KEY, **options: Any
) -> Iterator[EmbeddingService]:
    service = EmbeddingService(embedder, key.encode("utf-8"), listen("127.0.0.1", 0), **options)
    service.start()
    try:
        yield service
    finally:
        service.close()


def settings_for(address: tuple[str, int], **overrides: Any) -> Settings:
    host, port = address
    values: dict[str, Any] = {
        "embedding_service_host": host,
        "embedding_service_port": port,
        "embedding_service_key": TEST_KEY,
        "embedding_model": "fake-embedder",
        "embedding_model_revision": "1",
    }
    return settings_for_tests(**(values | overrides))


def client_for(address: tuple[str, int], **overrides: Any) -> EmbeddingClient:
    return EmbeddingClient(settings_for(address, **overrides), FakeEmbedder().count_tokens)


def authenticated(address: tuple[str, int], key: str = TEST_KEY) -> Connection:
    """A raw connection through the mutual challenge, as the client does it."""
    connection = Client(address)
    answer_challenge(connection, key.encode("utf-8"))
    deliver_challenge(connection, key.encode("utf-8"))
    return connection


def closed(connection: Connection) -> bool:
    """Whether the peer has closed the connection (nothing more to read)."""
    try:
        connection.recv_bytes(MAX_FRAME_BYTES)
    except (EOFError, OSError):
        return True
    return False


def wait_until(condition: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not reached in time"
        time.sleep(0.01)


def test_query_and_documents_roundtrip() -> None:
    """The vectors through the channel are exactly the embedder's; the passages are computed one
    by one (micro-batch of 1, T001 5 bis), more than 8 passages take several requests; the client
    announces the expected model and counts tokens locally."""
    spy = SpyEmbedder()
    reference = FakeEmbedder()
    passages = [f"Passage {n} : le préavis est de {n} mois." for n in range(10)]
    with running_service(spy) as service:
        client = client_for(service.address)
        assert client.available()
        assert client.model_id == "fake-embedder@1"
        assert client.dimension == 1024
        assert client.embed_query("Quel est le préavis ?") == reference.embed_query(
            "Quel est le préavis ?"
        )
        assert client.embed_documents(passages) == reference.embed_documents(passages)
        assert client.embed_documents([]) == []
        assert client.count_tokens("le préavis est de trois mois") == 6
    assert spy.calls[0] == ("query", ("Quel est le préavis ?",))
    assert spy.calls[1:] == [("documents", (passage,)) for passage in passages]


def test_wrong_key_is_refused_before_any_text_is_read() -> None:
    """Constitution X and XI: a peer without the key gets nothing computed and nothing read. A
    client with another key is refused (`EmbeddingUnavailable`, `available()` false); a raw peer
    that skips the challenge and sends a request at once is refused too; the embedder has
    received no call, and the service still serves the right key afterwards."""
    spy = SpyEmbedder()
    with running_service(spy) as service:
        intruder = client_for(service.address, embedding_service_key=OTHER_KEY)
        with pytest.raises(EmbeddingUnavailable):
            intruder.embed_query(SECRET_TEXT)
        with pytest.raises(EmbeddingUnavailable):
            intruder.embed_documents([SECRET_TEXT])
        assert not intruder.available()

        raw = Client(service.address)
        with pytest.raises(AuthenticationError):
            answer_challenge(raw, OTHER_KEY.encode("utf-8"))
        assert closed(raw)
        raw.close()

        hasty = Client(service.address)
        hasty.recv_bytes(256)  # the challenge, left unanswered
        hasty.send_bytes(json.dumps({"op": "query", "text": SECRET_TEXT}).encode("utf-8"))
        answer = None
        with suppress(EOFError, OSError):
            answer = hasty.recv_bytes(256)
        assert answer in {None, b"#FAILURE#"}
        assert closed(hasty)
        hasty.close()

        assert spy.calls == []
        assert client_for(service.address).available()


def test_client_never_sends_text_to_an_unauthenticated_service() -> None:
    """The challenge is mutual: a process listening on the port without the key (it lets the
    client in, then cannot answer the client's own challenge) never receives a text."""
    rogue = Listener(("127.0.0.1", 0))
    received: list[bytes] = []

    def impersonate() -> None:
        connection = rogue.accept()
        try:
            connection.send_bytes(b"#CHALLENGE#{sha256}" + os.urandom(40))
            connection.recv_bytes(256)  # the client's answer: accepted without checking
            connection.send_bytes(b"#WELCOME#")
            received.append(connection.recv_bytes(256))  # the client's challenge, unanswerable
            connection.send_bytes(b"{sha256}" + bytes(32))
            while True:  # everything the client sends after the failed proof
                received.append(connection.recv_bytes(MAX_FRAME_BYTES))
        except (EOFError, OSError):
            pass
        finally:
            connection.close()

    thread = threading.Thread(target=impersonate, daemon=True)
    thread.start()
    try:
        with pytest.raises(EmbeddingUnavailable):
            client_for(rogue.address).embed_query(SECRET_TEXT)
        thread.join(10)
        assert not thread.is_alive()
    finally:
        rogue.close()
    assert received, "the client did challenge the service"
    assert received[0].startswith(b"#CHALLENGE#{sha256}")
    assert received[1:] in ([], [b"#FAILURE#"])  # the client's verdict on the proof; no request
    assert not any(SECRET_TEXT.encode("utf-8") in frame for frame in received)


SPRUNG: list[str] = []


def _spring(marker: str) -> str:
    SPRUNG.append(marker)
    return marker


class Trap:
    """A pickle whose loading would run `_spring` (a visible side effect)."""

    def __reduce__(self) -> tuple[Callable[[str], str], tuple[str]]:
        return (_spring, ("unpickled",))


def test_pickle_payload_is_never_unpickled() -> None:
    """Plan P20: the frames are JSON, never `pickle`. A pickle sent as the request (as bytes, or
    by `Connection.send`, which pickles) or in place of the challenge's answer is never loaded:
    no side effect, answer `bad_request`. And the module never calls `send` / `recv` nor passes
    an `authkey` (the stdlib's own handshake), nor imports `pickle`."""
    assert pickle.loads(pickle.dumps(Trap())) == "unpickled"  # the trap does spring when loaded
    SPRUNG.clear()
    spy = SpyEmbedder()
    with running_service(spy) as service:
        for send in ("bytes", "object"):
            connection = authenticated(service.address)
            if send == "bytes":
                connection.send_bytes(pickle.dumps(Trap()))
            else:
                connection.send(Trap())
            assert json.loads(connection.recv_bytes(MAX_FRAME_BYTES)) == {
                "ok": False,
                "error": "bad_request",
            }
            assert closed(connection)
            connection.close()

        connection = Client(service.address)
        connection.recv_bytes(256)
        connection.send_bytes(pickle.dumps(Trap())[:200])  # in place of the challenge's answer
        assert connection.recv_bytes(256) == b"#FAILURE#"
        assert closed(connection)
        connection.close()
    assert SPRUNG == []
    assert spy.calls == []

    tree = ast.parse(Path(embedding_service.__file__).read_text(encoding="utf-8"))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    attributes = {node.func.attr for node in calls if isinstance(node.func, ast.Attribute)}
    assert not attributes & {"send", "recv"}
    assert not any(keyword.arg == "authkey" for node in calls for keyword in node.keywords)
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    } | {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not {name for name in imported if name and name.split(".")[0] == "pickle"}


def _frame(request: object) -> bytes:
    return json.dumps(request).encode("utf-8")


BAD_REQUESTS = {
    "not_json": b"{",
    "not_utf8": b"\xff\xfe\xfd",
    "not_an_object": _frame(["query", "texte"]),
    "unknown_operation": _frame({"op": "delete"}),
    "extra_field": _frame({"op": "info", "organization_id": "x"}),
    "query_without_text": _frame({"op": "query"}),
    "query_empty": _frame({"op": "query", "text": ""}),
    "query_too_long": _frame({"op": "query", "text": "a" * (MAX_QUERY_CHARS + 1)}),
    "query_not_text": _frame({"op": "query", "text": 5}),
    "documents_none": _frame({"op": "documents", "texts": []}),
    "documents_too_many": _frame({"op": "documents", "texts": ["a"] * (MAX_DOCUMENTS + 1)}),
    "documents_not_texts": _frame({"op": "documents", "texts": ["a", 3]}),
    "documents_a_string": _frame({"op": "documents", "texts": "abc"}),
    "documents_empty_text": _frame({"op": "documents", "texts": [""]}),
    "deeply_nested": b"[" * 100_000,
}


def test_oversized_or_unknown_request_is_refused() -> None:
    """Closed operations (`info`, `query` of 1 to 2 000 characters, `documents` of 1 to 8 texts):
    any other shape gets `bad_request` and the connection is closed, without the embedder being
    called; a frame over 1 MiB is refused without being read; the bounds themselves pass; the
    client refuses to send what the service would refuse; the service keeps serving."""
    spy = SpyEmbedder()
    with running_service(spy) as service:
        for name, frame in BAD_REQUESTS.items():
            connection = authenticated(service.address)
            connection.send_bytes(frame)
            assert json.loads(connection.recv_bytes(MAX_FRAME_BYTES)) == {
                "ok": False,
                "error": "bad_request",
            }, name
            assert closed(connection), name
            connection.close()

        connection = authenticated(service.address)
        # a well-formed request, but over 1 MiB: read whole, it would be computed
        oversized = _frame({"op": "documents", "texts": ["a" * (MAX_FRAME_BYTES // 7)] * 8})
        assert len(oversized) > MAX_FRAME_BYTES
        sender = threading.Thread(target=lambda: _send_quietly(connection, oversized), daemon=True)
        sender.start()
        answer = None
        with suppress(EOFError, OSError):
            answer = json.loads(connection.recv_bytes(MAX_FRAME_BYTES))
        assert answer in [None, {"ok": False, "error": "bad_request"}]
        sender.join(10)
        connection.close()
        assert spy.calls == []

        client = client_for(service.address)
        assert len(client.embed_query("q" * MAX_QUERY_CHARS)) == 1024
        assert len(client.embed_documents(["p"] * MAX_DOCUMENTS)) == MAX_DOCUMENTS
        for refused in ("", "q" * (MAX_QUERY_CHARS + 1)):
            with pytest.raises(ValueError):
                client.embed_query(refused)
        with pytest.raises(ValueError):
            client.embed_documents(["passage", ""])
        with pytest.raises(ValueError):
            client.embed_documents(["p" * MAX_FRAME_BYTES])
    assert spy.calls[0] == ("query", ("q" * MAX_QUERY_CHARS,))
    assert len(spy.calls) == 1 + MAX_DOCUMENTS


def _send_quietly(connection: Connection, frame: bytes) -> None:
    with suppress(OSError):  # the service may close the connection without reading the frame
        connection.send_bytes(frame)


class GatedEmbedder(FakeEmbedder):
    """Blocks on its first passage until `free` is set; records the order of its computations."""

    def __init__(self) -> None:
        super().__init__()
        self.order: list[str] = []
        self.entered = threading.Event()
        self.free = threading.Event()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.order.extend(texts)
        if not self.free.is_set():
            self.entered.set()
            assert self.free.wait(10)
        return super().embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.order.append(text)
        return super().embed_query(text)


def test_questions_overtake_queued_passages() -> None:
    """Plan P20: a question that arrives while a batch of 8 passages is being computed is served
    right after the passage in progress, before the next passage."""
    gated = GatedEmbedder()
    passages = [f"passage {n}" for n in range(8)]
    results: dict[str, Any] = {}
    with running_service(gated) as service:
        indexing = threading.Thread(
            target=lambda: results.update(
                passages=client_for(service.address).embed_documents(passages)
            ),
            daemon=True,
        )
        indexing.start()
        assert gated.entered.wait(10)
        asking = threading.Thread(
            target=lambda: results.update(
                question=client_for(service.address).embed_query("la question")
            ),
            daemon=True,
        )
        asking.start()
        wait_until(lambda: service.gate.waiting_queries == 1)
        gated.free.set()
        asking.join(10)
        indexing.join(10)
    assert gated.order == ["passage 0", "la question", *passages[1:]]
    assert results["question"] == FakeEmbedder().embed_query("la question")
    assert results["passages"] == FakeEmbedder().embed_documents(passages)


def test_other_model_version_is_unavailable() -> None:
    """AC-38: every response carries the service's model; a service on `fake-embedder@2` is
    unavailable to a client that expects `@1`: no vector of another version gets through."""
    with running_service(SpyEmbedder("fake-embedder@2")) as service:
        client = client_for(service.address)
        assert not client.available()
        with pytest.raises(EmbeddingUnavailable):
            client.embed_query("Quel est le préavis ?")
        with pytest.raises(EmbeddingUnavailable):
            client.embed_documents(["Le préavis est de trois mois."])
        assert client_for(service.address, embedding_model_revision="2").available()


class WrongEmbedder(FakeEmbedder):
    """Announces 1024 dimensions but returns vectors of `length`, or values that are not numbers."""

    def __init__(self, vector: list[Any]) -> None:
        super().__init__()
        self._wrong = vector

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(self._wrong) for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return list(self._wrong)


class FailingEmbedder(FakeEmbedder):
    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError(f"model failure on {text}")

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise RuntimeError(f"model failure on {texts}")


@pytest.mark.parametrize(
    "vector", [[0.5] * 3, ["x"] * 1024, [float("nan")] * 1024], ids=["length", "text", "nan"]
)
def test_malformed_vectors_are_unavailable(vector: list[Any]) -> None:
    """The client checks every vector (dimension of the `chunks` column, finite numbers): a
    malformed answer is `EmbeddingUnavailable`, never a vector in the base. An embedder that
    fails gives `EmbeddingUnavailable` too, and the service keeps serving."""
    with running_service(WrongEmbedder(vector)) as service:
        client = client_for(service.address)
        with pytest.raises(EmbeddingUnavailable):
            client.embed_query("question")
        with pytest.raises(EmbeddingUnavailable):
            client.embed_documents(["passage"])
    with running_service(FailingEmbedder()) as service:
        client = client_for(service.address)
        with pytest.raises(EmbeddingUnavailable):
            client.embed_query("question")
        assert client.available()


def test_stopped_service_is_unavailable_within_timeout() -> None:
    """FR-30, plan P18: a stopped service, or one that accepts and never answers, gives
    `EmbeddingUnavailable` within `EMBEDDING_QUERY_TIMEOUT_SECONDS` (here 1 s), and
    `available()` is false within the same time: the API answers 503, the worker waits."""
    timeout = 1.0
    with running_service(SpyEmbedder()) as service:
        address = service.address
        assert client_for(address).available()
    client = client_for(address, embedding_query_timeout_seconds=timeout)
    for call in (lambda: client.embed_query("question"), lambda: client.available()):
        began = time.monotonic()
        with suppress(EmbeddingUnavailable):
            assert call() is False
        assert time.monotonic() - began < timeout + 0.5

    silent = Listener(("127.0.0.1", 0))  # accepts at the TCP level, never says a word
    try:
        client = client_for(silent.address, embedding_query_timeout_seconds=timeout)
        began = time.monotonic()
        with pytest.raises(EmbeddingUnavailable):
            client.embed_query("question")
        assert time.monotonic() - began < timeout + 0.5
        began = time.monotonic()
        assert not client.available()
        assert time.monotonic() - began < timeout + 0.5
    finally:
        silent.close()

    no_key = client_for(address, embedding_service_key=None)
    with pytest.raises(EmbeddingUnavailable, match="EMBEDDING_SERVICE_KEY"):
        no_key.embed_query("question")
    assert not no_key.available()


def test_service_refuses_to_start_without_key_or_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-30: `python -m app.ingestion.embedding_service` exits with code 1 and says what to do:
    the variable when the key is missing or too short, the command when bge-m3 is missing. The
    checks come before anything else: nothing listens, no model is loaded, and a refused key
    never appears."""

    def no_listening(host: str, port: int) -> Listener:
        raise AssertionError("the service must not listen before its checks")

    monkeypatch.setattr(embedding_service, "listen", no_listening)
    absent = tmp_path / "absent"
    assert embedding_service.main(settings_for_tests(local_models_dir=absent)) == 1
    error = capsys.readouterr().err
    assert "EMBEDDING_SERVICE_KEY" in error
    assert "32" in error

    keyed = settings_for_tests(local_models_dir=absent, embedding_service_key=TEST_KEY)
    assert embedding_service.main(keyed) == 1
    error = capsys.readouterr().err
    assert DOWNLOAD_COMMAND in error
    assert TEST_KEY not in error

    short = "trop-courte-7Q4Z"
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("EMBEDDING_")
    }
    environment |= {
        "EMBEDDING_SERVICE_KEY": short,
        "LOCAL_MODELS_DIR": str(absent),
        "PYTHONPATH": str(BACKEND_DIR),
    }
    result = subprocess.run(
        [sys.executable, "-m", "app.ingestion.embedding_service"],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=tmp_path,  # no `.env` around: only the variables above
        env=environment,
    )
    assert result.returncode == 1, result.stderr
    assert "EMBEDDING_SERVICE_KEY" in result.stderr
    assert short not in result.stderr + result.stdout
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "localhost", "::1"])
def test_non_loopback_address_is_rejected(host: str) -> None:
    """Plan P20: the service listens on an IPv4 loopback address only (it receives the texts of
    every organization); the settings refuse any other address too, `::1` included (hardening
    after T038b: `multiprocessing.connection` opens IPv4 sockets only for `(host, port)`)."""
    with pytest.raises(ValueError, match=r"127\.0\.0\.1"):
        listen(host, 0)
    with pytest.raises(ValidationError, match=r"(?i)embedding_service_host"):
        Settings(_env_file=None, embedding_service_host=host)


def test_received_texts_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    """NFR Observabilité, plan P20: the service logs the operation, the number of texts and the
    duration; never a text it received (a question, a passage, a refused request, a failure of
    the embedder whose message holds the text), nor the key."""
    caplog.set_level(logging.DEBUG)
    with running_service(SpyEmbedder()) as service:
        client = client_for(service.address)
        client.embed_query(SECRET_TEXT)
        client.embed_documents([SECRET_TEXT, f"{SECRET_TEXT} (suite)"])
        connection = authenticated(service.address)
        connection.send_bytes(_frame({"op": "query", "text": SECRET_TEXT, "extra": SECRET_TEXT}))
        connection.recv_bytes(MAX_FRAME_BYTES)
        connection.close()
        with pytest.raises(EmbeddingUnavailable):
            client_for(service.address, embedding_service_key=OTHER_KEY).embed_query(SECRET_TEXT)
    with running_service(FailingEmbedder()) as service, pytest.raises(EmbeddingUnavailable):
        client_for(service.address).embed_query(SECRET_TEXT)

    records = [record for record in caplog.records if record.name == "forge.embeddings"]
    assert records, "the service logs its requests"
    messages = [record.getMessage() for record in records]
    assert any("op=query" in message and "texts=1" in message for message in messages)
    assert any("op=documents" in message and "texts=2" in message for message in messages)
    assert any("bad_request" in message for message in messages)
    assert any("auth_failed error_class=AuthenticationError" in message for message in messages)
    assert any("error_class=RuntimeError" in message for message in messages)
    for record in caplog.records:
        text = " ".join(
            [record.getMessage(), repr(record.args), record.exc_text or "", str(record.exc_info)]
        )
        assert "7Q4Z" not in text
        assert TEST_KEY not in text
        assert OTHER_KEY not in text


# --- hardenings after T038b (T040) ---


def test_only_hmac_sha256_is_accepted_both_ways() -> None:
    """Hardening 4: the standard library would accept from a peer another digest of its list
    (HMAC-MD5 for old clients, SHA-1, SHA-512…), computed with the key. The service accepts an
    answer in `{sha256}` only: a peer that answers its challenge with the right key in `{md5}`,
    `{sha1}`, `{sha512}` or the legacy unprefixed HMAC-MD5 is refused (`#FAILURE#`, connection
    closed, nothing computed). The client answers a `{sha256}` challenge only: a process that
    challenges it in `{md5}`, even knowing the key, gets no answer and no text. A peer of the
    standard library (sha256 by default) still talks to both."""
    key = TEST_KEY.encode("utf-8")
    spy = SpyEmbedder()
    with running_service(spy) as service:
        for digest in ("md5", "sha1", "sha512", "legacy-md5"):
            raw = Client(service.address)
            challenge = raw.recv_bytes(256)
            assert challenge.startswith(b"#CHALLENGE#{sha256}")
            message = challenge[len(b"#CHALLENGE#") :]
            mac = hmac.new(key, message, "md5" if digest == "legacy-md5" else digest).digest()
            answer = mac if digest == "legacy-md5" else b"{%s}%s" % (digest.encode("ascii"), mac)
            raw.send_bytes(answer)
            assert raw.recv_bytes(256) == b"#FAILURE#", digest
            assert closed(raw), digest
            raw.close()
        assert spy.calls == []
        connection = authenticated(service.address)  # the standard library's own peer
        connection.send_bytes(_frame({"op": "info"}))
        assert json.loads(connection.recv_bytes(MAX_FRAME_BYTES))["ok"] is True
        connection.close()
        assert client_for(service.address).available()

    rogue = Listener(("127.0.0.1", 0))
    received: list[bytes] = []

    def challenge_in_md5() -> None:
        connection = rogue.accept()
        try:
            connection.send_bytes(b"#CHALLENGE#{md5}" + os.urandom(40))
            while True:
                received.append(connection.recv_bytes(MAX_FRAME_BYTES))
        except (EOFError, OSError):
            pass
        finally:
            connection.close()

    thread = threading.Thread(target=challenge_in_md5, daemon=True)
    thread.start()
    try:
        with pytest.raises(EmbeddingUnavailable):
            client_for(rogue.address).embed_query(SECRET_TEXT)
        thread.join(10)
        assert not thread.is_alive()
    finally:
        rogue.close()
    assert received == []

    # The MAC is compared in constant time (not observable by behavior: read in the source).
    source = inspect.getsource(embedding_service.deliver_challenge)
    assert "hmac.compare_digest(" in source and "==" not in source


def test_service_warms_up_before_listening(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Hardening 1: once bge-m3 is loaded, and before any connection is accepted, `main` computes
    the vector of a fixed text, so that the first real question does not pay the model's first
    run; the text is never logged, and `ready` is logged after it. The port is bound before the
    loading (a taken port fails at once), but nothing is accepted until the warm-up is done. A
    warm-up that fails stops the service: exit code 1, nothing served."""
    caplog.set_level(logging.DEBUG)
    events: list[tuple[str, ...]] = []
    bge = SimpleNamespace(component=SimpleNamespace(key="bge-m3"), present=True)
    monkeypatch.setattr(
        embedding_service.local_models, "check", lambda settings: SimpleNamespace(states=[bge])
    )
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: None)

    def bind(host: str, port: int) -> Listener:
        events.append(("bind",))
        return listen("127.0.0.1", 0)

    class Warming(SpyEmbedder):
        def embed_query(self, text: str) -> list[float]:
            events.append(("query", text))
            return super().embed_query(text)

    class Failing(FakeEmbedder):
        def embed_query(self, text: str) -> list[float]:
            events.append(("query", text))
            raise RuntimeError(f"model failure on {text}")

    class Recording(EmbeddingService):
        def start(self) -> "Recording":
            events.append(("serve",))
            return self  # nothing accepted: `running` stays false and `main` returns

    monkeypatch.setattr(embedding_service, "listen", bind)
    monkeypatch.setattr(embedding_service, "EmbeddingService", Recording)
    settings = settings_for_tests(embedding_service_key=TEST_KEY)
    embedder = Warming()

    def load(given: Settings) -> FakeEmbedder:
        events.append(("load",))
        return embedder

    monkeypatch.setattr(embedding_service, "load_embedder", load)
    assert embedding_service.main(settings) == 0
    warm_up = embedding_service.WARM_UP_TEXT
    assert events == [("bind",), ("load",), ("query", warm_up), ("serve",)]
    assert embedder.calls == [("query", (warm_up,))]
    messages = [r.getMessage() for r in caplog.records if r.name == "forge.embeddings"]
    assert any(message.startswith("ready ") for message in messages)
    assert not any(warm_up in r.getMessage() + repr(r.args) for r in caplog.records)

    events.clear()
    monkeypatch.setattr(embedding_service, "load_embedder", lambda given: Failing())
    assert embedding_service.main(settings) == 1
    assert events == [("bind",), ("query", warm_up)]
    error = capsys.readouterr().err
    assert "RuntimeError" in error and warm_up not in error
