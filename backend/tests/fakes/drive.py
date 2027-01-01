"""Fake Drive v3 for tests (spec 006, T015 and T016; FR-68; plan « Outils », U4, U5, U10).

Served through the same `httpx.MockTransport` as the fake Google: `FakeDrive(google).handler`
answers the Drive API (`https://www.googleapis.com/drive/v3/...`) and hands every other request
(sign-in, token, revocation) to `google.handler`. Nothing here opens a socket.

It answers like the Drive API v3 is ASSUMED to answer (U4, U5, U10 of the plan are not verified
online; AC-74 checks them): any doubt of the platform must end in a refusal, never in a leak.

The tree is built by the test: `add_folder`, `add_file` (ordinary: `content`; native: `mime_type`
of `application/vnd.google-apps.*` and `exports`, the bytes of each export format, given by the
test), `add_shortcut`, `add_shared_drive` (its root has the drive's id, U10), `add_computer`
(« Computers »), `my_drive(email)` (the root of « My Drive », `files.get("root")`), `add_group`.
Shares: `share(id, user=|group=|domain=|anyone=True, role=)`, `unshare`. A folder's shares and
its owner apply to its content (inheritance, as in Drive).

Access is decided from the ACCESS TOKEN received (`Authorization: Bearer`), whose account and
scopes come from the fake Google (`FakeGoogle.access_token_info`): no token or an invalid one is
401; a token without a Drive scope is 403. A file the account cannot read answers 404, exactly
like a missing file. `permissions` is absent from a file the caller cannot share, and
`permissions.list` refuses them (U4). An item of a shared drive is found only with
`supportsAllDrives=true` (listed only with `includeItemsFromAllDrives=true`).

Every request is recorded (`requests`: method, path, operation, parameters, account and token,
body, file id); a request that is not a read is a write (`writes`), refused, never applied.

Spec 022 (T011): two writes only are accepted, the creations of the sending of a result, with a
token that holds `drive.file` (or the whole Drive): a Doc converted from an HTML upload, and a Sheet
converted from an Excel file (`POST /upload/drive/v3/files?uploadType=multipart`, operation
`files.create`). The Sheets API answers as where nobody turned it on (ADR-0045). Each creation is
recorded in `created` (kind, account, title, HTML or tabs) and in `requests`, as a write; the file
joins no folder of the tree, which Forge never reads back. `fail(..., operation="files.create")`
simulates a refusal, an outage or a cut.
"""

import email
import email.policy
import hashlib
import io
import json
import re
from collections.abc import AsyncIterator, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal, get_args
from urllib.parse import unquote

import httpx
from openpyxl import load_workbook

from tests.fakes.google import DRIVE_FILE, DRIVE_FULL, DRIVE_READONLY, FakeGoogle

DRIVE_HOST: Final = "www.googleapis.com"
DRIVE_API: Final = f"https://{DRIVE_HOST}/drive/v3"
DRIVE_PATH: Final = "/drive/v3"
READ_SCOPES: Final = frozenset({DRIVE_READONLY, DRIVE_FULL})
# Spec 022: the creations of the sending of a result.
UPLOAD_PATH: Final = "/upload/drive/v3/files"
SHEETS_HOST: Final = "sheets.googleapis.com"
CREATE_SCOPES: Final = frozenset({DRIVE_FILE, DRIVE_FULL})
CREATIONS: Final = frozenset({"files.create"})

# Native types (U5).
NATIVE_PREFIX: Final = "application/vnd.google-apps."
FOLDER: Final = "application/vnd.google-apps.folder"
SHORTCUT: Final = "application/vnd.google-apps.shortcut"
DOCUMENT: Final = "application/vnd.google-apps.document"
PRESENTATION: Final = "application/vnd.google-apps.presentation"
SPREADSHEET: Final = "application/vnd.google-apps.spreadsheet"
FORM: Final = "application/vnd.google-apps.form"
DRAWING: Final = "application/vnd.google-apps.drawing"
SITE: Final = "application/vnd.google-apps.site"
# Export formats (U5).
DOCX: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX: Final = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORT_LIMIT_BYTES: Final = 10 * 1024 * 1024  # G3: `files.export` limits the export to 10 MB

MIME_BY_EXTENSION: Final = {
    ".pdf": "application/pdf",
    ".docx": DOCX,
    ".pptx": PPTX,
    ".xlsx": XLSX,
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".html": "text/html",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".tif": "image/tiff",
    ".zip": "application/zip",
    ".doc": "application/msword",
    ".exe": "application/x-msdownload",
}
SHARING_ROLES: Final = frozenset({"owner", "organizer", "fileOrganizer", "writer"})
DEFAULT_PAGE_SIZE: Final = 100
MAX_PAGE_SIZE: Final = 1000


