"""The reading child (spec 004, FR-23, FR-25, FR-26, FR-27; plan P2, « Enfant de lecture »; ADR-0005
decision 2; T034, T035).

A document is read in a child process, never in the worker: a document that crashes, hangs or
exhausts the reader costs one child, never the worker nor the API.

- **Started on demand** (first document to read) with the `spawn` context; reused between
  documents; **replaced** after a crash, an unexpected exception, a time limit or a deletion during
  the reading (the worker kills it), and after `READER_RECYCLE_AFTER` documents; **stopped** after
  `READER_IDLE_SECONDS` of the injected clock without a document (stop message, then `terminate`
  after `STOP_GRACE_SECONDS`).
- The child receives the **import path** of its reader factory (`"module:function"`) and the
  factory's arguments as a pickle that it loads only after it has set the offline variables
  (`HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`) and its **network guard**: `socket.socket.connect` and
  `connect_ex` refuse every connection and count it; the count goes back to the parent with every
  answer (FR-25, AC-72).
- A request holds the path of the original (named by its id: never the document's name), its media
  type and the limits. The child runs `precheck` (`archive_limits`) **before** the reader, whatever
  the reader (FR-26: a bomb is never given to Docling).
- `strip_annotations` (spec 006, FR-34), for the export of a native Google file only: after the
  prechecks, the child rewrites the staged copy without its comments and suggestions
  (`ooxml_annotations`), so that the reader never sees them.
- The answer is **JSON**, bounded (`RESPONSE_MAX_BYTES`) and checked field by field: the child reads
  untrusted documents, so the parent never unpickles anything it sends. An unexpected exception of
  the reader goes back as its class name and its stack frames (module, function, line), never its
  message (it may hold the document's content). Anything else (death, broken pipe, malformed
  answer) is `ReaderCrashed`.
- `previews` (spec 028, plan P4): the same child makes the previews of a document in a directory
  given by the parent, without its reader; the answer holds numbers and closed reasons, checked
  here, and the files are checked by `previews.collect`.
- Killing: `terminate`, then `kill` (on Windows both are `TerminateProcess`). The connection of a
  child is closed only by the thread that reads it, or when no reading is in progress: a pipe handle
  is never closed under a waiting thread (Windows reuses handle values).

The time limit and the lease are the worker's (`worker.Worker._guarded`, injected clock); this
module only waits for the answer, checking every `poll_seconds` (real time) that the child lives.
This module imports neither Docling nor PyTorch: the factory's module is imported in the child
only.
"""

import contextlib
import importlib
import json
import multiprocessing
import os
import pickle
import re
import socket
import sys
import threading
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from functools import lru_cache
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, Final, cast, get_args

from app.core.clock import Clock
from app.ingestion import ooxml_annotations, previews
from app.ingestion.archive_limits import precheck
from app.ingestion.previews import MadePreview, PreviewKind, PreviewLimits, PreviewManifest
from app.ingestion.reader import Block, DocumentReader, ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import MediaType
from app.schemas.search import LocationKind

POLL_SECONDS: Final = 0.5
STOP_GRACE_SECONDS: Final = 5.0
KILL_GRACE_SECONDS: Final = 5.0
RESPONSE_MAX_BYTES: Final = 256 * 1024 * 1024
MAX_FRAMES: Final = 10
OFFLINE_ENVIRONMENT: Final = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
STOP_MESSAGE: Final = b'{"op": "stop"}'

_TARGET = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")
_CLASS_NAME = re.compile(r"^[A-Za-z_][\w.]{0,99}$")
_MODULE = re.compile(r"^[A-Za-z_][\w]*(\.[A-Za-z_][\w]*)*$")
_FRAME = re.compile(r"^[\w.<>?]{1,200}:[\w.<>]{1,200}:\d{1,7}$")
_MEDIA_TYPES = frozenset(get_args(MediaType))
_LOCATION_KINDS = frozenset(get_args(LocationKind))


