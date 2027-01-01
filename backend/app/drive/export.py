"""Create a Google Doc or a Google Sheet from a result (spec 022, plan P5, ADR-0018; FR-4, FR-23,
FR-24).

`GoogleExport` does two things, with the access token of the person's authorization to send
(`drive.file`: only the files Forge creates): it uploads a file written by Forge and has Drive
convert it (`files.create`, multipart), an HTML into a Doc or an Excel file into a Sheet. The Sheets
API is never used: an installation would have to turn it on apart (ADR-0045). It never reads,
changes, deletes nor shares a file, and never chooses a folder. Each call is sent ONCE: no retry,
whatever happens (Q8), since a second try after a cut could create a second file.

The outcome is closed (`ExportOutcome`): `created` with the link to open the file; `refused` (a 4xx
answer; 401 says the authorization must be given again, `token_refused`); `unreachable` (nothing
was sent: connection impossible, host refused by `GoogleOnlyTransport`); `uncertain` (the request
left and no usable answer came back: a 5xx answer, which may follow a creation, a time out, a cut,
an answer that cannot be read or that does not give a valid link). The link is built from
Google's answer and checked: https, host `docs.google.com`, nothing else.

Nothing of the title, the content, the file's identifier or link, nor the token is ever logged
or put in an exception: a failure logs the closed event `google_error` with the operation, a
category and the HTTP status only.
"""

import asyncio
import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final, Literal

import httpx

from app.drive.client import categorize, is_drive_id
from app.drive.log import DriveErrorCategory, log_event
from app.drive.transport import HostNotAllowed

UPLOAD_URL: Final = "https://www.googleapis.com/upload/drive/v3/files"
DOCUMENT_TYPE: Final = "application/vnd.google-apps.document"
SPREADSHEET_TYPE: Final = "application/vnd.google-apps.spreadsheet"
HTML_TYPE: Final = "text/html; charset=UTF-8"
XLSX_TYPE: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCS_HOST: Final = "docs.google.com"
# The whole call, the answer included (spec 022, « Durée »).
EXPORT_TIMEOUT_SECONDS: Final = 20.0

# Mirror of `schemas.result_exports.ResultExportOutcome` and `tables.RESULT_EXPORT_OUTCOME_VALUES`.
ExportOutcome = Literal["created", "refused", "unreachable", "uncertain"]

# The failures raised before anything of the request could reach Google.
_NOT_SENT: Final = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


@dataclass(frozen=True)
class Exported:
    """What became of one sending. `url`: the file's link, for `created` only (never logged)."""

    outcome: ExportOutcome
    url: str | None = field(default=None, repr=False)
    token_refused: bool = False  # 401: the authorization to send must be given again


def checked_link(url: object) -> str | None:
    """`url` if it opens a file at Google Docs: https, host `docs.google.com`, default port."""
    if not isinstance(url, str) or any(c.isspace() for c in url):
        return None
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        return None
    if parsed.scheme != "https" or parsed.host != DOCS_HOST or parsed.port is not None:
        return None
    if parsed.userinfo:
        return None
    return url


def _link(payload: Any, kind: Literal["document", "spreadsheets"]) -> str | None:
    file_id = payload.get("id") if isinstance(payload, dict) else None
    if not is_drive_id(file_id):
        return None
    return checked_link(f"https://{DOCS_HOST}/{kind}/d/{file_id}/edit")


def _multipart(title: str, converted_to: str, content: bytes, media_type: str) -> tuple[bytes, str]:
    """The body of a multipart upload: the metadata (title, conversion), then the file. The
    boundary is drawn at random, again if the content happened to hold it."""
    metadata = json.dumps({"name": title, "mimeType": converted_to}, ensure_ascii=False).encode()
    while True:
        boundary = f"forge-{secrets.token_hex(16)}"
        if boundary.encode() not in content and boundary.encode() not in metadata:
            break
    line = f"--{boundary}".encode()
    body = b"\r\n".join(
        [
            line,
            b"Content-Type: application/json; charset=UTF-8",
            b"",
            metadata,
            line,
            f"Content-Type: {media_type}".encode(),
            b"",
            content,
            line + b"--",
            b"",
        ]
    )
    return body, f"multipart/related; boundary={boundary}"


class GoogleExport:
    """The creations of the sending of a result. `http` is an `httpx.AsyncClient` on
    `GoogleOnlyTransport` (the Drive connector's)."""

    def __init__(
        self, http: httpx.AsyncClient, *, timeout_seconds: float = EXPORT_TIMEOUT_SECONDS
    ) -> None:
        self._http = http
        self._timeout = timeout_seconds

    async def aclose(self) -> None:
        await self._http.aclose()

    async def create_document(self, token: str, title: str, html: str) -> Exported:
        """A new Doc named `title`, converted by Drive from `html` (written by Forge)."""
        body, content_type = _multipart(title, DOCUMENT_TYPE, html.encode(), HTML_TYPE)
        return await self._create(token, body, content_type, lambda found: _link(found, "document"))

    async def create_spreadsheet(self, token: str, title: str, workbook: bytes) -> Exported:
        """A new Sheet named `title`, converted by Drive from `workbook`, an Excel file written by
        Forge (`services.spreadsheet_file`)."""
        body, content_type = _multipart(title, SPREADSHEET_TYPE, workbook, XLSX_TYPE)
        return await self._create(
            token, body, content_type, lambda found: _link(found, "spreadsheets")
        )

    async def _create(
        self, token: str, body: bytes, content_type: str, link_of: Callable[[Any], str | None]
    ) -> Exported:
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._http.post(
                    UPLOAD_URL,
                    params={"uploadType": "multipart", "fields": "id"},
                    content=body,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": content_type},
                    timeout=self._timeout,
                )
        except (*_NOT_SENT, HostNotAllowed):  # nothing left: nothing can have been created
            return _failed("unreachable", "network")
        except (httpx.TimeoutException, TimeoutError):  # the request left: the file may exist
            return _failed("uncertain", "timeout")
        except httpx.TransportError:  # cut while it was sent or answered
            return _failed("uncertain", "network")
        except httpx.HTTPError:  # an answer that cannot be read (`DecodingError`, ...)
            return _failed("uncertain", "unexpected")
        status = response.status_code
        if 200 <= status <= 299:
            try:
                url = link_of(response.json())
            except ValueError:
                url = None
            if url is None:
                return _failed("uncertain", "unexpected", status)
            return Exported("created", url)
        try:
            payload: Any = response.json()
        except ValueError:
            payload = None
        if 400 <= status <= 499:
            _failed("refused", categorize(status, payload), status)
            return Exported("refused", token_refused=status == 401)
        if 500 <= status <= 599:  # Google got the request: the file may have been created
            return _failed("uncertain", "unavailable", status)
        return _failed("uncertain", "unexpected", status)


def _failed(
    outcome: ExportOutcome,
    category: DriveErrorCategory,
    http_status: int | None = None,
) -> Exported:
    log_event(
        "google_error",
        level=logging.WARNING,
        operation="files.create",
        category=category,
        http_status=http_status,
    )
    return Exported(outcome)
