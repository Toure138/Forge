"""Drive API v3 client and classification of Google's answers (spec 006, plan P1, P12, U4;
FR-39, FR-44).

`DriveClient` reads Drive with ONE person's access token: `files.get`, `files.list` by parent,
`files.get?alt=media`, `files.export`, `changes.getStartPageToken`, `changes.list`,
`permissions.list` and `drives.list` (the folder picker). It never writes (only GET requests), and
a request carries nothing but Drive identifiers, the fields asked for, page tokens and the bearer
token: never a name, a path or an email. Every identifier is checked against `DriveId` BEFORE it
enters a URL or a `q=` (`InvalidDriveId`); `root` (« My Drive ») is the one alias `get_file`
accepts.

Answers are untrusted: a body that is not the expected JSON, or that lacks a field, is the
category `unexpected`. Failures of Google are closed categories (`DriveErrorCategory`): `quota`
(429, 403 of `_QUOTA_REASONS`), `unavailable` (5xx, any other 403 that is not a refusal: a setting
of Google or of an administrator, an unknown reason, none), `timeout`, `network` (a refused host
included), `denied` (401, 403 of `_NO_ACCESS_REASONS`), `not_found` (404), `unexpected` (anything
else). A 403 is thus a loss of access only for a closed list of reasons (T078): anything else
leaves the file out of an answer, but deletes, suspends and remembers nothing. They are logged on
`forge.drive` (`google_error`: operation, category, HTTP status) without any identifier of a file,
token or text of the answer.

`classify_access` is the live check's rule (P12): only a frank yes (200, the same `id`,
`trashed` false) allows; 403, 404 and the trash deny; 401 says nothing of the file but that the
token no longer works (`token_refused`: the caller renews it once); everything else is an error.
Nothing but `allowed` ever keeps a passage.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, BinaryIO, Final, Literal
from uuid import UUID

import httpx

from app.db.tables import DRIVE_ID_PATTERN
from app.drive.log import DriveErrorCategory, DriveOperation, log_event

DRIVE_API: Final = "https://www.googleapis.com/drive/v3"
MY_DRIVE_ROOT: Final = "root"  # `files.get("root")`: the root of the caller's « My Drive »

# The export formats of the native files the platform indexes (U5).
DOCX_EXPORT: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX_EXPORT: Final = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX_EXPORT: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORT_TYPES: Final = frozenset({DOCX_EXPORT, PPTX_EXPORT, XLSX_EXPORT})

# The fields of a file the platform reads (sync, mount, live check).
FILE_FIELDS: Final = (
    "id,name,mimeType,parents,trashed,driveId,size,md5Checksum,modifiedTime,version,"
    "shortcutDetails(targetId,targetMimeType),permissions(type,emailAddress,domain,role)"
)
# Of a file that a person may choose (spec 053): never who else reads it.
PICKED_FIELDS: Final = (
    "id,name,mimeType,trashed,size,md5Checksum,modifiedTime,shortcutDetails(targetId)"
)
ACCESS_FIELDS: Final = "id,trashed"
FOLDER_TYPE: Final = "application/vnd.google-apps.folder"
FOLDER_FIELDS: Final = "id,mimeType,trashed,driveId"
PERMISSION_FIELDS: Final = "nextPageToken,permissions(type,emailAddress,domain,role)"
CHANGE_FIELDS: Final = (
    f"nextPageToken,newStartPageToken,changes(fileId,removed,driveId,time,file({FILE_FIELDS}))"
)
MAX_PAGE_SIZE: Final = 1_000
PERMISSION_PAGE_SIZE: Final = 100
SHARED_DRIVE_PAGE_SIZE: Final = 100  # the maximum of `drives.list`
# The folder picker: pages read for one list, whatever Google answers (a page may be short).
MAX_PICKER_PAGES: Final = 10
_REQUIRED_FILE_KEYS: Final = ("id", "name", "mimeType")
# The reasons of a 403 (T078). A quota of the application, of the person or of a day.
_QUOTA_REASONS: Final = frozenset(
    {
        "rateLimitExceeded",
        "userRateLimitExceeded",
        "dailyLimitExceeded",
        "dailyLimitExceededUnreg",
        "quotaExceeded",
        "sharingRateLimitExceeded",
    }
)
# This person may not open this file: the only reasons of a loss of access.
_NO_ACCESS_REASONS: Final = frozenset(
    {"insufficientFilePermissions", "appNotAuthorizedToFile", "insufficientPermissions"}
)
# The Drive API is switched off for everybody: never the matter of one content.
_SETTING_REASONS: Final = frozenset({"accessNotConfigured", "domainPolicy"})
_DRIVE_ID: Final = re.compile(DRIVE_ID_PATTERN)
_LOGGED_CATEGORIES: Final = frozenset({"quota", "unavailable", "timeout", "network", "unexpected"})

AccessDecision = Literal["allowed", "denied", "error", "token_refused"]


class InvalidDriveId(ValueError):
    """A value that does not have the form of a Drive identifier: refused before any request.
    Its message never repeats the value."""

    def __init__(self) -> None:
        super().__init__("not a Drive identifier")


class DriveError(Exception):
    """A call to Google without a usable answer: the operation, a closed category and the HTTP
    status (None for a network failure or a timeout). The message names nothing else."""

    def __init__(
        self,
        operation: DriveOperation,
        category: DriveErrorCategory,
        http_status: int | None = None,
        *,
        reason: str | None = None,
    ) -> None:
        super().__init__(f"{operation}: {category}")
        self.operation: DriveOperation = operation
        self.category: DriveErrorCategory = category
        self.http_status = http_status
        self.reason = reason  # Google's error reason, for decisions only (never logged)


class ExportRefused(DriveError):
    """Google answered an export with a refusal (not a failure): « export impossible »
    (FR-32), never retried."""


class PageTokenRefused(DriveError):
    """`changes.list` refused the page token (400, 410): the mount must be reconciled."""


@dataclass(frozen=True)
class FilePage:
    """One page of `files.list`: the files (untrusted dictionaries) and the next page token."""

    files: list[dict[str, Any]]
    next_page_token: str | None


@dataclass(frozen=True)
class ChangesPage:
    """One page of `changes.list`; the last page has `new_start_page_token`."""

    changes: list[dict[str, Any]]
    next_page_token: str | None
    new_start_page_token: str | None


def is_drive_id(value: object) -> bool:
    return isinstance(value, str) and _DRIVE_ID.fullmatch(value) is not None


def _checked_id(value: str) -> str:
    if not is_drive_id(value):
        raise InvalidDriveId()
    return value


def _quoted(value: str) -> str:
    """`value` inside the quotes of a `q=`: it never closes them."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _error_reason(payload: Any) -> str | None:
    """The first `errors[].reason` of a Drive error body, if any."""
    if not isinstance(payload, Mapping):
        return None
    error = payload.get("error")
    errors = error.get("errors") if isinstance(error, Mapping) else None
    if isinstance(errors, list) and errors and isinstance(errors[0], Mapping):
        reason = errors[0].get("reason")
        return reason if isinstance(reason, str) else None
    return None


