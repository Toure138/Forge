"""The reading child (spec 004, T034; FR-23, FR-25, FR-27, AC-30 (« the API answers »), AC-32,
AC-33, AC-72 (the child's guard); plan P2 and « Enfant de lecture »).

The worker reads in a child process (`runner="process"`): `spawn`, started on demand, reused,
killed (`terminate`, then `kill`) and replaced after a crash, a time limit, a deletion during the
reading or an unexpected exception, recycled after `READER_RECYCLE_AFTER` documents, stopped after
`READER_IDLE_SECONDS` without a document (injected clock). Offline variables and the network guard
are set in the child before its reader is imported; the child only ever receives the path of the
original (named by its id), its media type and the limits. Its answer is validated JSON, never a
pickle.

These tests start real children with the fake reader (`tests.fakes.reader:create_scripted`), never
PyTorch nor Docling. Every test ends with no child process alive.
"""

import logging
import multiprocessing
import multiprocessing.connection
import multiprocessing.reduction
import pickle
import socket
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.ingestion import reader_process
from app.ingestion.reader_process import ReaderCrashed
from tests.factories import World
from tests.fakes.reader import (
    connects,
    crash,
    gated,
    never_ends,
    probe,
    raises,
    read_calls,
    simple_document,
)
from tests.ingestion.conftest import (
    run_worker_until_idle,
    wait_until,
    worker_in_background,
    worker_session,
)
from tests.ingestion.test_worker import (
    Script,
    chunk_rows,
    job_row,
    records,
    status_of,
)

CHILD_WAIT = 60.0  # real seconds: a child starts in one or two seconds on the slow machine


@pytest.fixture(autouse=True)
def no_child_survives() -> Iterator[None]:
    yield
    assert multiprocessing.active_children() == [], "a reading child survived the test"


def documents_url(world: World) -> str:
    return f"/api/knowledge-bases/{world.contrats.id}/documents"


