"""Create a Google Doc or a Google Sheet from a result (spec 022, plan P5, ADR-0018; FR-4, FR-23,
FR-24).

`GoogleExport` does two things, with the access token of the person's authorization to send
(`drive.file`: only the files Forge creates): it uploads an HTML written by Forge and has Drive
convert it into a Doc (`files.create`, multipart), or creates a Sheet with its tabs and values
(`spreadsheets.create`). It never reads, changes, deletes nor shares a file, and never chooses a
folder. Each call is sent ONCE: no retry, whatever happens (Q8), since a second try after a cut
could create a second file.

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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Final, Literal

import httpx

from app.drive.client import categorize, is_drive_id
from app.drive.log import DriveErrorCategory, DriveOperation, log_event
from app.drive.transport import HostNotAllowed

UPLOAD_URL: Final = "https://www.googleapis.com/upload/drive/v3/files"
SHEETS_URL: Final = "https://sheets.googleapis.com/v4/spreadsheets"
DOCUMENT_TYPE: Final = "application/vnd.google-apps.document"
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


def _document_link(payload: Any) -> str | None:
    file_id = payload.get("id") if isinstance(payload, dict) else None
    if not is_drive_id(file_id):
        return None
    return checked_link(f"https://{DOCS_HOST}/document/d/{file_id}/edit")


def _spreadsheet_link(payload: Any) -> str | None:
    if not isinstance(payload, dict) or not is_drive_id(payload.get("spreadsheetId")):
        return None
    return checked_link(payload.get("spreadsheetUrl"))


def _multipart(title: str, html: str) -> tuple[bytes, str]:
    """The body of a multipart upload: the metadata (title, conversion to a Doc), then the HTML.
    The boundary is drawn at random, again if the content happened to hold it."""
    metadata = json.dumps({"name": title, "mimeType": DOCUMENT_TYPE}, ensure_ascii=False)
    while True:
        boundary = f"forge-{secrets.token_hex(16)}"
        if boundary not in html and boundary not in metadata:
            break
    body = (
        f"--{boundary}\r\n"
        "Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{metadata}\r\n"
        f"--{boundary}\r\n"
        "Content-Type: text/html; charset=UTF-8\r\n\r\n"
        f"{html}\r\n"
        f"--{boundary}--\r\n"
    )
    return body.encode("utf-8"), f"multipart/related; boundary={boundary}"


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
        body, content_type = _multipart(title, html)
        return await self._create(
            "files.create",
            _document_link,
            lambda: self._http.post(
                UPLOAD_URL,
                params={"uploadType": "multipart", "fields": "id"},
                content=body,
                headers={"Authorization": f"Bearer {token}", "Content-Type": content_type},
                timeout=self._timeout,
            ),
        )

    async def create_spreadsheet(
        self, token: str, title: str, sheets: list[dict[str, Any]]
    ) -> Exported:
        """A new Sheet named `title`, with its tabs (`export_content.spreadsheet_of`)."""
        return await self._create(
            "spreadsheets.create",
            _spreadsheet_link,
            lambda: self._http.post(
                SHEETS_URL,
                json={"properties": {"title": title}, "sheets": sheets},
                headers={"Authorization": f"Bearer {token}"},
                timeout=self._timeout,
            ),
        )

    async def _create(
        self,
        operation: DriveOperation,
        link_of: Callable[[Any], str | None],
        send: Callable[[], Awaitable[httpx.Response]],
    ) -> Exported:
        try:
            async with asyncio.timeout(self._timeout):
                response = await send()
        except (*_NOT_SENT, HostNotAllowed):  # nothing left: nothing can have been created
            return _failed(operation, "unreachable", "network")
        except (httpx.TimeoutException, TimeoutError):  # the request left: the file may exist
            return _failed(operation, "uncertain", "timeout")
        except httpx.TransportError:  # cut while it was sent or answered
            return _failed(operation, "uncertain", "network")
        except httpx.HTTPError:  # an answer that cannot be read (`DecodingError`, ...)
            return _failed(operation, "uncertain", "unexpected")
        status = response.status_code
        if 200 <= status <= 299:
            try:
                url = link_of(response.json())
            except ValueError:
                url = None
            if url is None:
                return _failed(operation, "uncertain", "unexpected", status)
            return Exported("created", url)
        try:
            payload: Any = response.json()
        except ValueError:
            payload = None
        if 400 <= status <= 499:
            _failed(operation, "refused", categorize(status, payload), status)
            return Exported("refused", token_refused=status == 401)
        if 500 <= status <= 599:  # Google got the request: the file may have been created
            return _failed(operation, "uncertain", "unavailable", status)
        return _failed(operation, "uncertain", "unexpected", status)


def _failed(
    operation: DriveOperation,
    outcome: ExportOutcome,
    category: DriveErrorCategory,
    http_status: int | None = None,
) -> Exported:
    log_event(
        "google_error",
        level=logging.WARNING,
        operation=operation,
        category=category,
        http_status=http_status,
    )
    return Exported(outcome)