def categorize(status: int, payload: Any = None, *, content: bool = False) -> DriveErrorCategory:
    """The closed category of a non-200 answer of Google. `content`: the answer to a download or an
    export, which Google also refuses for the file itself (too large, not exportable, download
    forbidden by its owner) with many reasons: a refusal, but for a quota or a setting."""
    if status == 429:
        return "quota"
    if status == 403:
        reason = _error_reason(payload)
        if reason in _QUOTA_REASONS:
            return "quota"
        if reason in _NO_ACCESS_REASONS or (content and reason not in _SETTING_REASONS):
            return "denied"
        return "unavailable"
    if 500 <= status <= 599:
        return "unavailable"
    if status == 404:
        return "not_found"
    if status == 401:
        return "denied"
    return "unexpected"


def classify_access(file_id: str, status: int, payload: Any) -> AccessDecision:
    """The live check of one file (P12, pure): `allowed` only for 200 with the same `id` and
    `trashed` false; `denied` for a frank refusal (403 of the closed list), 404 and the trash;
    `token_refused` for 401; `error` for anything else (other status, unexpected JSON, missing or
    ill-typed field)."""
    if status == 200:
        if not isinstance(payload, Mapping):
            return "error"
        trashed = payload.get("trashed")
        if payload.get("id") != file_id or not isinstance(trashed, bool):
            return "error"
        return "denied" if trashed else "allowed"
    if status == 401:
        return "token_refused"
    if status == 404 or (status == 403 and categorize(status, payload) == "denied"):
        return "denied"
    return "error"


def is_refusal(error: DriveError) -> bool:
    """Whether Google answered that this person cannot see the file (404, or 403 of the closed
    list; for a content, that Google does not give it), as opposed to a failure."""
    return error.category == "not_found" or (
        error.category == "denied" and error.http_status == 403
    )


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:  # not JSON (json.JSONDecodeError and UnicodeDecodeError included)
        return None


