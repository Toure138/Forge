"""What the live Drive test sees, says and hides (spec 006, T072).

- `Secrets`: every token, code, `state`, cookie and account address met during the test, in memory
  only. It tells whether a text holds one of them, never which one.
- `Console`: the only way the test speaks to the person; a line that holds a secret is replaced.
- `MaskedLogs`: the same for the logs, before any other handler (pytest shows them on a failure).
- `ObservedGoogle`: the transport between the platform and Google (the real one, or the fakes). It
  changes nothing; it keeps what the test needs to judge the facts U1 to U10 and R3: the
  operations and their statuses, the scopes granted, what the exports hold, and, hidden, the
  tokens to revoke at the end.
- `Facts`: what is confirmed, refuted or not seen, without any personal data.
"""

import io
import json
import logging
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Final, Literal
from urllib.parse import parse_qs

import httpx

MASKED: Final = "[ligne masquée : elle contenait un secret ou une adresse]"
DRIVE_PATH: Final = "/drive/v3"
HTTP_LOGGERS: Final = ("httpx", "httpcore", "httpx2", "httpcore2")
MIN_SECRET_LENGTH: Final = 6  # shorter values (a page token « 12 ») would hide ordinary words


class Secrets:
    """Values that must never be shown, whatever the case."""

    def __init__(self) -> None:
        self._values: set[str] = set()

    def __repr__(self) -> str:
        return f"Secrets(<{len(self._values)} hidden>)"

    def add(self, *values: object) -> None:
        self._values |= {
            v.casefold() for v in values if isinstance(v, str) and len(v) >= MIN_SECRET_LENGTH
        }

    def held_by(self, text: str) -> bool:
        folded = text.casefold()
        return any(value in folded for value in self._values)


