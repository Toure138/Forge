"""A file of the person's own Drive, taken into a discussion (spec 053, ADR-0042).

Everything is read with the person's own token. What they took stays under their Drive rights:
`require_open` asks Google again before any reading of it, with the cache of the live checks. A
frank no removes the copy; a doubt reads nothing and removes nothing. No name, identifier of Drive
nor searched word reaches a log.
"""

import io
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from app.auth.dependencies import Principal
from app.core.authz import OrgContext
from app.core.errors import ApiError
from app.db.context import organization_transaction
from app.drive.client import DriveClient, DriveError, ExportRefused, is_drive_id, is_refusal
from app.ingestion.drive_mirror import NATIVE_EXPORTS, Entry, read_entry
from app.schemas.drive import (
    MAX_FILES,
    DriveFileLocation,
    DriveFileProblem,
    DriveFiles,
    DriveFileView,
    DriveOrigin,
)
from app.services import attachments, documents, storage
from app.services.drive_access import FileAccess, LiveChecks, NoReader, Reader
from app.services.drive_connections import (
    Connection,
    DriveConnections,
    drive_not_connected,
    drive_reconnect_required,
    drive_unavailable,
    drive_unreachable,
    folders_shown,
    open_folder,
)
from app.services.file_checks import FileCheckError, check_file_name, media_type_for
from app.services.storage import OriginalStore

MAX_NAME: Final = 150
_BLOCK: Final = 1 << 16


def file_not_found() -> ApiError:
    """Unknown, not accessible, in the trash, or not a file: one answer."""
    return ApiError(404, "drive_file_not_found", "File not found or not accessible.")


def file_removed() -> ApiError:
    return ApiError(409, "drive_file_removed", "Drive no longer opens this file for you.")


def _not_permitted() -> ApiError:
    return ApiError(403, "drive_not_permitted", "Your role does not read Drive.")


def _refusal(reason: NoReader) -> ApiError:
    match reason:
        case "not_connected":
            return drive_not_connected()
        case "reconnect_required":
            return drive_reconnect_required()
        case "unavailable":
            return drive_unavailable()
        case "unreachable":
            return drive_unreachable()
        case "not_permitted":
            return _not_permitted()


# --- to choose ---


async def browse(
    drive: DriveConnections,
    principal: Principal,
    connection: Connection | None,
    location: DriveFileLocation,
    *,
    folder_id: str | None,
    name: str | None,
    max_file_bytes: int,
) -> DriveFiles:
    """The folders and the files of a place of the person's Drive. A shortcut is not listed."""
    if location == "shared_drives":
        folders = await drive.list_folders(principal, connection, "shared_drives", None)
        return DriveFiles(folders=folders, files=[], more=False)

    async def use(client: DriveClient) -> DriveFiles:
        parent = drive_id = None
        if location == "my_drive":
            parent = (await client.get_file("root", fields="id")).get("id")
            if not is_drive_id(parent):
                raise DriveError("files.get", "unexpected", 200)
        elif location == "folder":
            if folder_id is None:
                raise ValueError("the location « folder » needs an identifier")
            found = (await open_folder(client, folder_id)).get("driveId")
            parent, drive_id = folder_id, found if is_drive_id(found) else None
        page = await client.list_files(
            parent_id=parent,
            shared=location == "shared_with_me",
            name=name if location == "search" else None,
            limit=MAX_FILES,
            drive_id=drive_id,
        )
        return _shown(page.files, more=page.next_page_token is not None, limit=max_file_bytes)

    return await drive.answer(principal, connection, use)


def _shown(files: Sequence[dict[str, Any]], *, more: bool, limit: int) -> DriveFiles:
    entries = [
        (entry, file)
        for file in files
        if (entry := read_entry(file, max_file_bytes=limit)) is not None
    ]
    return DriveFiles(
        folders=folders_shown(
            [{"id": e.file_id, "name": e.name} for e, _ in entries if e.kind == "folder"]
        ),
        files=[
            DriveFileView(
                id=entry.file_id,
                name=entry.name,
                media_type=entry.media_type,
                size_bytes=entry.size_bytes,
                modified_at=_moment(file.get("modifiedTime")),
                problem=_problem(entry),
            )
            for entry, file in entries
            if entry.kind == "file"
        ],
        more=more,
    )


def _problem(entry: Entry) -> DriveFileProblem | None:
    if entry.skip_reason is None:
        return None
    return "too_large" if entry.skip_reason == "file_too_large" else "format"