def test_read_timeout_on_test_clock(
    kb_world: World, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-32 (FR-27): a reading that never ends is stopped after `READ_TIMEOUT_SECONDS` of the
    injected clock (61 minutes, no real wait): `timeout`, no retry, its child killed; the next
    document is read by a new child and indexed."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    started = tmp_path / "started"
    calls = tmp_path / "calls.jsonl"
    stuck = script.add(never_ends(started=started))
    world.clock.advance(seconds=1)
    following = script.add(simple_document("Document suivant."))

    with worker_in_background(world, reader=script.factory(calls), runner="process") as worker:
        wait_until(started.exists, timeout=CHILD_WAIT)
        reading = worker.reader_process
        assert reading is not None
        first_child = reading.pid
        world.clock.advance(minutes=61)
        wait_until(lambda: status_of(world, stuck) == ("error", "timeout"))
        wait_until(lambda: status_of(world, following) == ("indexed", None), timeout=CHILD_WAIT)
        assert reading.spawned_pids[0] == first_child
        assert len(reading.spawned_pids) == 2  # the stuck child was killed, a new one started

    assert job_row(world, stuck) is None
    assert len(records(caplog, "timeout")) == 1
    assert [c["sha256"] for c in read_calls(calls)].count(next(iter(script.answers))) == 1


def test_crashing_reader_retried_then_internal_error(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-33 (FR-23, FR-29): a reader that ends its process abruptly (`os._exit(70)`) is retried
    up to `INGESTION_MAX_ATTEMPTS`, each time in a new child, then the document is in error
    `internal_error`; the other documents are indexed and the API answers."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    crashing = script.add(crash(70))
    others = [script.add(simple_document(f"Autre document {n}.")) for n in range(2)]

    assert run_worker_until_idle(world, reader=script.factory(), runner="process") == 6

    assert status_of(world, crashing) == ("error", "internal_error")
    assert job_row(world, crashing) is None
    for document in others:
        assert status_of(world, document) == ("indexed", None)
    crashed = records(caplog, "reader_crashed")
    assert [r.getMessage().split("attempt=")[1].split(" ")[0] for r in crashed] == ["1", "2", "3"]
    assert all(f"document_id={crashing}" in r.getMessage() for r in crashed)
    listed = world.client_as(world.carole, world.acme).get(documents_url(world))
    assert listed.status_code == 200


def test_api_responsive_while_worker_reads(kb_world: World, tmp_path: Path) -> None:
    """AC-30 (« the API answers normally during the processing »), FR-23: while the child is
    blocked on a document, then while it crashes on it again and again, the API answers at once."""
    world = kb_world
    script = Script(world)
    gate, started = tmp_path / "gate", tmp_path / "started"
    document = script.add(gated(gate, crash(70), started=started))
    carole = world.client_as(world.carole, world.acme)

    with worker_in_background(world, reader=script.factory(), runner="process"):
        wait_until(started.exists, timeout=CHILD_WAIT)
        begun = time.monotonic()
        listed = carole.get(documents_url(world))
        assert time.monotonic() - begun < 5
        assert listed.status_code == 200
        assert [i["status"] for i in listed.json()["items"]] == ["processing"]
        gate.touch()  # every reading now crashes its child
        wait_until(
            lambda: status_of(world, document) == ("error", "internal_error"), timeout=CHILD_WAIT
        )
        begun = time.monotonic()
        assert carole.get(documents_url(world)).status_code == 200
        assert carole.get("/api/health").status_code == 200
        assert time.monotonic() - begun < 5


def test_child_blocks_network_and_counts_attempts(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """FR-25, AC-72 (the child's guard): a reader that tries to open a connection (here to a
    socket listening on the loopback) is refused by the child's guard, which counts the attempt;
    the parent receives the count and logs it by identifiers only; nothing reached the listener.
    The offline variables and the guard were set before the reader's module was imported."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    script = Script(world)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(0.5)
        host, port = listener.getsockname()[:2]
        calling = script.add(connects((host, port), simple_document("Après la tentative.")))
        world.clock.advance(seconds=1)
        probing = script.add(probe())

        with worker_session(world, reader=script.factory(), runner="process") as session:
            assert session.until_idle() == 2
            reading = session.worker.reader_process
            assert reading is not None
            assert reading.blocked_connections == 1
            assert len(reading.spawned_pids) == 1

        with pytest.raises(TimeoutError):
            listener.accept()  # no connection ever reached it

    assert status_of(world, calling) == ("indexed", None)
    [blocked] = records(caplog, "network_blocked")
    assert blocked.levelno == logging.WARNING
    assert f"document_id={calling}" in blocked.getMessage()
    assert "connections=1" in blocked.getMessage()
    [state] = [r["text"] for r in chunk_rows(world, probing)]
    assert state == "hf_hub_offline=1 network_guarded=True transformers_offline=1"


def test_child_recycled_after_n_documents_and_after_incident(
    kb_world: World, tmp_path: Path
) -> None:
    """P2: the child is replaced after `READER_RECYCLE_AFTER` requests, the previews of a document
    being one more (spec 028; here 4: three documents, two children), and after an incident (a
    crash: the document is read again by a new child)."""
    world = kb_world
    script = Script(world)
    documents = []
    for n in range(3):
        documents.append(script.add(simple_document(f"Document {n}.")))
        world.clock.advance(seconds=1)
    flaky = script.add(crash(70, once=tmp_path / "crashed", then=simple_document("Relu.")))

    with worker_session(
        world, reader=script.factory(), runner="process", settings={"reader_recycle_after": 4}
    ) as session:
        reading = session.worker.reader_process
        assert reading is not None
        assert session.until_idle(max_jobs=3) == 3
        assert len(reading.spawned_pids) == 2
        assert [p.pid for p in multiprocessing.active_children()] == [reading.spawned_pids[1]]
        assert session.until_idle() == 2  # the crash, then the second reading
        assert len(reading.spawned_pids) == 3
        assert [p.pid for p in multiprocessing.active_children()] == [reading.spawned_pids[2]]

    for document in [*documents, flaky]:
        assert status_of(world, document) == ("indexed", None)


def test_child_killed_when_document_deleted_mid_read(
    kb_world: World, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-41 with a child (FR-35): the document is deleted while its child reads it, holding the
    original open (Windows: the deletion cannot remove the file). At the next renewal the worker
    sees the deletion, kills the child without waiting for it, then removes the original."""
    caplog.set_level(logging.INFO, logger="forge.ingestion")
    world = kb_world
    assert world.store is not None
    world.store._sleep = lambda _seconds: None  # type: ignore[method-assign]
    script = Script(world)
    gate, started = tmp_path / "gate", tmp_path / "started"
    document = script.add(
        gated(gate, simple_document("Jamais écrit."), started=started, hold_open=True)
    )
    original = world.store.path_for(world.acme, document)
    carole = world.client_as(world.carole, world.acme)

    with worker_in_background(world, reader=script.factory(), runner="process") as worker:
        wait_until(started.exists, timeout=CHILD_WAIT)
        reading = worker.reader_process
        assert reading is not None and reading.pid is not None
        deleted = carole.delete(f"{documents_url(world)}/{document}")
        assert deleted.status_code == 204
        if sys.platform == "win32":
            assert original.is_file()  # held open by the child
        world.clock.advance(seconds=31)
        wait_until(lambda: len(records(caplog, "abandoned_deleted")) == 1)
        assert reading.pid is None
        assert multiprocessing.active_children() == []
        assert not original.exists()

    assert not gate.exists()  # the reading was never let through
    assert status_of(world, document) is None
    assert job_row(world, document) is None
    assert chunk_rows(world) == []
    assert records(caplog, "indexed") == []


def test_document_name_never_sent_to_child(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Enfant de lecture »: nothing sent to the child (its spawn data, its requests) holds
    the document's name; the child reads the original by its id only."""
    world = kb_world
    script = Script(world)
    calls = tmp_path / "calls.jsonl"
    document = script.add(simple_document("Texte fictif."), name="Zorglub-Confidentiel.pdf")
    sent: list[bytes] = []
    real_send_bytes = multiprocessing.connection._ConnectionBase.send_bytes

    def dump(obj: Any, file: Any, protocol: int | None = None) -> None:
        data = bytes(multiprocessing.reduction.ForkingPickler.dumps(obj, protocol))
        sent.append(data)
        file.write(data)

    def send_bytes(self: Any, buf: Any, offset: int = 0, size: int | None = None) -> None:
        sent.append(bytes(buf))
        real_send_bytes(self, buf, offset, size)

    monkeypatch.setattr(multiprocessing.reduction, "dump", dump)
    monkeypatch.setattr(multiprocessing.connection._ConnectionBase, "send_bytes", send_bytes)

    assert run_worker_until_idle(world, reader=script.factory(calls), runner="process") == 1

    assert len(sent) >= 3  # spawn data, process object, one request
    for data in sent:
        for encoding in ("utf-8", "utf-16-le"):
            assert "Zorglub".encode(encoding) not in data
    assert [(c["file_name"], c["media_type"]) for c in read_calls(calls)] == [
        (str(document), "pdf")
    ]
    assert status_of(world, document) == ("indexed", None)


def test_child_started_on_demand_and_stopped_when_idle(kb_world: World) -> None:
    """Amended after T001: no child before the first document; after `READER_IDLE_SECONDS` of the
    injected clock without a document, the child is stopped (its process ended); the next
    document starts a new child and is indexed."""
    world = kb_world
    script = Script(world)

    with worker_session(
        world, reader=script.factory(), runner="process", settings={"reader_idle_seconds": 300}
    ) as session:
        reading = session.worker.reader_process
        assert reading is not None
        assert session.process_one() is False
        assert reading.pid is None and multiprocessing.active_children() == []

        first = script.add(simple_document("Premier."))
        assert session.until_idle() == 1
        child = reading.pid
        assert child is not None
        assert [p.pid for p in multiprocessing.active_children()] == [child]

        world.clock.advance(seconds=299)
        assert session.process_one() is False
        assert reading.pid == child
        world.clock.advance(seconds=1)
        assert session.process_one() is False
        assert reading.pid is None
        assert multiprocessing.active_children() == []

        second = script.add(simple_document("Second."))
        assert session.until_idle() == 1
        assert len(reading.spawned_pids) == 2 and reading.spawned_pids[0] == child

    assert status_of(world, first) == ("indexed", None)
    assert status_of(world, second) == ("indexed", None)


def test_unexpected_reader_exception_logs_class_and_frames_only(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Step 8 with a child: an unexpected exception of the reader is reported by its class name
    and its stack frames (module, function, line), never its message; the child is replaced
    (incident); with one attempt allowed, the document ends in `internal_error`."""
    caplog.set_level(logging.DEBUG)
    world = kb_world
    script = Script(world)
    document = script.add(raises("Xylophage: Zorglub Quetzalcoatl"))

    with worker_session(
        world, reader=script.factory(), runner="process", settings={"ingestion_max_attempts": 1}
    ) as session:
        assert session.until_idle() == 2
        reading = session.worker.reader_process
        assert reading is not None
        assert len(reading.spawned_pids) == 1 and reading.pid is None

    assert status_of(world, document) == ("error", "internal_error")
    [retried] = records(caplog, "retried")
    message = retried.getMessage()
    assert "error_class=RuntimeError " in message
    stack = message.split("stack=", 1)[1]
    assert "tests.fakes.reader:FakeReader.read:" in stack
    assert "/" not in stack and "\\" not in stack and ".py" not in stack
    for record in caplog.records:
        text = record.getMessage() + repr(record.args) + (record.exc_text or "")
        for secret in ("Zorglub", "Quetzalcoatl", "Xylophage"):
            assert secret not in text, (record.name, text)


class _Payload:
    """Unpickling it would create `marker`: what a compromised child could try."""

    def __init__(self, marker: Path) -> None:
        self.marker = marker

    def __reduce__(self) -> tuple[Any, ...]:
        return (Path.touch, (self.marker,))


@pytest.mark.parametrize(
    "answer",
    [
        "pickle",
        b"not json",
        b'{"kind": "parsed"}',
        b'{"kind": "read_error", "reason": "nope", "blocked_connections": 0}',
        b'{"kind": "exception", "error_class": "a b", "frames": [], "blocked_connections": 0}',
        b'{"kind": "parsed", "blocked_connections": 0, "document": {"blocks": [["heading",'
        b' "x", null, null, []]], "page_count": 1, "location_kind": "page"}}',
        b'{"kind": "parsed", "blocked_connections": -1, "document": {"blocks": [],'
        b' "page_count": 0, "location_kind": "none"}}',
    ],
    ids=[
        "pickle",
        "not_json",
        "no_document",
        "unknown_reason",
        "bad_class",
        "invalid_block",
        "negative_count",
    ],
)
def test_child_answer_is_validated_json_never_unpickled(
    tmp_path: Path, answer: bytes | str
) -> None:
    """The child reads untrusted documents: its answer is decoded as bounded JSON and checked
    field by field; anything else is a crash of the child (never unpickled, never trusted)."""
    marker = tmp_path / "unpickled"
    data = pickle.dumps(_Payload(marker)) if answer == "pickle" else answer
    assert isinstance(data, bytes)

    with pytest.raises(ReaderCrashed):
        reader_process.decode_reply(data)

    assert not marker.exists()


def test_child_answer_roundtrip() -> None:
    """A valid answer decodes to the same document, reason or exception (class and frames)."""
    document = simple_document("Texte fictif.")
    assert reader_process.decode_reply(reader_process.encode_parsed(document, 2)) == (
        document,
        2,
    )
    _, blocked = reader_process.decode_reply(
        b'{"kind": "read_error", "reason": "too_long", "blocked_connections": 0}'
    )
    assert blocked == 0