@dataclass(frozen=True)
class Permission:
    """A share: `user` or `group` (with `email`), `domain` (with `domain`) or `anyone`."""

    type: str
    role: str = "reader"
    email: str | None = None
    domain: str | None = None

    @property
    def id(self) -> str:
        if self.type == "anyone":
            return "anyoneWithLink"
        key = self.email or self.domain or ""
        return f"{self.type}{hashlib.blake2b(key.encode(), digest_size=8).hexdigest()}"

    def resource(self) -> dict[str, str]:
        body = {"kind": "drive#permission", "id": self.id, "type": self.type, "role": self.role}
        if self.email is not None:
            body["emailAddress"] = self.email
        if self.domain is not None:
            body["domain"] = self.domain
        return body

    def matches(self, email: str, groups: dict[str, set[str]]) -> bool:
        if self.type == "anyone":
            return True
        if self.type == "user":
            return self.email == email
        if self.type == "group":
            return self.email is not None and email in groups.get(self.email, set())
        return self.type == "domain" and email.rpartition("@")[2] == self.domain


@dataclass
class DriveItem:
    """A file or a folder of the fake Drive. `owner` is None inside a shared drive."""

    id: str
    name: str
    mime_type: str
    parents: list[str]
    owner: str | None
    modified_time: datetime
    drive_id: str | None = None
    permissions: list[Permission] = field(default_factory=list)
    content: bytes | None = None
    exports: dict[str, bytes] = field(default_factory=dict)
    declared_size: int | None = None
    shortcut_target: str | None = None
    trashed: bool = False
    deleted: bool = False
    export_refused: bool = False
    lost_by: set[str] = field(default_factory=set)
    version: int = 1

    @property
    def is_native(self) -> bool:
        return self.mime_type.startswith(NATIVE_PREFIX)

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER

    @property
    def size(self) -> int:
        if self.declared_size is not None:
            return self.declared_size
        return len(self.content or b"")

    @property
    def md5(self) -> str:
        data = self.content if self.content is not None else f"declared-{self.id}".encode()
        return hashlib.md5(data, usedforsecurity=False).hexdigest()


@dataclass(frozen=True)
class SharedDrive:
    id: str
    name: str
    members: dict[str, str]  # email → role


@dataclass(frozen=True)
class DriveRequest:
    """One request received by the fake Drive (FR-68)."""

    method: str
    path: str
    operation: str | None
    params: dict[str, str]
    account: str | None  # email of the token's account; None without a valid token
    token: str | None
    body: bytes
    file_id: str | None
    write: bool


@dataclass(frozen=True)
class CreatedFile:
    """A file created by a sending (spec 022): the Doc's HTML, or the Sheet's tabs."""

    kind: Literal["document", "spreadsheet"]
    file_id: str
    account: str
    title: str
    mime_type: str
    html: str | None = None
    sheets: list[dict[str, Any]] | None = None


def sheets_of(workbook: bytes) -> list[dict[str, Any]]:
    """What a Sheet converted from this Excel file holds, as the Sheets API would tell it."""

    def told(cell: Any) -> dict[str, Any]:
        found: dict[str, Any] = {}
        if cell.value is not None:
            kind = {"f": "formulaValue", "n": "numberValue"}.get(cell.data_type, "stringValue")
            found["userEnteredValue"] = {kind: cell.value}
        if cell.font.bold:
            found["userEnteredFormat"] = {"textFormat": {"bold": True}}
        if cell.comment is not None:
            found["note"] = cell.comment.text
        return found

    return [
        {
            "properties": {"title": sheet.title},
            "data": [{"rowData": [{"values": [told(c) for c in row]} for row in sheet.rows]}],
        }
        for sheet in load_workbook(io.BytesIO(workbook)).worksheets
    ]


class _Zeros(httpx.SyncByteStream, httpx.AsyncByteStream):
    """`size` zero bytes, streamed: a declared-size file is never held in memory."""

    CHUNK = 64 * 1024

    def __init__(self, size: int) -> None:
        self.size = size

    def _chunks(self) -> Iterator[bytes]:
        left = self.size
        while left > 0:
            yield b"\0" * min(self.CHUNK, left)
            left -= self.CHUNK

    def __iter__(self) -> Iterator[bytes]:
        return self._chunks()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks():
            yield chunk


def error(status: int, reason: str, message: str) -> httpx.Response:
    """An error of the Drive API (its JSON shape)."""
    detail = {"domain": "global", "reason": reason, "message": message}
    return httpx.Response(
        status, json={"error": {"code": status, "message": message, "errors": [detail]}}
    )


def not_found(file_id: str) -> httpx.Response:
    return error(404, "notFound", f"File not found: {file_id}.")


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


# --- `fields` selection (`id,name,permissions(type,role),files(id,name)`) ---


def parse_fields(spec: str) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    depth, start, parts = 0, 0, []
    for index, char in enumerate(spec):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(spec[start:index])
            start = index + 1
    parts.append(spec[start:])
    for part in (p.strip() for p in parts):
        if not part:
            continue
        if "(" in part and part.endswith(")"):
            name, inner = part.split("(", 1)
            fields[name.strip()] = parse_fields(inner[:-1])
        else:
            fields[part] = None
    return fields


def select(value: Any, fields: dict[str, Any] | None) -> Any:
    if fields is None or "*" in fields:
        return value
    if isinstance(value, list):
        return [select(v, fields) for v in value]
    if isinstance(value, dict):
        return {k: select(value[k], sub) for k, sub in fields.items() if k in value}
    return value


