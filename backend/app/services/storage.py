"""Storage of the originals (spec 004, FR-19, FR-22, D5, plan P3 and « Dépôt et contrôles »).

An original lives at `ORIGINALS_DIR/<organization_id>/<document_id>`: identifiers only, so no name
chosen by a user ever reaches the disk (no path traversal, no document name in Docling's logs), and
each organization has its own directory. An upload is first streamed to `STAGING_DIR/<random>`,
checked, then renamed atomically into place (same volume: `os.replace` never copies; across volumes
it fails instead of copying). The original's name lives in the database only.

On Windows a file opened by another process (the reading child) can be neither deleted nor renamed:
`delete` tries three times, 200 ms apart, then reports `locked` (the worker's orphan sweep removes
the file later). Time decisions use the instant given by the caller (injected clock), never the
system's.
"""

import contextlib
import logging
import os
import shutil
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import BinaryIO, Final, Literal
from uuid import UUID, uuid4

import anyio

from app.core.config import Settings

DeleteOutcome = Literal["deleted", "missing", "locked"]

# Identifiers only, never a document name: an original that could not be deleted (left to the
# worker's sweep of orphans).
logger = logging.getLogger("forge.storage")

DELETE_ATTEMPTS: Final = 3
DELETE_PAUSE_SECONDS: Final = 0.2
# An upload interrupted by a stop leaves its staging file; older than this, it is purged.
STAGING_MAX_AGE: Final = timedelta(hours=1)
PREVIEWS_PREFIX: Final = "previews-"


class OriginalStore:
    def __init__(
        self, root: Path, staging: Path, *, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self.root = Path(root).resolve()
        self.staging = Path(staging).resolve()
        self._sleep = sleep

    @classmethod
    def from_settings(cls, settings: Settings) -> "OriginalStore":
        return cls(settings.originals_dir, settings.staging_dir)

    def path_for(self, organization_id: UUID, document_id: UUID) -> Path:
        """Where the original of `document_id` lives. Only UUIDs are accepted (`TypeError`
        otherwise): a string, a file name above all, never becomes part of a disk path."""
        if not isinstance(organization_id, UUID) or not isinstance(document_id, UUID):
            raise TypeError("originals are addressed by UUIDs only")
        path = (self.root / str(organization_id) / str(document_id)).resolve()
        if not path.is_relative_to(self.root):  # defense in depth: cannot happen with UUIDs
            raise ValueError("an original path escapes the originals directory")
        return path

    def new_staging_path(self) -> Path:
        """A fresh random path in the staging directory (created if needed); nothing written."""
        self.staging.mkdir(parents=True, exist_ok=True)
        return self.staging / uuid4().hex

    def put_from_staging(
        self, staging_path: Path, organization_id: UUID, document_id: UUID
    ) -> Path:
        """Move a checked upload into place by an atomic rename; returns the original's path."""
        source = Path(staging_path).resolve()
        if source.parent != self.staging:
            raise ValueError("only a file of the staging directory can become an original")
        target = self.path_for(organization_id, document_id)
        if target.exists():  # document ids are fresh: an existing original is a bug
            raise FileExistsError("an original already exists for this document")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)
        return target

    def open(self, organization_id: UUID, document_id: UUID) -> BinaryIO:
        """The original, opened for reading (`FileNotFoundError` if absent). Close it soon: on
        Windows an open file cannot be deleted."""
        return self.path_for(organization_id, document_id).open("rb")

    def exists(self, organization_id: UUID, document_id: UUID) -> bool:
        return self.path_for(organization_id, document_id).is_file()

    def delete(self, organization_id: UUID, document_id: UUID) -> DeleteOutcome:
        """Delete the original. `locked` when it stays in use after three attempts (never raised:
        the database row is already gone, the orphan sweep finishes the job)."""
        path = self.path_for(organization_id, document_id)
        for attempt in range(1, DELETE_ATTEMPTS + 1):
            try:
                path.unlink()
            except FileNotFoundError:
                return "missing"
            except PermissionError:  # Windows: opened by another process (sharing violation)
                if attempt < DELETE_ATTEMPTS:
                    self._sleep(DELETE_PAUSE_SECONDS)
            else:
                return "deleted"
        return "locked"

    def remove_organization(self, organization_id: UUID) -> DeleteOutcome:
        """Delete the directory of an organization that is erased (spec 030), whatever it still
        holds. `locked` when a file of it stays in use: what could go is gone, ask again later."""
        if not isinstance(organization_id, UUID):
            raise TypeError("originals are addressed by UUIDs only")
        path = self.root / str(organization_id)
        for attempt in range(1, DELETE_ATTEMPTS + 1):
            try:
                shutil.rmtree(path)
            except FileNotFoundError:
                return "missing"
            except OSError:  # a file in use, or one written meanwhile
                if attempt < DELETE_ATTEMPTS:
                    self._sleep(DELETE_PAUSE_SECONDS)
            else:
                return "deleted"
        return "locked"

    @contextlib.contextmanager
    def previews_dir(self) -> Iterator[Path]:
        """A directory for the previews being made of one document: never served, gone after."""
        self.staging.mkdir(parents=True, exist_ok=True)
        path = self.staging / f"{PREVIEWS_PREFIX}{uuid4().hex}"
        path.mkdir()
        try:
            yield path
        finally:
            shutil.rmtree(path, ignore_errors=True)

    def purge_staging(self, now: datetime) -> int:
        """Remove the staging files last modified more than an hour before `now` (uploads cut
        short by a stop), and the directories of previews whose worker was stopped (spec 028);
        returns how many were removed. Files in use are left for next time."""
        if now.utcoffset() is None:
            raise ValueError("purge_staging needs a timezone-aware instant")
        threshold = (now - STAGING_MAX_AGE).timestamp()
        removed = 0
        try:
            entries = list(os.scandir(self.staging))
        except FileNotFoundError:
            return 0
        for entry in entries:
            is_file = entry.is_file(follow_symlinks=False)
            if not is_file and not (
                entry.name.startswith(PREVIEWS_PREFIX) and entry.is_dir(follow_symlinks=False)
            ):
                continue
            try:
                if entry.stat(follow_symlinks=False).st_mtime < threshold:
                    if is_file:
                        Path(entry.path).unlink()
                    else:
                        shutil.rmtree(entry.path)
                    removed += 1
            except (FileNotFoundError, PermissionError):
                continue
        return removed


async def delete_originals(
    store: OriginalStore, organization_id: UUID, document_ids: Sequence[UUID]
) -> dict[UUID, DeleteOutcome]:
    """Delete the originals of documents whose rows are ALREADY deleted and committed (plan
    « Suppression réelle »), one by one in a worker thread (`delete` may pause). A file still in
    use is logged (identifiers only) and left to the worker's sweep of orphans: never an error
    for the request, whose deletion is already effective."""
    outcomes: dict[UUID, DeleteOutcome] = {}
    for document_id in document_ids:
        outcome = await anyio.to_thread.run_sync(store.delete, organization_id, document_id)
        if outcome == "locked":
            logger.warning(
                "original_delete_locked organization_id=%s document_id=%s",
                organization_id,
                document_id,
            )
        outcomes[document_id] = outcome
    return outcomes
