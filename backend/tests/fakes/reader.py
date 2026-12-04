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
forgot to script a file fails loudly instead of passing for a legitimate reading failure. `crash`
and `never_ends`, and the factories importable by the reading child, come with T034.
"""

import hashlib
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.ingestion.reader import Block, ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import MediaType

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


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


Answer = ParsedDocument | ReadError | Blocked | Pages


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


def _answer(answer: ParsedDocument | ReadError) -> ParsedDocument:
    if isinstance(answer, ReadError):
        raise ReadError(answer.reason)
    return answer


class FakeReader:
    """`DocumentReader` scripted by content digest; `calls` lists `(sha256, media_type)`."""

    def __init__(self, script: Mapping[str, Answer]) -> None:
        for digest in script:
            if not _SHA256.match(digest):
                raise ValueError(f"script keys are SHA-256 hex digests, got {digest!r}")
        self._script = dict(script)
        self.calls: list[tuple[str, MediaType]] = []

    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.calls.append((digest, media_type))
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
        return _answer(answer)
