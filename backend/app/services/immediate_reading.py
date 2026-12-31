"""A file read during its own upload (spec 047, ADR-0037): the light reader in its isolated child,
then the passages. Neither the worker, a job, an embedding nor a model takes part in it."""

import asyncio
import logging
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Final, Protocol

import anyio

from app.core.clock import Clock
from app.core.config import Settings
from app.ingestion.archive_limits import precheck
from app.ingestion.chunker import ChunkDraft, chunk
from app.ingestion.light_reader import LightReader
from app.ingestion.reader import ParsedDocument, ReadError, ReadLimits
from app.ingestion.reader_process import (
    ReaderCrashed,
    ReaderFactory,
    ReaderFailed,
    ReaderProcess,
)
from app.schemas.documents import MediaType

logger = logging.getLogger("forge.attachments")

# Beyond, the file is refused rather than cut: about eight million characters.
MAX_PASSAGES: Final = 5_000
IMAGES: Final[frozenset[MediaType]] = frozenset({"png", "jpeg", "tiff"})


def about_tokens(text: str) -> int:
    """No tokenizer here: about four characters for a token, never less than what is there."""
    return (len(text) + 3) // 4


class Reads(Protocol):
    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument: ...

    def kill(self) -> None: ...

    def close(self) -> None: ...


class InPlace:
    """The same reading in this process, for the tests of the API."""

    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        precheck(path, media_type, limits)
        return LightReader().read(path, media_type, limits)

    def kill(self) -> None: ...

    def close(self) -> None: ...


def child(settings: Settings, clock: Clock) -> ReaderProcess:
    return ReaderProcess(
        ReaderFactory("app.ingestion.light_reader:create"),
        clock=clock,
        recycle_after=settings.reader_recycle_after,
        idle_seconds=settings.reader_idle_seconds,
        poll_seconds=0.05,
    )


@dataclass(frozen=True)
class ReadNow:
    passages: tuple[ChunkDraft, ...]
    page_count: int | None


class ImmediateReading:
    """One file at a time: the others wait for their turn, within the same time limit."""

    def __init__(self, reader: Reads, settings: Settings) -> None:
        self._reader = reader
        self._settings = settings
        self._one = asyncio.Lock()
        self._limits = ReadLimits(
            max_pages=settings.attachment_read_max_pages,
            max_uncompressed_bytes=settings.read_max_uncompressed_bytes,
            max_archive_entries=settings.read_max_archive_entries,
        )

    async def read(self, path: Path, media_type: MediaType) -> ReadNow:
        """`ReadError`, with its closed reason: nothing of the file is kept."""
        if media_type in IMAGES:
            raise ReadError("no_text")
        try:
            with anyio.fail_after(self._settings.attachment_immediate_seconds):
                async with self._one:
                    return await self._read(path, media_type)
        except TimeoutError:
            await anyio.to_thread.run_sync(self._reader.kill)
            raise ReadError("timeout") from None

    async def _read(self, path: Path, media_type: MediaType) -> ReadNow:
        try:
            parsed = await anyio.to_thread.run_sync(
                partial(self._reader.read, path, media_type, self._limits), abandon_on_cancel=True
            )
        except (ReaderCrashed, ReaderFailed) as error:
            # The class only: the text of an error may quote the file.
            logger.warning("immediate_reading_failed error_class=%s", type(error).__name__)
            raise ReadError("unreadable") from None
        drafts = await anyio.to_thread.run_sync(
            partial(
                chunk,
                parsed,
                about_tokens,
                max_tokens=self._settings.chunk_max_tokens,
                overlap_tokens=self._settings.chunk_overlap_tokens,
            )
        )
        if not drafts:
            raise ReadError("no_text")
        if len(drafts) > MAX_PASSAGES:
            raise ReadError("too_long")
        return ReadNow(tuple(drafts), parsed.page_count or None)

    async def close(self) -> None:
        await anyio.to_thread.run_sync(self._reader.close)