class DriveClient:
    """Drive v3 with one person's access token. `http` is an `httpx.AsyncClient` built on
    `GoogleOnlyTransport`; `timeout` bounds each call (`DRIVE_REQUEST_TIMEOUT_SECONDS`); the
    Forge identifiers only label the log records."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        access_token: str,
        *,
        timeout: float,
        organization_id: UUID | None = None,
        user_id: UUID | None = None,
        mount_id: UUID | None = None,
    ) -> None:
        self._http = http
        self.access_token = access_token  # to drop this very token if Drive refuses it
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._timeout = httpx.Timeout(timeout)
        self._organization_id = organization_id
        self.user_id = user_id
        self._mount_id = mount_id

    def __repr__(self) -> str:
        return "DriveClient(access_token=[redacted])"

    # --- plumbing ---

    def _fail(
        self,
        operation: DriveOperation,
        category: DriveErrorCategory,
        http_status: int | None = None,
        *,
        reason: str | None = None,
        error: type[DriveError] = DriveError,
    ) -> DriveError:
        if category in _LOGGED_CATEGORIES:
            log_event(
                "google_error",
                level=logging.WARNING,
                operation=operation,
                category=category,
                http_status=http_status,
                organization_id=self._organization_id,
                user_id=self.user_id,
                mount_id=self._mount_id,
            )
        return error(operation, category, http_status, reason=reason)

    async def _get(
        self, operation: DriveOperation, path: str, params: Mapping[str, str]
    ) -> httpx.Response:
        try:
            return await self._http.get(
                f"{DRIVE_API}{path}", params=params, headers=self._headers, timeout=self._timeout
            )
        except httpx.TimeoutException:
            raise self._fail(operation, "timeout") from None
        except httpx.TransportError:  # network, refused host (`HostNotAllowed`)
            raise self._fail(operation, "network") from None

    async def _get_json(
        self, operation: DriveOperation, path: str, params: Mapping[str, str]
    ) -> dict[str, Any]:
        response = await self._get(operation, path, params)
        payload = _json(response)
        if response.status_code != 200:
            status = response.status_code
            raise self._fail(
                operation, categorize(status, payload), status, reason=_error_reason(payload)
            )
        if not isinstance(payload, dict):
            raise self._fail(operation, "unexpected", 200)
        return payload

    def _expect_files(self, operation: DriveOperation, files: Any) -> list[dict[str, Any]]:
        if not isinstance(files, list) or not all(
            isinstance(f, dict) and all(k in f for k in _REQUIRED_FILE_KEYS) for f in files
        ):
            raise self._fail(operation, "unexpected", 200)
        return files

    def _expect_token(self, operation: DriveOperation, value: Any) -> str | None:
        if value is None or isinstance(value, str):
            return value
        raise self._fail(operation, "unexpected", 200)

    # --- files ---

    async def get_file(self, file_id: str, *, fields: str = FILE_FIELDS) -> dict[str, Any]:
        """`files.get` (shared drives included). `file_id` may be `root`."""
        if file_id != MY_DRIVE_ROOT:
            _checked_id(file_id)
        params = {"fields": fields, "supportsAllDrives": "true"}
        body = await self._get_json("files.get", f"/files/{file_id}", params)
        if fields == FILE_FIELDS and not all(k in body for k in (*_REQUIRED_FILE_KEYS, "trashed")):
            raise self._fail("files.get", "unexpected", 200)
        return body

    async def check_access(self, file_id: str) -> AccessDecision:
        """The live check of one file with this token (P12): never raises for Google's answer."""
        _checked_id(file_id)
        params = {"fields": ACCESS_FIELDS, "supportsAllDrives": "true"}
        try:
            response = await self._get("files.get", f"/files/{file_id}", params)
        except DriveError:
            return "error"
        payload = _json(response)
        decision = classify_access(file_id, response.status_code, payload)
        if decision == "error":
            status = response.status_code
            category = categorize(status, payload) if status != 200 else "unexpected"
            self._fail("files.get", category, status)
        return decision

    async def check_token(self) -> AccessDecision:
        """Whether Drive still accepts this token, asked on the caller's own « My Drive »: nothing
        of any file. Never raises for Google's answer."""
        try:
            await self.get_file(MY_DRIVE_ROOT, fields="id")
        except DriveError as error:
            return "token_refused" if error.http_status == 401 else "error"
        return "allowed"

    async def list_children(
        self,
        folder_id: str,
        *,
        page_token: str | None = None,
        page_size: int = MAX_PAGE_SIZE,
        drive_id: str | None = None,
    ) -> FilePage:
        """One page of the files of a folder that are not in the trash (`files.list`)."""
        _checked_id(folder_id)
        params = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": f"nextPageToken,files({FILE_FIELDS})",
            "pageSize": str(page_size),
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if drive_id is not None:
            params |= {"corpora": "drive", "driveId": _checked_id(drive_id)}
        if page_token is not None:
            params["pageToken"] = page_token
        body = await self._get_json("files.list", "/files", params)
        files = self._expect_files("files.list", body.get("files"))
        return FilePage(files, self._expect_token("files.list", body.get("nextPageToken")))

    async def list_folders(
        self,
        parent_id: str | None,
        *,
        limit: int,
        drive_id: str | None = None,
        page_size: int = MAX_PAGE_SIZE,
    ) -> list[dict[str, Any]]:
        """The folders inside `parent_id`, or shared with the caller (`parent_id=None`), not in
        the trash: `id` and `name` only, at most `limit`."""
        if parent_id is None:
            place = "sharedWithMe = true"
        else:
            place = f"'{_checked_id(parent_id)}' in parents"
        params = {
            "q": f"{place} and mimeType = '{FOLDER_TYPE}' and trashed = false",
            "fields": "nextPageToken,files(id,name,mimeType)",
            "pageSize": str(page_size),
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if drive_id is not None:
            params |= {"corpora": "drive", "driveId": _checked_id(drive_id)}
        found: list[dict[str, Any]] = []
        for _ in range(MAX_PICKER_PAGES):
            body = await self._get_json("files.list", "/files", params)
            found += self._expect_files("files.list", body.get("files"))
            page_token = self._expect_token("files.list", body.get("nextPageToken"))
            if page_token is None or len(found) >= limit:
                break
            params["pageToken"] = page_token
        return found[:limit]

    async def list_files(
        self,
        *,
        parent_id: str | None = None,
        shared: bool = False,
        name: str | None = None,
        limit: int,
        drive_id: str | None = None,
    ) -> FilePage:
        """What a person chooses a file from (spec 053), at most `limit`, not in the trash: inside
        `parent_id`, `shared` with them, whose `name` has words that begin so, or else their recent
        files. One question to Google; a next page token only says that there is more."""
        clauses = ["trashed = false"]
        order = "folder,name_natural"
        if parent_id is not None:
            clauses.append(f"'{_checked_id(parent_id)}' in parents")
        elif shared:
            clauses.append("sharedWithMe = true")
        elif name is not None:
            clauses.append(f"name contains '{_quoted(name)}'")
        else:
            clauses.append(f"mimeType != '{FOLDER_TYPE}'")
            order = "recency desc"
        params = {
            "q": " and ".join(clauses),
            "fields": f"nextPageToken,files({PICKED_FIELDS})",
            "pageSize": str(limit),
            "orderBy": order,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if drive_id is not None:
            params |= {"corpora": "drive", "driveId": _checked_id(drive_id)}
        body = await self._get_json("files.list", "/files", params)
        files = self._expect_files("files.list", body.get("files"))
        return FilePage(files[:limit], self._expect_token("files.list", body.get("nextPageToken")))

    async def list_shared_drives(self, *, limit: int) -> list[dict[str, Any]]:
        """The shared drives the caller belongs to: `id` and `name`, at most `limit`."""
        params = {
            "fields": "nextPageToken,drives(id,name)",
            "pageSize": str(SHARED_DRIVE_PAGE_SIZE),
        }
        found: list[dict[str, Any]] = []
        for _ in range(MAX_PICKER_PAGES):
            body = await self._get_json("drives.list", "/drives", params)
            drives = body.get("drives")
            if not isinstance(drives, list) or not all(
                isinstance(d, dict) and "id" in d and "name" in d for d in drives
            ):
                raise self._fail("drives.list", "unexpected", 200)
            found += drives
            page_token = self._expect_token("drives.list", body.get("nextPageToken"))
            if page_token is None or len(found) >= limit:
                break
            params["pageToken"] = page_token
        return found[:limit]

    async def list_permissions(
        self, file_id: str, *, page_size: int = PERMISSION_PAGE_SIZE
    ) -> list[dict[str, Any]]:
        """Every share of a file (`permissions.list`, all pages)."""
        _checked_id(file_id)
        found: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            params = {
                "fields": PERMISSION_FIELDS,
                "pageSize": str(page_size),
                "supportsAllDrives": "true",
            }
            if page_token is not None:
                params["pageToken"] = page_token
            body = await self._get_json("permissions.list", f"/files/{file_id}/permissions", params)
            permissions = body.get("permissions")
            if not isinstance(permissions, list) or not all(
                isinstance(p, dict) and isinstance(p.get("type"), str) for p in permissions
            ):
                raise self._fail("permissions.list", "unexpected", 200)
            found += permissions
            page_token = self._expect_token("permissions.list", body.get("nextPageToken"))
            if page_token is None:
                return found

    # --- contents ---

    async def _stream(
        self,
        operation: DriveOperation,
        path: str,
        params: Mapping[str, str],
        sink: BinaryIO,
        max_bytes: int,
    ) -> int:
        """Write the body into `sink`, at most `max_bytes + 1` bytes (one more than the limit
        tells the caller the content is too large, without reading the rest)."""
        written = 0
        try:
            async with self._http.stream(
                "GET",
                f"{DRIVE_API}{path}",
                params=params,
                headers=self._headers,
                timeout=self._timeout,
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    payload = _json(response)
                    status = response.status_code
                    category = categorize(status, payload, content=True)
                    refused = operation == "files.export" and category in (
                        "denied",
                        "not_found",
                        "unexpected",
                    )
                    raise self._fail(
                        operation,
                        category,
                        status,
                        reason=_error_reason(payload),
                        error=ExportRefused if refused and status != 401 else DriveError,
                    )
                async for chunk in response.aiter_bytes():
                    room = max_bytes + 1 - written
                    sink.write(chunk[:room])
                    written += min(len(chunk), room)
                    if written > max_bytes:
                        break
        except httpx.TimeoutException:
            raise self._fail(operation, "timeout") from None
        except httpx.TransportError:
            raise self._fail(operation, "network") from None
        return written

    async def download(self, file_id: str, sink: BinaryIO, *, max_bytes: int) -> int:
        """The content of an ordinary file (`alt=media`) into `sink`; returns the bytes written,
        at most `max_bytes + 1`."""
        _checked_id(file_id)
        params = {"alt": "media", "supportsAllDrives": "true"}
        return await self._stream("files.media", f"/files/{file_id}", params, sink, max_bytes)

    async def export(self, file_id: str, mime_type: str, sink: BinaryIO, *, max_bytes: int) -> int:
        """The export of a native file (`files.export`) into `sink`, at most `max_bytes + 1`
        bytes. A refusal of Google is `ExportRefused`; a failure is `DriveError`."""
        _checked_id(file_id)
        if mime_type not in EXPORT_TYPES:
            raise ValueError("not an export type of the platform")
        params = {"mimeType": mime_type}
        return await self._stream(
            "files.export", f"/files/{file_id}/export", params, sink, max_bytes
        )

    # --- changes ---

    async def start_page_token(self, *, drive_id: str | None = None) -> str:
        """The current page token of the change log (of a shared drive with `drive_id`)."""
        params = {"supportsAllDrives": "true"}
        if drive_id is not None:
            params["driveId"] = _checked_id(drive_id)
        body = await self._get_json("changes.getStartPageToken", "/changes/startPageToken", params)
        token = body.get("startPageToken")
        if not isinstance(token, str) or not token:
            raise self._fail("changes.getStartPageToken", "unexpected", 200)
        return token

    async def list_changes(
        self, page_token: str, *, drive_id: str | None = None, page_size: int = MAX_PAGE_SIZE
    ) -> ChangesPage:
        """One page of the change log from `page_token` (`removed` changes included). A refused
        token (400, 410) is `PageTokenRefused`."""
        params = {
            "pageToken": page_token,
            "pageSize": str(page_size),
            "includeRemoved": "true",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
            "fields": CHANGE_FIELDS,
        }
        if drive_id is not None:
            params["driveId"] = _checked_id(drive_id)
        response = await self._get("changes.list", "/changes", params)
        payload = _json(response)
        status = response.status_code
        if status in (400, 410):
            raise self._fail("changes.list", "unexpected", status, error=PageTokenRefused)
        if status != 200:
            raise self._fail(
                "changes.list", categorize(status, payload), status, reason=_error_reason(payload)
            )
        if not isinstance(payload, dict):
            raise self._fail("changes.list", "unexpected", 200)
        changes = payload.get("changes")
        if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
            raise self._fail("changes.list", "unexpected", 200)
        # A change of a shared drive itself (its name, its members) concerns no file.
        changes = [c for c in changes if "fileId" in c or not isinstance(c.get("driveId"), str)]
        if not all(isinstance(c.get("fileId"), str) for c in changes):
            raise self._fail("changes.list", "unexpected", 200)
        next_token = self._expect_token("changes.list", payload.get("nextPageToken"))
        new_start = self._expect_token("changes.list", payload.get("newStartPageToken"))
        if (next_token is None) == (new_start is None):
            raise self._fail("changes.list", "unexpected", 200)
        return ChangesPage(changes, next_token, new_start)
