"""Minimal streamable HTTP MCP client (spec 024 P3), with no client capabilities."""

import asyncio
import json
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import AsyncExitStack
from types import TracebackType
from typing import Any, Literal, Self

import httpx
from pydantic import SecretStr

from app.tool_servers.limits import ToolLimits
from app.tool_servers.network import Resolver, ToolServerError, open_pinned_client, resolve_host

PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_VERSIONS = frozenset({"2025-03-26", "2025-06-18", PROTOCOL_VERSION})


def _decode(data: bytes) -> dict[str, Any]:
    try:
        value = json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
        # JSON escape sequences may hide unpaired surrogates, which cannot be stored as UTF-8.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise ToolServerError("unreadable") from None
    if not isinstance(value, dict):
        raise ToolServerError("unreadable")
    return value


def _reject_constant(value: str) -> None:
    raise ValueError("Invalid JSON constant")


def _matches(message: dict[str, Any], request_id: int) -> bool:
    return (
        message.get("jsonrpc") == "2.0"
        and type(message.get("id")) is int
        and message["id"] == request_id
        and "method" not in message
    )


async def _bounded_chunks(response: httpx.Response, limit: int) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > limit:
            raise ToolServerError("too_large")
        yield chunk


async def _read_json(response: httpx.Response, request_id: int, limit: int) -> dict[str, Any]:
    data = bytearray()
    async for chunk in _bounded_chunks(response, limit):
        data.extend(chunk)
    message = _decode(bytes(data))
    if not _matches(message, request_id):
        raise ToolServerError("unreadable")
    return message


async def _read_sse(response: httpx.Response, request_id: int, limit: int) -> dict[str, Any]:
    buffer = bytearray()
    data: list[bytes] = []
    async for chunk in _bounded_chunks(response, limit):
        buffer.extend(chunk)
        while (end := buffer.find(b"\n")) != -1:
            line = bytes(buffer[:end]).removesuffix(b"\r")
            del buffer[: end + 1]
            if line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
            elif line == b"" and data:
                message = _decode(b"\n".join(data))
                data.clear()
                if _matches(message, request_id):
                    return message
    raise ToolServerError("unreadable")


class ToolServerSession:
    """One usage, one pinned DNS resolution, one handshake; no automatic retry."""

    def __init__(
        self,
        url: str,
        allowed_hosts: Sequence[str],
        *,
        secret: SecretStr | None = None,
        resolver: Resolver = resolve_host,
        inner: httpx.AsyncBaseTransport | None = None,
        limits: ToolLimits | None = None,
    ) -> None:
        self._url = url
        self._allowed_hosts = tuple(allowed_hosts)
        self._secret = secret
        self._resolver = resolver
        self._inner = inner
        self._limits = limits if limits is not None else ToolLimits()
        self._stack = AsyncExitStack()
        self._client: httpx.AsyncClient | None = None
        self._version: str | None = None
        self._session_id: str | None = None
        self._next_id = 1
        self._declared: frozenset[str] = frozenset()

    async def __aenter__(self) -> Self:
        await self._stack.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._stack.__aexit__(exc_type, exc, traceback)

    async def _initialize(self) -> None:
        if self._version is not None:
            return
        if self._client is not None:
            raise ToolServerError("incompatible")
        self._client = await self._stack.enter_async_context(
            open_pinned_client(
                self._url,
                self._allowed_hosts,
                resolver=self._resolver,
                inner=self._inner,
            )
        )
        result = await self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "Forge", "version": "1"},
            },
        )
        version = result.get("protocolVersion")
        if not isinstance(version, str) or version not in SUPPORTED_VERSIONS:
            raise ToolServerError("incompatible")
        self._version = version
        declared = result.get("capabilities")
        self._declared = frozenset(declared) if isinstance(declared, dict) else frozenset()
        try:
            await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"}, None)
        except BaseException:
            self._version = None
            raise

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "Forge",
        }
        if self._version is not None:
            headers["MCP-Protocol-Version"] = self._version
        if self._session_id is not None:
            headers["Mcp-Session-Id"] = self._session_id
        if self._secret is not None:
            headers["Authorization"] = "Bearer " + self._secret.get_secret_value()
        return headers

    async def _send(self, payload: dict[str, Any], request_id: int | None) -> dict[str, Any]:
        assert self._client is not None
        try:
            request = httpx.Request("POST", self._url, headers=self._headers(), json=payload)
            response = await self._client.send(request, stream=True)
            try:
                if response.status_code in (401, 403):
                    raise ToolServerError("unauthorized")
                if not 200 <= response.status_code < 300:
                    raise ToolServerError("refused")
                if request_id is None:
                    return {}
                if payload["method"] == "initialize":
                    session_id = response.headers.get("Mcp-Session-Id")
                    if session_id is not None:
                        if not re.fullmatch(r"[\x21-\x7e]{1,4096}", session_id):
                            raise ToolServerError("unreadable")
                        self._session_id = session_id
                media_type = (
                    response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                )
                limit = self._limits.max_response_bytes
                if media_type == "application/json":
                    message = await _read_json(response, request_id, limit)
                elif media_type == "text/event-stream":
                    message = await _read_sse(response, request_id, limit)
                else:
                    raise ToolServerError("unreadable")
                result = message.get("result")
                if "error" in message or not isinstance(result, dict):
                    raise ToolServerError("unreadable")
                return result
            finally:
                await response.aclose()
        except httpx.TimeoutException:
            raise ToolServerError("timeout") from None
        except (httpx.DecodingError, ValueError, UnicodeError, RecursionError):
            raise ToolServerError("unreadable") from None
        except (httpx.HTTPError, OSError):
            raise ToolServerError("unreachable") from None

    async def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        return await self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}, request_id
        )

    async def _listed(self, what: Literal["tools", "resources", "prompts"]) -> list[dict[str, Any]]:
        """Page after page, `max_tools` at most."""
        found: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(self._limits.max_pages):
            page = await self._rpc(f"{what}/list", {"cursor": cursor} if cursor is not None else {})
            entries = page.get(what)
            if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
                raise ToolServerError("unreadable")
            found.extend(entries[: self._limits.max_tools - len(found)])
            cursor = page.get("nextCursor")
            if len(found) == self._limits.max_tools or cursor is None:
                break
            if not isinstance(cursor, str):
                raise ToolServerError("unreadable")
        return found

    async def list_tools(self) -> list[dict[str, Any]]:
        try:
            async with asyncio.timeout(self._limits.list_timeout):
                await self._initialize()
                return await self._listed("tools")
        except TimeoutError:
            raise ToolServerError("timeout") from None

    async def count(self, what: Literal["resources", "prompts"]) -> int | None:
        """How many it declares (spec 054, FR-12), 100 at most, whose content is never read; None:
        it declares none, or does not say. After `list_tools`."""
        if what not in self._declared:
            return None
        try:
            async with asyncio.timeout(self._limits.list_timeout):
                return len(await self._listed(what))
        except (TimeoutError, ToolServerError):
            return None

    async def call_tool(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        try:
            async with asyncio.timeout(self._limits.call_timeout):
                await self._initialize()
                return await self._rpc("tools/call", {"name": name, "arguments": dict(arguments)})
        except TimeoutError:
            raise ToolServerError("timeout") from None