def _moment(value: Any) -> datetime | None:
    """A date of Drive (untrusted): None unless it says its time zone."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
        return None if moment is None or moment.tzinfo is None else moment.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


# --- to take ---


@dataclass(frozen=True)
class TakenFile:
    """The content of a file, as Drive gave it. `native`: exported, with the comments of its
    reviewers, which the reading removes (spec 006, FR-34)."""

    file_name: str
    content: bytes
    native: bool
    origin: DriveOrigin

    async def chunks(self) -> AsyncIterator[bytes]:
        for start in range(0, len(self.content), _BLOCK):
            yield self.content[start : start + _BLOCK]


async def take(
    drive: DriveConnections,
    principal: Principal,
    connection: Connection | None,
    file_id: str,
    *,
    max_file_bytes: int,
    now: datetime,
) -> TakenFile:
    """The file, whole or not at all, with the person's own token. No database connection is
    held."""

    async def use(client: DriveClient) -> TakenFile:
        try:
            file = await client.get_file(file_id)
            entry = read_entry(file, max_file_bytes=max_file_bytes)
            if entry is None or entry.kind != "file" or entry.file_id != file_id:
                raise file_not_found()
            if entry.skip_reason == "file_too_large":
                raise documents.file_too_large()
            if entry.media_type is None:
                raise documents.check_error(FileCheckError("unsupported_format"))
            native = NATIVE_EXPORTS.get(file["mimeType"])
            sink = io.BytesIO()
            if native is None:
                size = await client.download(file_id, sink, max_bytes=max_file_bytes)
            else:
                size = await client.export(file_id, native[1], sink, max_bytes=max_file_bytes)
        except ExportRefused:
            raise ApiError(
                422, "drive_export_refused", "Google does not convert this file."
            ) from None
        except DriveError as error:
            if is_refusal(error):
                raise file_not_found() from None
            raise
        if size > max_file_bytes:
            raise documents.file_too_large()
        origin = DriveOrigin(
            file_id=file_id,
            name=entry.name,
            version=entry.version,
            modified_at=_moment(file.get("modifiedTime")),
            taken_at=now,
        )
        name = _file_name(entry.name, entry.media_type)
        return TakenFile(name, sink.getvalue(), native is not None, origin)

    return await drive.answer(principal, connection, use)


def _file_name(name: str, media_type: str) -> str:
    """The name of the file, with the extension of what it is read as. It is untrusted: one that is
    not a safe name is replaced."""
    title = name.replace("/", "-").replace("\\", "-")
    for candidate in (title, f"{title[:MAX_NAME]}.{media_type}"):
        try:
            checked = check_file_name(candidate)
            if media_type_for(checked) == media_type:
                return checked
        except FileCheckError:
            continue
    return f"google-drive.{media_type}"


# --- to read what was taken ---


async def require_open(
    files: FileAccess, ctx: OrgContext, conversation_id: UUID, store: OriginalStore
) -> None:
    """Before anything reads the files of this conversation that its author took from their Drive:
    Google lets them open each one now. The caller holds no database connection."""
    async with organization_transaction(files.engine, ctx.principal, ctx.organization_id) as db:
        held = await attachments.from_drive(db, ctx, conversation_id)
    if not held:
        return
    reader = await files.reader(
        ctx.principal, ctx.organization_id, permitted="drive:connect" in ctx.permissions
    )
    if not isinstance(reader, Reader):
        raise _refusal(reader)
    checks = LiveChecks(files.engine, reader, settings=files.settings, clock=files.clock)
    decided = await checks.check([file_id for _, file_id in held])
    if reader.token.lost is not None:
        raise _refusal(reader.token.lost)
    if refused := checks.refused:
        await remove(
            files, ctx, conversation_id, store, [one for one, file_id in held if file_id in refused]
        )
        raise file_removed()
    if not all(decided.values()):
        raise drive_unreachable()


async def remove(
    files: FileAccess,
    ctx: OrgContext,
    conversation_id: UUID,
    store: OriginalStore,
    attachment_ids: Sequence[UUID],
) -> None:
    async with organization_transaction(files.engine, ctx.principal, ctx.organization_id) as db:
        gone = await attachments.forget(db, ctx, conversation_id, attachment_ids)
    await storage.delete_originals(store, ctx.organization_id, gone)
