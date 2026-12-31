"""What Forge keeps of a page of the registry (spec 054, FR-3, FR-4, FR-6).

Anyone may publish an entry: nothing of it is trusted. An entry that Forge cannot join is `None`,
never an error; a page of another shape is `RegistryError("unreadable")`, and nothing is kept.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app.core.errors import ApiError
from app.tool_servers.network import check_url

RegistryProblem = Literal["unreachable", "unreadable", "too_large"]
MAX_TITLE: Final = 100
MAX_DESCRIPTION: Final = 300
_META: Final = "io.modelcontextprotocol.registry/official"
_NAME: Final = re.compile(r"[A-Za-z0-9.-]{1,120}/[A-Za-z0-9._-]{1,120}")
_CONTROL: Final = re.compile(r"[\s\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]+")


class RegistryError(Exception):
    """Only a closed problem, never what the registry sent."""

    def __init__(self, problem: RegistryProblem) -> None:
        super().__init__(problem)
        self.problem = problem


@dataclass(frozen=True)
class Listed:
    """A server that Forge could join: a fixed HTTPS address and a known transport."""

    name: str
    title: str
    description: str
    version: str
    url: str
    host: str
    needs_secret: bool
    status: Literal["active", "deprecated"]
    published_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Page:
    """By name: None, what is withdrawn or cannot be joined."""

    servers: dict[str, Listed | None]
    next_cursor: str | None


class _Header(BaseModel):
    name: str
    isRequired: bool = False
    isSecret: bool = False


class _Remote(BaseModel):
    type: str
    url: str = ""
    headers: list[_Header] | None = None


class _Server(BaseModel):
    title: str | None = None
    description: str = ""
    version: str = Field(min_length=1, max_length=255)
    remotes: list[_Remote] | None = None


class _Official(BaseModel):
    status: str
    publishedAt: AwareDatetime
    updatedAt: AwareDatetime


def read_page(content: bytes) -> Page:
    try:
        page = json.loads(content)
        entries = page["servers"]
        cursor = page["metadata"].get("nextCursor")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise RegistryError("unreadable") from None
    if not isinstance(entries, list) or not (cursor is None or isinstance(cursor, str)):
        raise RegistryError("unreadable")
    servers: dict[str, Listed | None] = {}
    for entry in entries:
        name = _name(entry)
        if name is not None:
            servers[name] = _listed(name, entry)
    if entries and not servers:  # another format, not a page of strange names
        raise RegistryError("unreadable")
    return Page(servers, cursor or None)


def _name(entry: Any) -> str | None:
    server = entry.get("server") if isinstance(entry, dict) else None
    name = server.get("name") if isinstance(server, dict) else None
    return name if isinstance(name, str) and _NAME.fullmatch(name) else None


def _listed(name: str, entry: dict[str, Any]) -> Listed | None:
    try:
        server = _Server.model_validate(entry["server"])
        official = _Official.model_validate(entry["_meta"][_META])
    except (KeyError, TypeError, ValidationError):
        return None
    if official.status not in ("active", "deprecated"):
        return None
    for remote in server.remotes or ():
        joined = _address(remote)
        if joined is None:
            continue
        url, host = joined
        return Listed(
            name=name,
            title=text(server.title or "", MAX_TITLE) or name,
            description=text(server.description, MAX_DESCRIPTION),
            version=text(server.version, 60),
            url=url,
            host=host,
            needs_secret=any(h.isRequired or h.isSecret for h in remote.headers or ()),
            status="deprecated" if official.status == "deprecated" else "active",
            published_at=official.publishedAt,
            updated_at=official.updatedAt,
        )
    return None


def _address(remote: _Remote) -> tuple[str, str] | None:
    """Its address, checked as that of a tool server; None: Forge cannot send what it asks."""
    if remote.type != "streamable-http" or "{" in remote.url or "}" in remote.url:
        return None
    if any(h.isRequired and h.name.lower() != "authorization" for h in remote.headers or ()):
        return None
    try:
        host = (urlsplit(remote.url).hostname or "").encode("idna").decode("ascii")
        url = check_url(remote.url, [host])
    except (ValueError, UnicodeError, ApiError):
        return None
    return str(url), host


def text(value: str, limit: int) -> str:
    """One line, without a control character nor one that changes the direction of a text."""
    line = _CONTROL.sub(" ", value.encode("utf-8", "ignore").decode("utf-8")).strip()
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