FILE_DEFAULT_FIELDS: Final = "kind,id,name,mimeType"
LIST_DEFAULT_FIELDS: Final = "kind,nextPageToken,incompleteSearch,files(kind,id,name,mimeType)"


# --- `q` of `files.list` (the clauses the platform uses; anything else is 400) ---

_QUOTED = r"'((?:[^'\\]|\\.)*)'"
_CLAUSES: Final = (
    ("parent", re.compile(rf"^{_QUOTED}\s+in\s+parents$")),
    ("trashed", re.compile(r"^trashed\s*=\s*(true|false)$")),
    ("mime", re.compile(rf"^mimeType\s*(=|!=)\s*{_QUOTED}$")),
    ("shared", re.compile(r"^sharedWithMe(?:\s*=\s*true)?$")),
    ("name", re.compile(rf"^name\s+contains\s+{_QUOTED}$")),
)


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def parse_query(q: str) -> list[tuple[str, tuple[str, ...]]] | None:
    clauses: list[tuple[str, tuple[str, ...]]] = []
    # « and » between quotes belongs to the value.
    parts = re.findall(r"(?:'(?:[^'\\]|\\.)*'|(?! and )[^'])+", q)
    found = [p.strip().removeprefix("and ") for p in parts if p.strip()]
    if "and".join(found).replace(" ", "") != q.replace(" ", ""):
        return None  # a quote that nothing closes
    for part in found:
        for name, pattern in _CLAUSES:
            match = pattern.match(part)
            if match:
                clauses.append((name, tuple(_unescape(g) for g in match.groups())))
                break
        else:
            return None
    return clauses


def _words(name: str) -> list[str]:
    """The name from the beginning of each of its words."""
    text = name.casefold()
    return [text[at.start() :] for at in re.finditer(r"\w+", text)] + [text]


def _page(token: str | None) -> int | None:
    if token is None:
        return 0
    match = re.fullmatch(r"page-(\d+)", token)
    return int(match.group(1)) if match else None


def _page_size(value: str | None) -> int:
    try:
        size = int(value) if value is not None else DEFAULT_PAGE_SIZE
    except ValueError:
        return DEFAULT_PAGE_SIZE
    return max(1, min(size, MAX_PAGE_SIZE))


