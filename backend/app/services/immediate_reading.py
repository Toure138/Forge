"""A file read during its own upload (spec 047, ADR-0037): the light reader in its isolated child,
then the passages. Neither the worker, a job, an embedding nor a model takes part in it."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Final, Protocol

import anyio

from app.core.clock import Clock
from app.core.config import Settings
from app.ingestion import previews
from app.ingestion.chunker import ChunkDraft, chunk
from app.ingestion.light_reader import LightReader
from app.ingestion.previews import InvalidPreviews, PreviewLimits, PreviewManifest
from app.ingestion.reader import ParsedDocument, ReadError, ReadLimits
from app.ingestion.reader_process import (
    ReaderCrashed,
    ReaderFactory,
    ReaderFailed,
    ReaderProcess,
    checked_read,
)
from app.schemas.documents import MediaType

logger = logging.getLogger("forge.attachments")

# Beyond, the file is refused rather than cut: about eight million characters.
MAX_PASSAGES: Final = 5_000
IMAGES: Final[frozenset[MediaType]] = frozenset({"png", "jpeg", "tiff"})
# What a model that sees images is given (spec 048, FR-10): beyond, the providers reduce it again.
PHOTO_SIDE: Final = 1_568


def about_tokens(text: str) -> int:
    """No tokenizer here: about four characters for a token, never less than what is there."""
    return (len(text) + 3) // 4


class Reads(Protocol):
    def read(
        self,
        path: Path,
        media_type: MediaType,
        limits: ReadLimits,
        *,
        strip_annotations: bool = False,
    ) -> ParsedDocument: ...

    def previews(
        self,
        path: Path,
        media_type: MediaType,
        limits: PreviewLimits,
        out_dir: Path,
        *,
        page_count: int,
    ) -> PreviewManifest: ...

    def kill(self) -> None: ...

    def close(self) -> None: ...


class InPlace:
    """The same reading in this process, for the tests of the API."""

    def read(
        self,
        path: Path,
        media_type: MediaType,
        limits: ReadLimits,
        *,
        strip_annotations: bool = False,
    ) -> ParsedDocument:
        return checked_read(
            LightReader(), path, media_type, limits, strip_annotations=strip_annotations
        )

    def previews(
        self,
        path: Path,
        media_type: MediaType,
        limits: PreviewLimits,
        out_dir: Path,
        *,
        page_count: int,
    ) -> PreviewManifest:
        return previews.make(path, media_type, limits, out_dir, page_count=page_count)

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
        self._photo = PreviewLimits(
            page_max_side=PHOTO_SIDE,
            thumbnail_max_side=1,
            max_bytes=settings.preview_max_bytes,
            document_max_bytes=settings.preview_document_max_bytes,
            max_source_pixels=settings.preview_max_source_pixels,
            timeout_seconds=settings.attachment_immediate_seconds,
        )

    async def read(
        self, path: Path, media_type: MediaType, *, strip_annotations: bool = False
    ) -> ReadNow:
        """`ReadError`, with its closed reason: nothing of the file is kept. `strip_annotations`:
        the comments and suggestions of an export of Google leave the file at `path` first."""
        if media_type in IMAGES:
            raise ReadError("no_text")
        return await self._alone(partial(self._read, path, media_type, strip_annotations))

    async def photo(self, path: Path, media_type: MediaType, out_dir: Path) -> bytes:
        """The image at `path` made again in the child (spec 048, FR-10): a JPEG of `PHOTO_SIDE`
        pixels a side at most, with nothing but its pixels. `out_dir`: an empty directory, that the
        caller removes. `ReadError` as above."""
        return await self._alone(partial(self._reduce, path, media_type, out_dir))

    async def _alone[T](self, work: Callable[[], Awaitable[T]]) -> T:
        try:
            with anyio.fail_after(self._settings.attachment_immediate_seconds):
                async with self._one:
                    return await work()
        except TimeoutError:
            await anyio.to_thread.run_sync(self._reader.kill)
            raise ReadError("timeout") from None

    async def _reduce(self, path: Path, media_type: MediaType, out_dir: Path) -> bytes:
        def made() -> bytes:
            manifest = self._reader.previews(path, media_type, self._photo, out_dir, page_count=1)
            pages = [
                one.content
                for one in previews.collect(out_dir, manifest, self._photo)
                if one.kind == "page"
            ]
            if not pages:
                raise ReadError("unreadable")
            return pages[0]

        try:
            return await anyio.to_thread.run_sync(made, abandon_on_cancel=True)
        except (ReaderCrashed, ReaderFailed, InvalidPreviews) as error:
            logger.warning("photo_reduction_failed error_class=%s", type(error).__name__)
            raise ReadError("unreadable") from None

    async def _read(self, path: Path, media_type: MediaType, strip_annotations: bool) -> ReadNow:
        try:
            parsed = await anyio.to_thread.run_sync(
                partial(
                    self._reader.read,
                    path,
                    media_type,
                    self._limits,
                    strip_annotations=strip_annotations,
                ),
                abandon_on_cancel=True,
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