@dataclass(frozen=True)
class ReaderFactory:
    """What the child imports to build its reader: `target` is `"package.module:function"`, called
    with `kwargs` (picklable; pickled when a child starts, so a mutable mapping is sent as it is at
    that moment)."""

    target: str
    kwargs: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not _TARGET.match(self.target):
            raise ValueError(f"a reader factory is 'package.module:function', got {self.target!r}")


class ReaderCrashed(Exception):
    """The child died, its pipe broke, or its answer was malformed (never trusted)."""

    def __init__(self, exitcode: int | None = None) -> None:
        super().__init__(exitcode)
        self.exitcode = exitcode


class ReaderFailed(Exception):
    """The reader raised an unexpected exception in the child: its class name and its frames only
    (`module:function:line`, innermost last), never its message."""

    def __init__(self, error_class: str, frames: Sequence[str] = ()) -> None:
        super().__init__(error_class)
        self.error_class = error_class
        self.frames = tuple(frames)


class NetworkBlocked(ConnectionRefusedError):
    """Raised by the child's network guard (FR-25)."""


def checked_read(
    reader: DocumentReader,
    path: Path,
    media_type: MediaType,
    limits: ReadLimits,
    *,
    strip_annotations: bool = False,
) -> ParsedDocument:
    """The prechecks (`archive_limits.precheck`: bombs, passwords, pages), then the reader. Used by
    the child and by the worker's inline runner: no reader ever sees a document that fails them.
    `strip_annotations` rewrites the file at `path` in between: never for an original."""
    precheck(path, media_type, limits)
    if strip_annotations:
        path.write_bytes(ooxml_annotations.strip(path.read_bytes()))
    return reader.read(path, media_type, limits)


# --- stack frames, never messages nor values -------------------------------------------------


@lru_cache(maxsize=1024)
def _module_of(filename: str) -> str:
    """The dotted module of a source file, relative to the deepest `sys.path` entry that holds it;
    `?` when there is none (never a path)."""
    if filename.startswith("<"):
        return "?"
    try:
        path = Path(filename).resolve()
    except OSError:
        return "?"
    best: tuple[str, ...] | None = None
    for entry in sys.path:
        try:
            root = Path(entry or ".").resolve()
        except OSError:
            continue
        if path.is_relative_to(root):
            parts = path.relative_to(root).parts
            if best is None or len(parts) < len(best):
                best = parts
    if not best or not best[-1].endswith(".py"):
        return "?"
    names = [*best[:-1], best[-1][: -len(".py")]]
    if names[-1] == "__init__":
        names.pop()
    module = ".".join(names)
    return module if _MODULE.match(module) else "?"


def stack_frames(exc: BaseException, limit: int = MAX_FRAMES) -> tuple[str, ...]:
    """`module:function:line` of the last `limit` frames of `exc`'s traceback (innermost last).
    Neither the message, nor a local or global value, nor a file path."""
    frames = []
    for frame, line in traceback.walk_tb(exc.__traceback__):
        code = frame.f_code
        frames.append(f"{_module_of(code.co_filename)}:{code.co_qualname}:{line}")
    return tuple(f for f in frames[-limit:] if _FRAME.match(f))


# --- the protocol (JSON both ways) -----------------------------------------------------------


def encode_parsed(parsed: ParsedDocument, blocked_connections: int) -> bytes:
    document = {
        "blocks": [
            [b.kind, b.text, b.level, b.page, [list(row) for row in b.rows]] for b in parsed.blocks
        ],
        "page_count": parsed.page_count,
        "location_kind": parsed.location_kind,
    }
    return _dumps(
        {"kind": "parsed", "document": document, "blocked_connections": blocked_connections}
    )