def print_line(text: str) -> None:
    """`print`, whatever the encoding of the terminal (Windows)."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(text.encode(encoding, "replace").decode(encoding), flush=True)


class Console:
    def __init__(self, secrets: Secrets, write: Callable[[str], None] = print_line) -> None:
        self._secrets = secrets
        self._write = write

    def say(self, text: str = "") -> None:
        for line in text.split("\n"):
            self._write(MASKED if self._secrets.held_by(line) else line)


class MaskedLogs(logging.Handler):
    """Placed before the other handlers of the root logger: a record that holds a secret loses its
    text, and the test knows (`leaks`: the names of the loggers)."""

    def __init__(self, secrets: Secrets) -> None:
        super().__init__(logging.NOTSET)
        self._secrets = secrets
        self.leaks: set[str] = set()

    def emit(self, record: logging.LogRecord) -> None:
        text = record.getMessage()
        if record.exc_info:
            text += logging.Formatter().formatException(record.exc_info)
        if self._secrets.held_by(text):
            self.leaks.add(record.name)
            record.msg, record.args = MASKED, ()
            record.exc_info = record.exc_text = record.stack_info = None

    @contextmanager
    def installed(self) -> Iterator["MaskedLogs"]:
        """The HTTP clients log the address of each request: the files asked of Google, and Google's
        code on the browser's side of the test (`TestClient`). Kept silent whatever the level
        pytest was given."""
        root = logging.getLogger()
        clients = [logging.getLogger(name) for name in HTTP_LOGGERS]
        levels = [client.level for client in clients]
        root.handlers.insert(0, self)
        for client in clients:
            client.setLevel(logging.WARNING)
        try:
            yield self
        finally:
            root.removeHandler(self)
            for client, level in zip(clients, levels, strict=True):
                client.setLevel(level)


# --- the facts ---

Verdict = Literal["confirmé", "confirmé en partie", "infirmé", "non observé", "à dire par toi"]

FACTS: Final[dict[str, str]] = {
    "U1": "adresse du scope de lecture seule",
    "U2": "jeton de rafraîchissement et liste des scopes accordés",
    "U3": "révocation de l'autorisation",
    "U4": "opérations de l'API Drive v3",
    "U5": "formats d'export, toutes les feuilles d'un classeur",
    "U6": "commentaires et suggestions présents dans l'export DOCX",
    "U7": "lien « ouvrir dans Drive »",
    "U8": "API Drive non facturée",
    "U9": "redirection vers http://localhost",
    "U10": "racines des Drives",
    "R3": "empreinte stable d'un fichier natif renommé",
    "R6": "adresse du partage identique à celle de la connexion",
}


class Facts:
    def __init__(self) -> None:
        self._notes: dict[str, tuple[Verdict, str]] = {}

    def note(self, fact: str, verdict: Verdict, seen: str) -> None:
        if fact not in FACTS:
            raise KeyError(fact)
        self._notes[fact] = (verdict, seen)

    def verdict(self, fact: str) -> Verdict:
        return self._notes.get(fact, ("non observé", ""))[0]

    def refuted(self) -> list[str]:
        return [fact for fact in FACTS if self.verdict(fact) == "infirmé"]

    def lines(self) -> list[str]:
        found = []
        for fact, title in FACTS.items():
            verdict, seen = self._notes.get(fact, ("non observé", "étape non atteinte"))
            found.append(f"{fact:<4}{verdict.upper()} : {title} ({seen})")
        return found


# --- what the exports hold ---


@dataclass(frozen=True)
class ExportSeen:
    """One export as Google gave it, before the platform removes its annotations."""

    mime_type: str
    comments: bool = False
    suggestions: bool = False
    sheets: int = 0


def describe_export(mime_type: str, package: bytes) -> ExportSeen:
    """What an OOXML package holds; nothing of its text is kept."""
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        names = archive.namelist()
        comments = any(re.fullmatch(r"word/comments\w*\.xml", name) for name in names)
        body = archive.read("word/document.xml") if "word/document.xml" in names else b""
        return ExportSeen(
            mime_type,
            comments=comments,
            suggestions=re.search(rb"<w:(ins|del)[ >]", body) is not None,
            sheets=sum(re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n) is not None for n in names),
        )


# --- what Google was asked, and what it answered ---


def operation_of(request: httpx.Request) -> str:
    """The name of the operation (a closed form: no identifier)."""
    host, path = request.url.host, request.url.path
    if host == "oauth2.googleapis.com":
        return {"/token": "oauth.token", "/revoke": "oauth.revoke"}.get(path, "other")
    if host != "www.googleapis.com" or not path.startswith(f"{DRIVE_PATH}/"):
        return "other"
    parts = path.removeprefix(f"{DRIVE_PATH}/").split("/")
    if parts == ["files", "root"]:
        return "files.get(root)"
    if len(parts) == 2 and parts[0] == "files":
        return "files.media" if request.url.params.get("alt") == "media" else "files.get"
    if len(parts) == 3 and parts[0] == "files":
        return {"export": "files.export", "permissions": "permissions.list"}.get(parts[2], "other")
    known = {
        ("files",): "files.list",
        ("changes",): "changes.list",
        ("changes", "startPageToken"): "changes.getStartPageToken",
    }
    return known.get(tuple(parts), "other")


@dataclass(repr=False)
class Seen:
    """What passed between one part of the platform (A's side, B's side, the worker) and Google.
    Without representation: it holds tokens."""

    statuses: Counter[tuple[str, int]] = field(default_factory=Counter)
    redirects: set[str] = field(default_factory=set)  # « googleusercontent » or « autre »
    writes: int = 0  # requests to Drive other than GET
    granted: tuple[str, ...] = ()  # scopes of the last code exchanged
    offline: bool = False  # it came with a refresh token
    access_token: str = ""
    refresh_tokens: list[str] = field(default_factory=list)
    other_tokens: list[str] = field(default_factory=list)  # access tokens without a refresh token
    root_id: str = ""
    checksums: bool = False  # an ordinary file came with `md5Checksum`
    shares: bool = False  # a file came with `permissions`
    exports: list[ExportSeen] = field(default_factory=list)
    unreadable: int = 0

    def count(self, operation: str, status: int | None = None) -> int:
        return sum(
            n
            for (name, code), n in self.statuses.items()
            if name == operation and (status is None or code == status)
        )


def _files_in(payload: dict[str, Any]) -> Iterable[dict[str, Any]]:
    files = list(payload.get("files") or [])
    files += [c["file"] for c in payload.get("changes") or [] if isinstance(c.get("file"), dict)]
    return files


class ObservedGoogle(httpx.AsyncBaseTransport):
    """Passes every request on to `inner` and notes what came back."""

    def __init__(self, inner: httpx.AsyncBaseTransport, seen: Seen, secrets: Secrets) -> None:
        self._inner = inner
        self._seen = seen
        self._secrets = secrets

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        operation = operation_of(request)
        form: dict[str, str] = {}
        if operation.startswith("oauth."):
            body = await request.aread()
            form = {k: v[0] for k, v in parse_qs(body.decode("ascii", "replace")).items()}
            # `scope` and `grant_type` are not secrets, and are said to the person.
            secret = ("code", "code_verifier", "refresh_token", "client_secret", "token")
            self._secrets.add(*(form.get(name) for name in secret))
        elif operation != "other" and request.method != "GET":
            self._seen.writes += 1
        response = await self._inner.handle_async_request(request)
        self._seen.statuses[operation, response.status_code] += 1
        if 300 <= response.status_code < 400:
            host = httpx.URL(response.headers.get("location", "")).host
            named = host.endswith(".googleusercontent.com")
            self._seen.redirects.add("googleusercontent" if named else "autre")
        elif operation not in ("other", "files.media") and response.status_code == 200:
            await response.aread()  # at most 10 MB for an export (G3); the client reads it again
            try:
                self._note(operation, request, form, response)
            except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile):
                self._seen.unreadable += 1
        return response

    def _note(
        self, operation: str, request: httpx.Request, form: dict[str, str], response: httpx.Response
    ) -> None:
        if operation == "files.export":
            mime_type = request.url.params.get("mimeType", "")
            self._seen.exports.append(describe_export(mime_type, response.content))
            return
        payload = json.loads(response.content or b"{}")
        if operation == "oauth.token":
            self._note_tokens(form, payload)
        elif operation == "files.get(root)":
            self._seen.root_id = str(payload.get("id", ""))
        elif operation in ("files.list", "changes.list"):
            for file in _files_in(payload):
                self._seen.checksums |= "md5Checksum" in file
                self._seen.shares |= "permissions" in file

    def _note_tokens(self, form: dict[str, str], payload: dict[str, Any]) -> None:
        seen = self._seen
        access, refresh = payload.get("access_token"), payload.get("refresh_token")
        self._secrets.add(access, refresh, payload.get("id_token"))
        if isinstance(access, str):
            seen.access_token = access
        if form.get("grant_type") != "authorization_code":
            return
        seen.granted = tuple(str(payload.get("scope", "")).split())
        seen.offline = isinstance(refresh, str)
        if isinstance(refresh, str):
            seen.refresh_tokens.append(refresh)
        elif isinstance(access, str):
            seen.other_tokens.append(access)

    async def aclose(self) -> None:
        await self._inner.aclose()