class FakeDrive:
    """The fake Drive. `google` is the fake Google of the same transport (its tokens, its
    clock); `clock` is that clock."""

    def __init__(self, google: FakeGoogle) -> None:
        self.google = google
        self.clock = google.clock
        self.items: dict[str, DriveItem] = {}
        self.groups: dict[str, set[str]] = {}
        self.shared_drives: dict[str, SharedDrive] = {}
        self.requests: list[DriveRequest] = []
        self.created: list[CreatedFile] = []
        self.accounts: set[str] = set()
        self._roots: dict[str, str] = {}  # email → id of « My Drive »
        self._counter = 0
        self._init_changes()

    # --- building the tree ---

    def _new_id(self) -> str:
        self._counter += 1
        return f"1fakeDrive{self._counter:06d}"

    def _add(self, item: DriveItem) -> DriveItem:
        self.items[item.id] = item
        if item.owner:
            self.accounts.add(item.owner)
        self._record_change([item], frozenset())
        return item

    def my_drive(self, email: str) -> DriveItem:
        """The root of « My Drive » of `email` (`files.get("root")`), created on first use."""
        if email not in self._roots:
            root = DriveItem(self._new_id(), "My Drive", FOLDER, [], email, self.clock.now())
            self.items[root.id] = root
            self.accounts.add(email)
            self._roots[email] = root.id
        return self.items[self._roots[email]]

    def _placement(
        self, parent: str | None, owner: str | None
    ) -> tuple[list[str], str | None, str | None]:
        if parent is None:
            if owner is None:
                raise ValueError("give a parent or an owner")
            return [self.my_drive(owner).id], owner, None
        container = self.items[parent]
        return [parent], owner or container.owner, container.drive_id

    def add_folder(
        self, name: str, *, parent: str | None = None, owner: str | None = None
    ) -> DriveItem:
        parents, owner, drive_id = self._placement(parent, owner)
        item = DriveItem(self._new_id(), name, FOLDER, parents, owner, self.clock.now(), drive_id)
        return self._add(item)

    def add_file(
        self,
        name: str,
        *,
        parent: str | None = None,
        owner: str | None = None,
        content: bytes | None = None,
        mime_type: str | None = None,
        exports: dict[str, bytes] | None = None,
        size: int | None = None,
    ) -> DriveItem:
        """An ordinary file (`content`, or only a declared `size`) or a native one (`mime_type`
        `application/vnd.google-apps.*`, with the bytes of its `exports`)."""
        parents, owner, drive_id = self._placement(parent, owner)
        if mime_type is None:
            extension = name[name.rfind(".") :].lower() if "." in name else ""
            mime_type = MIME_BY_EXTENSION.get(extension, "application/octet-stream")
        native = mime_type.startswith(NATIVE_PREFIX)
        item = DriveItem(
            self._new_id(),
            name,
            mime_type,
            parents,
            owner,
            self.clock.now(),
            drive_id,
            content=None if native else (content if content is not None or size else b""),
            exports=dict(exports or {}),
            declared_size=size,
        )
        return self._add(item)

    def add_shortcut(self, name: str, target: str, *, parent: str) -> DriveItem:
        parents, owner, drive_id = self._placement(parent, None)
        item = DriveItem(self._new_id(), name, SHORTCUT, parents, owner, self.clock.now(), drive_id)
        item.shortcut_target = target
        return self._add(item)

    def add_shared_drive(self, name: str, *, members: dict[str, str]) -> DriveItem:
        """A shared drive: its root folder has the drive's id (U10)."""
        drive_id = self._new_id()
        self.shared_drives[drive_id] = SharedDrive(drive_id, name, dict(members))
        self.accounts.update(members)
        root = DriveItem(drive_id, name, FOLDER, [], None, self.clock.now(), drive_id)
        return self._add(root)

    def add_computer(self, owner: str, name: str) -> DriveItem:
        """A folder of « Computers » (Drive for desktop backups): no parent visible."""
        item = DriveItem(self._new_id(), name, FOLDER, [], owner, self.clock.now())
        return self._add(item)

    def add_group(self, email: str, *, members: Iterable[str]) -> None:
        self.groups[email] = set(members)
        self.accounts.update(self.groups[email])

    def item(self, item_id: str) -> DriveItem:
        return self.items[item_id]

    # --- access ---

    def ancestors(self, item: DriveItem) -> list[DriveItem]:
        chain, seen = [], {item.id}
        current = item
        while current.parents and current.parents[0] in self.items:
            current = self.items[current.parents[0]]
            if current.id in seen:
                break
            seen.add(current.id)
            chain.append(current)
        return chain

    def effective_permissions(self, item_id: str) -> list[Permission]:
        """The shares that apply to the item: its owner, the members of its shared drive, its
        own shares, then those of its folders (inherited, their owners as writers)."""
        item = self.items[item_id]
        found: list[Permission] = []
        if item.owner:
            found.append(Permission("user", "owner", email=item.owner))
        if item.drive_id in self.shared_drives:
            members = self.shared_drives[item.drive_id].members
            found += [Permission("user", role, email=email) for email, role in members.items()]
        found += item.permissions
        for folder in self.ancestors(item):
            if folder.owner and folder.owner != item.owner:
                found.append(Permission("user", "writer", email=folder.owner))
            found += folder.permissions
        unique: dict[tuple[str, str | None, str | None], Permission] = {}
        for permission in found:
            unique.setdefault((permission.type, permission.email, permission.domain), permission)
        return list(unique.values())

    def can_read(self, email: str, item: DriveItem) -> bool:
        if item.deleted:
            return False
        if any(email in i.lost_by for i in (item, *self.ancestors(item))):
            return False
        return any(p.matches(email, self.groups) for p in self.effective_permissions(item.id))

    def can_share(self, email: str, item: DriveItem) -> bool:
        return self.can_read(email, item) and any(
            p.role in SHARING_ROLES and p.matches(email, self.groups)
            for p in self.effective_permissions(item.id)
        )

    def readers(self, item: DriveItem) -> frozenset[str]:
        """The known accounts that can read `item` now."""
        accounts = self.accounts | self.google.known_emails()
        return frozenset(email for email in accounts if self.can_read(email, item))

    # --- shares and other mutations (each one is recorded in the change log) ---

    def subtree(self, item_id: str) -> list[DriveItem]:
        """`item_id` and everything below it."""
        found = [self.items[item_id]]
        index = 0
        while index < len(found):
            parent = found[index].id
            found += [i for i in self.items.values() if parent in i.parents and not i.deleted]
            index += 1
        return found

    def _mutate(self, item_id: str, change: Any, *, subtree: bool = False) -> None:
        items = self.subtree(item_id) if subtree else [self.items[item_id]]
        before = frozenset().union(*(self.readers(i) for i in items))
        change(self.items[item_id])
        for item in items:
            item.version += 1
        self._record_change(items, before)

    def share(
        self,
        item_id: str,
        *,
        user: str | None = None,
        group: str | None = None,
        domain: str | None = None,
        anyone: bool = False,
        role: str = "reader",
    ) -> None:
        if user is not None:
            permission = Permission("user", role, email=user)
            self.accounts.add(user)
        elif group is not None:
            permission = Permission("group", role, email=group)
        elif domain is not None:
            permission = Permission("domain", role, domain=domain)
        elif anyone:
            permission = Permission("anyone", role)
        else:
            raise ValueError("share with a user, a group, a domain or anyone")
        item = self.items[item_id]
        self._mutate(item_id, lambda i: i.permissions.append(permission), subtree=item.is_folder)

    def unshare(self, item_id: str, who: str) -> None:
        """Remove the shares of `who` (a user's or group's email, or a domain) on the item."""

        def remove(item: DriveItem) -> None:
            item.permissions = [p for p in item.permissions if who not in (p.email, p.domain)]

        self._mutate(item_id, remove, subtree=self.items[item_id].is_folder)

    def set_content(self, item_id: str, content: bytes) -> None:
        """New content of an ordinary file: new `md5Checksum`, `version` and `modifiedTime`."""

        def change(item: DriveItem) -> None:
            item.content, item.declared_size = content, None
            item.modified_time = self.clock.now()

        self._mutate(item_id, change)

    def set_export(self, item_id: str, mime_type: str, content: bytes) -> None:
        """A native file edited: its export in `mime_type` and its `modifiedTime` change."""

        def change(item: DriveItem) -> None:
            item.exports[mime_type] = content
            item.modified_time = self.clock.now()

        self._mutate(item_id, change)

    def rename(self, item_id: str, name: str) -> None:
        def change(item: DriveItem) -> None:
            item.name = name
            item.modified_time = self.clock.now()  # pessimistic: a rename moves modifiedTime

        self._mutate(item_id, change)

    def move(self, item_id: str, new_parent: str) -> None:
        def change(item: DriveItem) -> None:
            item.parents = [new_parent]
            item.drive_id = self.items[new_parent].drive_id

        self._mutate(item_id, change, subtree=True)

    def trash(self, item_id: str) -> None:
        self._mutate(item_id, lambda i: setattr(i, "trashed", True), subtree=True)

    def untrash(self, item_id: str) -> None:
        self._mutate(item_id, lambda i: setattr(i, "trashed", False), subtree=True)

    def delete(self, item_id: str) -> None:
        """Deleted for good (the item and its subtree)."""
        items = self.subtree(item_id)
        before = frozenset().union(*(self.readers(i) for i in items))
        for item in items:
            item.deleted = True
            item.version += 1
        self._record_change(items, before)

    def revoke_access(self, item_id: str, email: str) -> None:
        """`email` loses access to the item (and its subtree), whatever its shares."""
        self._mutate(item_id, lambda i: i.lost_by.add(email), subtree=True)

    def refuse_export(self, item_id: str) -> None:
        """Every export of this native file is refused (`exportSizeLimitExceeded`)."""
        self.items[item_id].export_refused = True

    # --- requests ---

    @property
    def writes(self) -> list[DriveRequest]:
        return [r for r in self.requests if r.write]

    def requests_by(self, email: str) -> list[DriveRequest]:
        return [r for r in self.requests if r.account == email]

    def requests_for(self, file_id: str) -> list[DriveRequest]:
        return [r for r in self.requests if r.file_id == file_id]

    def clear_requests(self) -> None:
        self.requests.clear()

    @staticmethod
    def _route(method: str, path: str, params: dict[str, str]) -> tuple[str | None, str | None]:
        """(operation, file id) of a request on `path` (below `/drive/v3`)."""
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if method != "GET":
            file_id = parts[1] if len(parts) > 1 and parts[0] == "files" else None
            return None, file_id
        if parts == ["files"]:
            return "files.list", None
        if parts == ["drives"]:
            return "drives.list", None
        if parts == ["changes", "startPageToken"]:
            return "changes.getStartPageToken", None
        if parts == ["changes"]:
            return "changes.list", None
        if len(parts) == 2 and parts[0] == "files":
            return ("files.media" if params.get("alt") == "media" else "files.get"), parts[1]
        if len(parts) == 3 and parts[0] == "files" and parts[2] == "export":
            return "files.export", parts[1]
        if len(parts) == 3 and parts[0] == "files" and parts[2] == "permissions":
            return "permissions.list", parts[1]
        return None, None

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == SHEETS_HOST or (url.host == DRIVE_HOST and url.path == UPLOAD_PATH):
            return self._creation(request)
        if url.host != DRIVE_HOST or not url.path.startswith(f"{DRIVE_PATH}/"):
            return self.google.handler(request)
        params = dict(url.params)
        path = url.path[len(DRIVE_PATH) :]
        operation, file_id = self._route(request.method, path, params)
        write = request.method != "GET" and not (
            request.method == "POST" and path.startswith("/changes")
        )
        authorization = request.headers.get("authorization", "")
        token = authorization[7:] if authorization.lower().startswith("bearer ") else None
        info = self.google.access_token_info(token) if token else None
        account = info.account.email if info is not None else None
        if account is not None:
            self.accounts.add(account)
        self.requests.append(
            DriveRequest(
                request.method,
                url.path,
                operation,
                params,
                account,
                token,
                request.content,
                file_id,
                write,
            )
        )
        fault = self._fault_for(operation, file_id, account)
        if fault is not None:
            response = self._apply_fault(fault, request)
            if response is not None:
                return response
        if info is None or account is None:
            return error(401, "authError", "Request had invalid authentication credentials.")
        if write or not READ_SCOPES & set(info.scopes):
            return error(403, "insufficientPermissions", "Insufficient Permission.")
        if operation is None:
            return error(404, "notFound", "Not Found")
        answer = getattr(self, "_" + operation.replace(".", "_"))
        response = answer(account, params, file_id)
        if fault is not None and fault.kind == "incomplete" and response.status_code == 200:
            return httpx.Response(200, json={"kind": response.json().get("kind", "drive#file")})
        return response

    # --- the creations of spec 022 ---

    def _creation(self, request: httpx.Request) -> httpx.Response:
        """A Doc uploaded as HTML, or a Sheet as an Excel file; anything else is refused."""
        url = request.url
        params = dict(url.params)
        operation = None
        is_drive = url.host == DRIVE_HOST
        if is_drive and request.method == "POST" and params.get("uploadType") == "multipart":
            operation = "files.create"
        authorization = request.headers.get("authorization", "")
        token = authorization[7:] if authorization.lower().startswith("bearer ") else None
        info = self.google.access_token_info(token) if token else None
        account = info.account.email if info is not None else None
        self.requests.append(
            DriveRequest(
                request.method,
                url.path,
                operation,
                params,
                account,
                token,
                request.content,
                None,
                True,
            )
        )
        fault = self._fault_for(operation, None, account)
        if fault is not None:
            response = self._apply_fault(fault, request)
            if response is not None:
                return response
        if info is None or account is None:
            return error(401, "authError", "Request had invalid authentication credentials.")
        if not CREATE_SCOPES & set(info.scopes):
            return error(403, "insufficientPermissions", "Insufficient Permission.")
        if not is_drive:
            return error(403, "accessNotConfigured", "The API was not enabled in this project.")
        if operation == "files.create":
            return self._create_file(request, account)
        return error(400, "badRequest", "Bad Request")

    def _create_file(self, request: httpx.Request, account: str) -> httpx.Response:
        content_type = request.headers.get("content-type", "")
        raw = b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + request.content
        message = email.message_from_bytes(raw, policy=email.policy.default)
        parts = list(message.iter_parts()) if message.is_multipart() else []
        if len(parts) != 2 or parts[0].get_content_type() != "application/json":
            return error(400, "badMultipart", "Bad multipart body")
        metadata = json.loads(parts[0].get_payload(decode=True))
        title, mime_type = metadata.get("name", ""), metadata.get("mimeType")
        file_id, sent_as = self._new_id(), parts[1].get_content_type()
        if (mime_type, sent_as) == (DOCUMENT, "text/html"):
            html = parts[1].get_payload(decode=True).decode("utf-8")
            done = CreatedFile("document", file_id, account, title, DOCUMENT, html=html)
        elif (mime_type, sent_as) == (SPREADSHEET, XLSX):
            # A binary part: taken from the bytes, which the mail parser may change.
            boundary = message.get_boundary().encode()
            content = request.content.split(b"--" + boundary)[2].split(b"\r\n\r\n", 1)[1]
            tabs = sheets_of(content.removesuffix(b"\r\n"))
            done = CreatedFile("spreadsheet", file_id, account, title, SPREADSHEET, sheets=tabs)
        else:
            return error(400, "badRequest", "Not a conversion to a Doc or a Sheet")
        self.created.append(done)
        return httpx.Response(
            200, json={"kind": "drive#file", "id": file_id, "name": title, "mimeType": mime_type}
        )

    # --- the operations (account: the token's; never anything else) ---

    def _visible(
        self, account: str, file_id: str, params: dict[str, str]
    ) -> DriveItem | httpx.Response:
        item_id = self.my_drive(account).id if file_id == "root" else file_id
        item = self.items.get(item_id)
        if item is None or not self.can_read(account, item):
            return not_found(file_id)
        if item.drive_id is not None and params.get("supportsAllDrives") != "true":
            return not_found(file_id)
        return item

    def resource(self, item: DriveItem, account: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "kind": "drive#file",
            "id": item.id,
            "name": item.name,
            "mimeType": item.mime_type,
            "parents": list(item.parents),
            "trashed": item.trashed,
            "version": str(item.version),
            "modifiedTime": iso(item.modified_time),
        }
        if item.drive_id is not None:
            body["driveId"] = item.drive_id
        if item.owner is not None:
            body["owners"] = [{"kind": "drive#user", "emailAddress": item.owner}]
        if not item.is_native:
            body["size"] = str(item.size)
            body["md5Checksum"] = item.md5
        if item.shortcut_target is not None:
            target = self.items.get(item.shortcut_target)
            body["shortcutDetails"] = {
                "targetId": item.shortcut_target,
                "targetMimeType": target.mime_type if target else FOLDER,
            }
        if item.drive_id is None and self.can_share(account, item):
            body["permissions"] = [p.resource() for p in self.effective_permissions(item.id)]
        return body

    def _files_get(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        item = self._visible(account, file_id or "", params)
        if isinstance(item, httpx.Response):
            return item
        fields = parse_fields(params.get("fields", FILE_DEFAULT_FIELDS))
        return httpx.Response(200, json=select(self.resource(item, account), fields))

    def _files_media(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        item = self._visible(account, file_id or "", params)
        if isinstance(item, httpx.Response):
            return item
        if item.is_native:
            return error(
                403,
                "fileNotDownloadable",
                "Only files with binary content can be downloaded. Use Export with Docs Editors.",
            )
        headers = {"content-type": item.mime_type, "content-length": str(item.size)}
        if item.content is None:
            return httpx.Response(200, headers=headers, stream=_Zeros(item.size))
        return httpx.Response(200, headers=headers, content=item.content)

    def _files_export(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        item = self._visible(account, file_id or "", params)
        if isinstance(item, httpx.Response):
            return item
        if not item.is_native or item.is_folder:
            return error(403, "fileNotExportable", "Export only supports Docs Editors files.")
        mime_type = params.get("mimeType", "")
        if item.export_refused:
            return error(403, "exportSizeLimitExceeded", "This file is too large to be exported.")
        if mime_type not in item.exports:
            return error(400, "badRequest", "The requested conversion is not supported.")
        content = item.exports[mime_type]
        if len(content) > EXPORT_LIMIT_BYTES:
            return error(403, "exportSizeLimitExceeded", "This file is too large to be exported.")
        return httpx.Response(200, headers={"content-type": mime_type}, content=content)

    def _files_list(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        clauses = parse_query(params.get("q", ""))
        offset = _page(params.get("pageToken"))
        if clauses is None or offset is None:
            return error(400, "invalid", "Invalid Value")
        all_drives = params.get("includeItemsFromAllDrives") == "true"
        drive_id = params.get("driveId") if params.get("corpora") == "drive" else None
        found = []
        for item in self.items.values():
            if item.id in self._roots.values() or not self.can_read(account, item):
                continue
            if item.drive_id is not None and not (all_drives or drive_id == item.drive_id):
                continue
            if drive_id is not None and item.drive_id != drive_id:
                continue
            if item.id == item.drive_id:  # the root of a shared drive is not a listed file
                continue
            if all(self._satisfies(item, account, name, args) for name, args in clauses):
                found.append(item)
        if params.get("orderBy") == "recency desc":
            found.sort(key=lambda i: (i.modified_time, i.id), reverse=True)
        elif params.get("orderBy", "").startswith("folder"):
            found.sort(key=lambda i: (not i.is_folder, i.name, i.id))
        else:
            found.sort(key=lambda i: (i.name, i.id))
        size = _page_size(params.get("pageSize"))
        page = found[offset : offset + size]
        body: dict[str, Any] = {
            "kind": "drive#fileList",
            "incompleteSearch": False,
            "files": [self.resource(i, account) for i in page],
        }
        if offset + size < len(found):
            body["nextPageToken"] = f"page-{offset + size}"
        fields = parse_fields(params.get("fields", LIST_DEFAULT_FIELDS))
        return httpx.Response(200, json=select(body, fields))

    def _satisfies(self, item: DriveItem, account: str, name: str, args: tuple[str, ...]) -> bool:
        if name == "parent":
            return args[0] in item.parents
        if name == "trashed":
            return item.trashed == (args[0] == "true")
        if name == "mime":
            return (item.mime_type == args[1]) == (args[0] == "=")
        if name == "name":  # the words that begin so
            return any(word.startswith(args[0].casefold()) for word in _words(item.name))
        # sharedWithMe: shared directly with the account by someone else, outside shared drives.
        return (
            item.drive_id is None
            and item.owner != account
            and any(p.matches(account, self.groups) for p in item.permissions)
        )

    def _drives_list(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        drives = [
            {"kind": "drive#drive", "id": d.id, "name": d.name}
            for d in sorted(self.shared_drives.values(), key=lambda d: (d.name, d.id))
            if account in d.members
        ]
        return httpx.Response(200, json={"kind": "drive#driveList", "drives": drives})

    def _permissions_list(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        item = self._visible(account, file_id or "", params)
        if isinstance(item, httpx.Response):
            return item
        if not self.can_share(account, item):
            return error(
                403,
                "insufficientFilePermissions",
                "The user does not have sufficient permissions for this file.",
            )
        offset = _page(params.get("pageToken"))
        if offset is None:
            return error(400, "invalid", "Invalid Value")
        permissions = self.effective_permissions(item.id)
        size = _page_size(params.get("pageSize"))
        body: dict[str, Any] = {
            "kind": "drive#permissionList",
            "permissions": [p.resource() for p in permissions[offset : offset + size]],
        }
        if offset + size < len(permissions):
            body["nextPageToken"] = f"page-{offset + size}"
        return httpx.Response(200, json=body)

    # --- change log (T016; U4) ---

    def _init_changes(self) -> None:
        self._changes: list[_Change] = []
        self._next_seq = 1
        self._oldest_token = 1
        self.faults: list[Fault] = []

    def _record_change(self, items: list[DriveItem], before: frozenset[str]) -> None:
        """One change per item; seen by the accounts that could read it before or after."""
        for item in items:
            audience = before | self.readers(item)
            self._changes.append(
                _Change(self._next_seq, item.id, item.drive_id, audience, self.clock.now())
            )
            self._next_seq += 1

    def expire_page_tokens(self) -> None:
        """Every page token given until now is refused (410): the platform must reconcile."""
        self._oldest_token = self._next_seq

    def _changes_getStartPageToken(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        body = {"kind": "drive#startPageToken", "startPageToken": str(self._next_seq)}
        return httpx.Response(200, json=body)

    def _changes_list(
        self, account: str, params: dict[str, str], file_id: str | None
    ) -> httpx.Response:
        raw = params.get("pageToken", "")
        if not raw.isdigit() or not 1 <= int(raw) <= self._next_seq:
            return error(400, "invalid", "Invalid Value")
        token = int(raw)
        if token < self._oldest_token:
            return error(410, "pageTokenExpired", "The page token is no longer valid.")
        drive_id = params.get("driveId")
        if drive_id is not None and params.get("supportsAllDrives") != "true":
            return error(403, "teamDrivesParameterRequired", "supportsAllDrives is required.")
        all_drives = params.get("includeItemsFromAllDrives") == "true"
        include_removed = params.get("includeRemoved", "true") != "false"
        size = _page_size(params.get("pageSize"))
        entries: dict[str, dict[str, Any]] = {}
        next_token: int | None = None
        for change in self._changes:
            if change.seq < token:
                continue
            if len(entries) >= size:
                next_token = change.seq
                break
            if account not in change.audience:
                continue
            if drive_id is not None and change.drive_id != drive_id:
                continue
            if drive_id is None and change.drive_id is not None and not all_drives:
                continue
            item = self.items[change.file_id]
            removed = item.deleted or not self.can_read(account, item)
            if removed and not include_removed:
                continue
            entry: dict[str, Any] = {
                "kind": "drive#change",
                "changeType": "file",
                "time": iso(change.time),
                "fileId": item.id,
                "removed": removed,
            }
            if item.drive_id is not None:
                entry["driveId"] = item.drive_id
            if not removed:
                entry["file"] = self.resource(item, account)
            entries.pop(item.id, None)  # once per page, in its latest state
            entries[item.id] = entry
        body: dict[str, Any] = {"kind": "drive#changeList", "changes": list(entries.values())}
        if next_token is not None:
            body["nextPageToken"] = str(next_token)
        else:
            body["newStartPageToken"] = str(self._next_seq)
        fields = params.get("fields")
        return httpx.Response(200, json=select(body, parse_fields(fields) if fields else None))

    # --- faults (T016) ---

    def fail(
        self,
        kind: "FaultKind",
        *,
        operation: str | None = None,
        file_id: str | None = None,
        account: str | None = None,
        times: int | None = None,
        seconds: float = 0.0,
        status: int = 503,
        reason: str | None = None,
    ) -> "Fault":
        """A fault for the matching requests (all of them by default), `times` times or for
        good: `quota_429`, `rate_limit_403`, `refused` (403 with this `reason`, None: a 403
        that tells none), `server_error` (`status`), `network`, `delay`
        (the test clock advances by `seconds`, then the answer is normal), `timeout` (the clock
        advances by `seconds`, then `httpx.ReadTimeout`), `unexpected` (200, not JSON),
        `undecodable` (200, a body that cannot be decoded: `httpx.DecodingError` when read),
        `incomplete` (200, JSON without the expected fields)."""
        if kind not in get_args(FaultKind):
            raise ValueError(f"unknown fault {kind!r}")
        fault = Fault(kind, operation, file_id, account, times, seconds, status, reason)
        self.faults.append(fault)
        return fault

    def clear_faults(self) -> None:
        self.faults.clear()

    def _fault_for(
        self, operation: str | None, file_id: str | None, account: str | None
    ) -> "Fault | None":
        for fault in self.faults:
            if fault.times == 0:
                continue
            if fault.operation is not None and fault.operation != operation:
                continue
            if fault.file_id is not None and fault.file_id != file_id:
                continue
            if fault.account is not None and fault.account != account:
                continue
            if fault.times is not None:
                fault.times -= 1
            return fault
        return None

    def _apply_fault(self, fault: "Fault", request: httpx.Request) -> httpx.Response | None:
        """The fault's answer, or None when the request goes on (delay, incomplete)."""
        if fault.kind == "quota_429":
            return error(429, "rateLimitExceeded", "Rate Limit Exceeded")
        if fault.kind == "rate_limit_403":
            return error(403, "userRateLimitExceeded", "User Rate Limit Exceeded")
        if fault.kind == "refused":
            if fault.reason is None:
                return httpx.Response(403, json={"error": {"code": 403, "message": "Forbidden"}})
            return error(403, fault.reason, "Forbidden")
        if fault.kind == "server_error":
            return error(fault.status, "backendError", "Backend Error")
        if fault.kind == "network":
            raise httpx.ConnectError("fake Drive is unreachable", request=request)
        if fault.kind in ("delay", "timeout"):
            self.clock.advance(seconds=fault.seconds)
            if fault.kind == "timeout":
                raise httpx.ReadTimeout("fake Drive did not answer in time", request=request)
            return None
        if fault.kind == "unexpected":
            html = b"<html><body>Unexpected answer</body></html>"
            return httpx.Response(200, headers={"content-type": "text/html"}, content=html)
        if fault.kind == "undecodable":
            return httpx.Response(
                200,
                headers={"content-type": "application/json", "content-encoding": "gzip"},
                stream=httpx.ByteStream(b"not gzip at all"),
            )
        return None  # incomplete: answered, then stripped by the handler


FaultKind = Literal[
    "quota_429",
    "rate_limit_403",
    "refused",
    "server_error",
    "network",
    "delay",
    "timeout",
    "unexpected",
    "undecodable",
    "incomplete",
]


@dataclass
class Fault:
    kind: FaultKind
    operation: str | None = None
    file_id: str | None = None
    account: str | None = None
    times: int | None = None
    seconds: float = 0.0
    status: int = 503
    reason: str | None = None


@dataclass(frozen=True)
class _Change:
    seq: int
    file_id: str
    drive_id: str | None
    audience: frozenset[str]
    time: datetime