def _dumps(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _int(value: object, *, low: int = 0, high: int = 10**9) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError("an integer out of range")
    return value


def _optional_int(value: object) -> int | None:
    return None if value is None else _int(value, low=1)


def _str(value: object) -> str:
    if type(value) is not str:
        raise ValueError("a string was expected")
    return value


def _decode_document(value: object) -> ParsedDocument:
    if not isinstance(value, dict) or set(value) != {"blocks", "page_count", "location_kind"}:
        raise ValueError("malformed document")
    blocks = value["blocks"]
    if not isinstance(blocks, list):
        raise ValueError("malformed blocks")
    decoded = []
    for block in blocks:
        if not isinstance(block, list) or len(block) != 5:
            raise ValueError("malformed block")
        kind, text, level, page, rows = block
        if not isinstance(rows, list) or not all(isinstance(r, list) for r in rows):
            raise ValueError("malformed rows")
        decoded.append(
            Block(
                kind=_str(kind),  # type: ignore[arg-type]  # checked by Block
                text=_str(text),
                level=_optional_int(level),
                page=_optional_int(page),
                rows=tuple(tuple(_str(cell) for cell in row) for row in rows),
            )
        )
    location_kind = _str(value["location_kind"])
    if location_kind not in _LOCATION_KINDS:
        raise ValueError("unknown location kind")
    return ParsedDocument(
        blocks=tuple(decoded),
        page_count=_int(value["page_count"]),
        location_kind=cast(LocationKind, location_kind),
    )


def decode_reply(data: bytes) -> tuple[ParsedDocument | ReadError | ReaderFailed, int]:
    """The child's answer and its count of blocked connections. Anything but a well-formed JSON
    answer raises `ReaderCrashed` (the data is never unpickled, never trusted)."""

    def answer(reply: dict[str, Any]) -> ParsedDocument | ReadError:
        if reply["kind"] == "parsed":
            return _decode_document(reply["document"])
        if reply["kind"] == "read_error":
            return ReadError(reply["reason"])  # unknown reason: ValueError
        raise ValueError("unknown answer")

    return _decode(data, answer)


def decode_previews_reply(
    data: bytes, limits: PreviewLimits, page_count: int
) -> tuple[PreviewManifest | ReaderFailed, int]:
    """The same for the previews: what is announced is within the limits, each page once."""

    def answer(reply: dict[str, Any]) -> PreviewManifest:
        if reply["kind"] != "previews":
            raise ValueError("unknown answer")
        return _decode_manifest(reply["manifest"], limits, page_count)

    return _decode(data, answer)


def _decode[T](data: bytes, answer: Callable[[dict[str, Any]], T]) -> tuple[T | ReaderFailed, int]:
    try:
        reply = json.loads(data.decode("utf-8"))
        if not isinstance(reply, dict):
            raise ValueError("not an object")
        blocked = _int(reply["blocked_connections"])
        if reply["kind"] == "exception":
            error_class = _str(reply["error_class"])
            frames = reply["frames"]
            if not _CLASS_NAME.match(error_class) or not isinstance(frames, list):
                raise ValueError("malformed exception")
            kept = [f for f in frames if isinstance(f, str) and _FRAME.match(f)]
            return ReaderFailed(error_class, kept[-MAX_FRAMES:]), blocked
        return answer(reply), blocked
    except (ValueError, TypeError, KeyError, UnicodeDecodeError, RecursionError):
        raise ReaderCrashed() from None


def _decode_manifest(value: object, limits: PreviewLimits, page_count: int) -> PreviewManifest:
    if not isinstance(value, dict) or set(value) != {"previews", "skipped"}:
        raise ValueError("malformed manifest")
    rows, skipped = value["previews"], value["skipped"]
    if not isinstance(rows, list) or not isinstance(skipped, dict):
        raise ValueError("malformed manifest")
    made = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 5:
            raise ValueError("malformed preview")
        page, kind, width, height, size = row
        if _str(kind) not in previews.KINDS:
            raise ValueError("unknown kind")
        kind = cast(PreviewKind, kind)
        side = limits.side(kind)
        made.append(
            MadePreview(
                page=_int(page, low=1, high=page_count),
                kind=kind,
                width=_int(width, low=1, high=side),
                height=_int(height, low=1, high=side),
                size=_int(size, low=1, high=limits.max_bytes),
            )
        )
    if len({(preview.page, preview.kind) for preview in made}) != len(made):
        raise ValueError("the same page twice")
    if sum(preview.size for preview in made) > limits.document_max_bytes:
        raise ValueError("too many bytes")
    if not set(skipped) <= previews.SKIPS:
        raise ValueError("unknown reason")
    return PreviewManifest(
        tuple(made), {reason: _int(n, low=1, high=page_count) for reason, n in skipped.items()}
    )


def encode_manifest(manifest: PreviewManifest) -> dict[str, object]:
    return {
        "previews": [[p.page, p.kind, p.width, p.height, p.size] for p in manifest.previews],
        "skipped": dict(manifest.skipped),
    }


# --- the child -------------------------------------------------------------------------------

_blocked_connections = 0


def _install_network_guard() -> None:
    """Every outbound connection of the child is refused and counted (FR-25)."""

    def refuse(self: socket.socket, address: object) -> None:
        global _blocked_connections
        _blocked_connections += 1
        raise NetworkBlocked("network access is blocked in the reading child")

    def refuse_ex(self: socket.socket, address: object) -> int:
        refuse(self, address)
        return 1  # unreachable

    refuse.forge_network_guard = True  # type: ignore[attr-defined]
    refuse_ex.forge_network_guard = True  # type: ignore[attr-defined]
    socket.socket.connect = refuse  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = refuse_ex  # type: ignore[method-assign,assignment]


def _load_reader(target: str, kwargs_pickle: bytes) -> DocumentReader:
    module_name, function_name = target.split(":")
    module = importlib.import_module(module_name)
    factory: Callable[..., DocumentReader] = getattr(module, function_name)
    kwargs: dict[str, Any] = pickle.loads(kwargs_pickle)  # from the parent: trusted
    return factory(**kwargs)


def _serve_one(
    reader: DocumentReader | None, load_failure: BaseException | None, data: bytes
) -> bytes:
    request = json.loads(data.decode("utf-8"))
    before = _blocked_connections
    if request["op"] == "previews":
        return _serve_previews(request, before)
    try:
        if load_failure is not None:
            raise load_failure
        assert reader is not None
        limits = ReadLimits(**request["limits"])
        parsed = checked_read(
            reader,
            Path(request["path"]),
            request["media_type"],
            limits,
            strip_annotations=request["strip_annotations"] is True,
        )
    except ReadError as error:
        reply: dict[str, object] = {"kind": "read_error", "reason": error.reason}
    except Exception as exc:  # the reader's bug, or a resource exhausted (MemoryError)
        reply = _failure(exc)
    else:
        return encode_parsed(parsed, _blocked_connections - before)
    reply["blocked_connections"] = _blocked_connections - before
    return _dumps(reply)


def _failure(exc: Exception) -> dict[str, object]:
    return {
        "kind": "exception",
        "error_class": type(exc).__name__,
        "frames": list(stack_frames(exc)),
    }


def _serve_previews(request: dict[str, Any], before: int) -> bytes:
    """The document reader is not asked: a preview does not depend on it."""
    try:
        manifest = previews.make(
            Path(request["path"]),
            request["media_type"],
            PreviewLimits(**request["limits"]),
            Path(request["out_dir"]),
            page_count=request["page_count"],
        )
        reply: dict[str, object] = {"kind": "previews", "manifest": encode_manifest(manifest)}
    except Exception as exc:
        reply = _failure(exc)
    reply["blocked_connections"] = _blocked_connections - before
    return _dumps(reply)


def _child_main(connection: Connection, target: str, kwargs_pickle: bytes) -> None:
    """Entry point of the reading child. Offline variables and network guard first, then the
    reader's module; then one answer per request until a stop message or the end of the pipe."""
    os.environ.update(OFFLINE_ENVIRONMENT)
    _install_network_guard()
    reader: DocumentReader | None = None
    load_failure: BaseException | None = None
    try:
        reader = _load_reader(target, kwargs_pickle)
    except Exception as exc:  # reported at the first request, by class name and frames
        load_failure = exc
    try:
        while True:
            try:
                data = connection.recv_bytes()
            except (EOFError, OSError):
                return
            if data == STOP_MESSAGE:
                return
            connection.send_bytes(_serve_one(reader, load_failure, data))
    except KeyboardInterrupt:  # Ctrl+C in the worker's console reaches the child too
        return
    finally:
        connection.close()


# --- the parent ------------------------------------------------------------------------------


class _Child:
    """One child process and the parent's end of its pipe.

    The process is ended and closed by `discard` only; the pipe is closed once, by `discard` when
    no reading is in progress, otherwise by the reading thread when it ends (`end`)."""

    def __init__(self, process: Any, connection: Any) -> None:
        self.process = process
        self.connection = connection
        self.pid = int(process.pid)
        self._lock = threading.Lock()
        self._busy = False
        self._discarded = False
        self._pipe_closed = False

    def begin(self) -> None:
        with self._lock:
            if self._discarded:
                raise ReaderCrashed()
            self._busy = True

    def end(self) -> None:
        with self._lock:
            self._busy = False
            if self._discarded:
                self._close_pipe()

    def ask(self, request: bytes, poll_seconds: float) -> bytes:
        """Send `request` and wait for the answer, checking every `poll_seconds` that the child
        lives. A dead child, a broken pipe or an oversized answer is `ReaderCrashed`."""
        try:
            self.connection.send_bytes(request)
            while not self.connection.poll(poll_seconds):
                if not self.process.is_alive():
                    if self.connection.poll(0):  # an answer written just before exiting
                        break
                    raise ReaderCrashed(self.process.exitcode)
            return self.connection.recv_bytes(RESPONSE_MAX_BYTES)
        except (EOFError, OSError, ValueError):  # ValueError: the process was closed (killed)
            raise ReaderCrashed() from None

    def discard(self, *, graceful: bool) -> None:
        """End the child: a stop message first if `graceful` (and no reading is in progress),
        then `terminate`, then `kill`; then close the process."""
        with self._lock:
            if self._discarded:
                return
            self._discarded = True
            busy = self._busy
        if graceful and not busy:
            with contextlib.suppress(OSError, ValueError):
                self.connection.send_bytes(STOP_MESSAGE)
            self.process.join(STOP_GRACE_SECONDS)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(KILL_GRACE_SECONDS)
        if self.process.is_alive():
            self.process.kill()
            self.process.join()
        self.process.close()
        with self._lock:
            if not self._busy:
                self._close_pipe()

    def _close_pipe(self) -> None:
        if not self._pipe_closed:
            self._pipe_closed = True
            self.connection.close()


class ReaderProcess:
    """The worker's reading child (one at a time). `read` blocks: the worker calls it in a thread.

    `spawned_pids` lists the children started so far (oldest first); `blocked_connections` counts
    the connections the children's guard refused."""

    def __init__(
        self,
        factory: ReaderFactory,
        *,
        clock: Clock,
        recycle_after: int,
        idle_seconds: float,
        poll_seconds: float = POLL_SECONDS,
    ) -> None:
        self.factory = factory
        self.clock = clock
        self.recycle_after = recycle_after
        self.idle = timedelta(seconds=idle_seconds)
        self.poll_seconds = poll_seconds
        self.spawned_pids: list[int] = []
        self.blocked_connections = 0
        self._lock = threading.Lock()
        self._child: _Child | None = None
        self._served = 0
        self._last_used: datetime | None = None

    @property
    def pid(self) -> int | None:
        """The current child's process id; None when there is none."""
        child = self._child
        return None if child is None else child.pid

    def read(
        self,
        path: Path,
        media_type: MediaType,
        limits: ReadLimits,
        *,
        strip_annotations: bool = False,
    ) -> ParsedDocument:
        """Read the file at `path` in the child (started if needed). Raises `ReadError` (closed
        reason), `ReaderFailed` (the reader's exception) or `ReaderCrashed`; after the last two the
        child is replaced."""
        if media_type not in _MEDIA_TYPES:
            raise ValueError(f"unknown media type {media_type!r}")
        request = _dumps(
            {
                "op": "read",
                "path": str(path),
                "media_type": media_type,
                "limits": {
                    "max_pages": limits.max_pages,
                    "max_uncompressed_bytes": limits.max_uncompressed_bytes,
                    "max_archive_entries": limits.max_archive_entries,
                },
                "strip_annotations": strip_annotations,
            }
        )
        answer = cast(ParsedDocument | ReadError, self._exchange(request, decode_reply))
        if isinstance(answer, ReadError):
            raise answer
        return answer

    def previews(
        self,
        path: Path,
        media_type: MediaType,
        limits: PreviewLimits,
        out_dir: Path,
        *,
        page_count: int,
    ) -> PreviewManifest:
        """Make the previews of the file at `path` in `out_dir` (spec 028). Raises `ReaderFailed`
        or `ReaderCrashed`, as `read`. What is announced is checked, the files are not yet."""
        if media_type not in _MEDIA_TYPES:
            raise ValueError(f"unknown media type {media_type!r}")
        request = _dumps(
            {
                "op": "previews",
                "path": str(path),
                "media_type": media_type,
                "limits": asdict(limits),
                "out_dir": str(out_dir),
                "page_count": page_count,
            }
        )
        return self._exchange(request, lambda data: decode_previews_reply(data, limits, page_count))

    def _exchange[T](
        self, request: bytes, decode: Callable[[bytes], tuple[T | ReaderFailed, int]]
    ) -> T:
        child = self._current_child()
        child.begin()
        try:
            data = child.ask(request, self.poll_seconds)
        except ReaderCrashed:
            child.end()
            self._drop(child, graceful=False)
            raise
        child.end()
        try:
            answer, blocked = decode(data)
        except ReaderCrashed:
            self._drop(child, graceful=False)
            raise
        self.blocked_connections += blocked
        self._last_used = self.clock.now()
        if isinstance(answer, ReaderFailed):
            self._drop(child, graceful=False)
            raise answer
        self._served += 1
        if self._served >= self.recycle_after:
            self._drop(child, graceful=True)
        return answer

    def kill(self) -> None:
        """Kill the current child (a time limit, a deletion during the reading): the thread that
        waits for it gets `ReaderCrashed`, and the next reading starts a new child."""
        child = self._child
        if child is not None:
            self._drop(child, graceful=False)

    def stop_if_idle(self, now: datetime) -> bool:
        """Stop the child if it has read nothing for `idle_seconds` (injected clock). True when a
        child was stopped."""
        child = self._child
        if child is None or self._last_used is None or now - self._last_used < self.idle:
            return False
        self._drop(child, graceful=True)
        return True

    def close(self) -> None:
        """Stop the child, if any (the worker stops)."""
        child = self._child
        if child is not None:
            self._drop(child, graceful=True)

    def _current_child(self) -> _Child:
        with self._lock:
            if self._child is None:
                self._child = self._spawn()
                self._served = 0
                self._last_used = self.clock.now()
            return self._child

    def _spawn(self) -> _Child:
        context = multiprocessing.get_context("spawn")
        parent_end, child_end = context.Pipe(duplex=True)
        process = context.Process(
            target=_child_main,
            args=(child_end, self.factory.target, pickle.dumps(dict(self.factory.kwargs))),
            name="forge-reader",
            daemon=True,  # never outlives the worker
        )
        process.start()
        child_end.close()
        child = _Child(process, parent_end)
        self.spawned_pids.append(child.pid)
        return child

    def _drop(self, child: _Child, *, graceful: bool) -> None:
        with self._lock:
            if self._child is child:
                self._child = None
        child.discard(graceful=graceful)
