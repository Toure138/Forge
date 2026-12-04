"""Fake document reader (spec 004, FR-73, plan P19 and « Outils de test »; T013).

`FakeReader(script)` implements `app.ingestion.reader.DocumentReader` without Docling. It recognizes
a file by the SHA-256 of its content (the samples of `tests/fakes/files.py`, distinct per seed) and
answers what the test scripted for it:

- a `ParsedDocument`: returned as is;
- a `ReadError`: a fresh `ReadError` with the same reason is raised;
- `blocked(event, then=…)`: waits until the test sets `event` (AC-20, AC-41), then answers `then`;
  `behavior.started` is set as soon as the reading begins;
- `pages(n)`: a document of `n` pages, one paragraph each; over `limits.max_pages`, `too_long`
  (a reader honors `ReadLimits`, FR-17).

A content that the script does not know raises `UnscriptedContent`, never a `ReadError`: a test that
forgot to script a file fails loudly instead of passing for a legitimate reading failure.

Behaviors for the reading child (T034; every one is picklable, so it crosses `spawn`):

- `crash(code, once=…)`: the process ends at once (`os._exit(code)`); with `once`, a marker file,
  only the first reading crashes, the next ones answer `then`;
- `never_ends(started=…)`: never answers (killed by the worker's time limit); `started` is a file
  created when the reading begins (cross-process signal);
- `gated(gate, then, started=…, hold_open=…)`: waits until the file `gate` exists, then answers
  `then` (a `ParsedDocument`, a `ReadError` or `crash(…)`); `hold_open` keeps the original open
  meanwhile, as Docling does (Windows: it cannot be deleted);
- `connects(address, then)`: tries to open a TCP connection to `address` (it must be refused by
  the child's network guard), then answers `then`;
- `raises(message)`: an unexpected exception (`RuntimeError(message)`);
- `probe()`: a document whose text tells what the reading child had set when this module was
  imported (offline variables, network guard).

`create_scripted(script, calls_file=…)` is the factory the child imports
(`"tests.fakes.reader:create_scripted"`); `calls_file` receives one JSON line per reading (digest,
media type, file name of the path received), since the parent cannot see the child's `calls`.
"""

import contextlib
import hashlib
import json
import os
import re
import socket
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from app.ingestion.reader import Block, ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import MediaType

_SHA256 = re.compile(r"^[0-9a-f]{64}$")

# What the process had set when this module was imported: in the reading child, the offline
# variables and the network guard must already be in place (T034, `probe()`).
IMPORT_STATE: Final = {
    "hf_hub_offline": os.environ.get("HF_HUB_OFFLINE"),
    "transformers_offline": os.environ.get("TRANSFORMERS_OFFLINE"),
    "network_guarded": bool(getattr(socket.socket.connect, "forge_network_guard", False)),
}


class UnscriptedContent(LookupError):
    """The fake reader was given a file whose content no test scripted."""


@dataclass(frozen=True)
class Blocked:
    event: threading.Event
    then: ParsedDocument | ReadError
    timeout: float
    started: threading.Event = field(default_factory=threading.Event)


@dataclass(frozen=True)
class Pages:
    count: int


@dataclass(frozen=True)
class Crash:
    code: int = 70
    once: str | None = None  # marker file: only the first reading crashes
    then: ParsedDocument | None = None


@dataclass(frozen=True)
class NeverEnds:
    started: str | None = None
    limit: float = 60.0  # real seconds: a forgotten inline reading still ends


@dataclass(frozen=True)
class Gated:
    gate: str
    then: "ParsedDocument | ReadError | Crash"
    started: str | None = None
    hold_open: bool = False
    timeout: float = 30.0


@dataclass(frozen=True)
class Connects:
    address: tuple[str, int]
    then: ParsedDocument


@dataclass(frozen=True)
class Raises:
    message: str


@dataclass(frozen=True)
class Probe:
    pass


Answer = (
    ParsedDocument
    | ReadError
    | Blocked
    | Pages
    | Crash
    | NeverEnds
    | Gated
    | Connects
    | Raises
    | Probe
)


def simple_document(text: str = "Texte fictif du document.") -> ParsedDocument:
    return ParsedDocument(
        blocks=(Block(kind="paragraph", text=text, page=1),), page_count=1, location_kind="page"
    )


def blocked(
    event: threading.Event,
    then: ParsedDocument | ReadError | None = None,
    timeout: float = 30.0,
) -> Blocked:
    """Wait for `event` (at most `timeout` seconds, then `TimeoutError`: a test never hangs)."""
    return Blocked(
        event=event, then=then if then is not None else simple_document(), timeout=timeout
    )


def pages(count: int) -> Pages:
    if count < 1:
        raise ValueError("pages(n) needs n >= 1")
    return Pages(count)


def crash(code: int = 70, *, once: Path | None = None, then: ParsedDocument | None = None) -> Crash:
    """The reading process exits with `code` (`once`: only the first time, then `then`)."""
    return Crash(code=code, once=None if once is None else str(once), then=then)


def never_ends(*, started: Path | None = None) -> NeverEnds:
    return NeverEnds(started=None if started is None else str(started))


def gated(
    gate: Path,
    then: "ParsedDocument | ReadError | Crash | None" = None,
    *,
    started: Path | None = None,
    hold_open: bool = False,
) -> Gated:
    return Gated(
        gate=str(gate),
        then=then if then is not None else simple_document(),
        started=None if started is None else str(started),
        hold_open=hold_open,
    )


def connects(address: tuple[str, int], then: ParsedDocument | None = None) -> Connects:
    return Connects(address=address, then=then if then is not None else simple_document())


def raises(message: str) -> Raises:
    return Raises(message)


def probe() -> Probe:
    return Probe()


def _answer(answer: "ParsedDocument | ReadError | Crash") -> ParsedDocument:
    if isinstance(answer, ReadError):
        raise ReadError(answer.reason)
    if isinstance(answer, Crash):
        return _crash(answer)
    return answer


def _crash(answer: Crash) -> ParsedDocument:
    if answer.once is not None:
        marker = Path(answer.once)
        if marker.exists():
            return answer.then if answer.then is not None else simple_document()
        marker.touch()
    os._exit(answer.code)


def _touch(path: str | None) -> None:
    if path is not None:
        Path(path).touch()


def _wait_for(gate: Gated, path: Path) -> ParsedDocument:
    deadline = time.monotonic() + gate.timeout
    with path.open("rb") if gate.hold_open else contextlib.nullcontext():
        _touch(gate.started)
        while not Path(gate.gate).exists():
            if time.monotonic() > deadline:
                raise TimeoutError("FakeReader: gated reading was never released")
            time.sleep(0.01)
    return _answer(gate.then)


def _never_end(answer: NeverEnds) -> ParsedDocument:
    _touch(answer.started)
    time.sleep(answer.limit)
    raise TimeoutError("FakeReader: a never-ending reading was not stopped")


def _connect(answer: Connects) -> ParsedDocument:
    # Refused (the guard), or nothing listens: the reading goes on, as Docling's would.
    with contextlib.suppress(OSError):
        socket.create_connection(answer.address, timeout=2).close()
    return answer.then


def _probe() -> ParsedDocument:
    text = " ".join(f"{key}={value}" for key, value in sorted(IMPORT_STATE.items()))
    return simple_document(text)


class FakeReader:
    """`DocumentReader` scripted by content digest; `calls` lists `(sha256, media_type)`."""

    def __init__(self, script: Mapping[str, Answer], calls_file: str | None = None) -> None:
        for digest in script:
            if not _SHA256.match(digest):
                raise ValueError(f"script keys are SHA-256 hex digests, got {digest!r}")
        self._script = dict(script)
        self._calls_file = calls_file
        self.calls: list[tuple[str, MediaType]] = []

    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.calls.append((digest, media_type))
        if self._calls_file is not None:
            line = {"sha256": digest, "media_type": media_type, "file_name": path.name}
            with open(self._calls_file, "a", encoding="utf-8") as calls:
                calls.write(json.dumps(line) + "\n")
        try:
            answer = self._script[digest]
        except KeyError:
            raise UnscriptedContent(
                f"FakeReader: no answer scripted for content {digest} "
                f"({len(self._script)} scripted)"
            ) from None
        if isinstance(answer, Blocked):
            answer.started.set()
            if not answer.event.wait(answer.timeout):
                raise TimeoutError("FakeReader: blocked reading was never released")
            return _answer(answer.then)
        if isinstance(answer, Pages):
            if answer.count > limits.max_pages:
                raise ReadError("too_long")
            return ParsedDocument(
                blocks=tuple(
                    Block(kind="paragraph", text=f"Contenu fictif de la page {n}.", page=n)
                    for n in range(1, answer.count + 1)
                ),
                page_count=answer.count,
                location_kind="page",
            )
        if isinstance(answer, NeverEnds):
            return _never_end(answer)
        if isinstance(answer, Gated):
            return _wait_for(answer, path)
        if isinstance(answer, Connects):
            return _connect(answer)
        if isinstance(answer, Raises):
            raise RuntimeError(answer.message)
        if isinstance(answer, Probe):
            return _probe()
        return _answer(answer)


def create_scripted(script: Mapping[str, Answer], calls_file: str | None = None) -> FakeReader:
    """Factory imported by the reading child: `"tests.fakes.reader:create_scripted"`."""
    return FakeReader(script, calls_file=calls_file)


def read_calls(calls_file: Path) -> list[dict[str, str]]:
    """The readings a child recorded in `calls_file` (none if it does not exist)."""
    if not calls_file.exists():
        return []
    return [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]
