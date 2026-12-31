"""The official MCP server of data.gouv.fr, on behalf of a person (spec 051, plan P1; ADR-0040).

Four of its tools only, all read-only. What is sent is the words that the person typed, or an
identifier that the service gave: nothing of a discussion, of a document nor of who asks. No model
reaches this module.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any, Final

import httpx

from app.core.clock import Clock
from app.public_data import download, reading
from app.public_data.reading import Dataset, Found, Preview, PublicDataError, PublicFile
from app.tool_servers.client import ToolServerSession
from app.tool_servers.limits import ToolLimits
from app.tool_servers.network import Resolver, ToolServerError, resolve_host

HOSTS: Final = ("mcp.data.gouv.fr",)
ADDRESS: Final = f"https://{HOSTS[0]}/mcp"
TOOLS: Final = frozenset(
    {"search_datasets", "get_dataset_info", "list_dataset_resources", "query_resource_data"}
)
PAGE_SIZE: Final = 10
PREVIEW_ROWS: Final = 5
STATUS_KEPT: Final = timedelta(seconds=60)
MOST_AT_ONCE: Final = 4
LIMITS: Final = ToolLimits(call_timeout=20)


class PublicData:
    def __init__(
        self,
        clock: Clock,
        *,
        resolver: Resolver = resolve_host,
        transport: Callable[[], httpx.AsyncBaseTransport] = download.real_transport,
        limits: ToolLimits = LIMITS,
    ) -> None:
        self._clock, self._resolver, self._transport = clock, resolver, transport
        self._limits = limits
        self._places = asyncio.Semaphore(MOST_AT_ONCE)
        self._checking = asyncio.Lock()
        self._status: tuple[datetime, bool] | None = None

    async def answers(self) -> bool:
        """Whether the service answers and has the tools that Forge uses; kept for a minute."""
        async with self._checking:
            now = self._clock.now()
            if self._status is not None and now - self._status[0] < STATUS_KEPT:
                return self._status[1]
            try:
                async with self._session() as session:
                    names = {tool.get("name") for tool in await session.list_tools()}
                ready = names >= TOOLS
            except PublicDataError:
                ready = False
            self._status = (now, ready)
            return ready

    async def search(self, words: str, page: int) -> Found:
        async with self._session() as session:
            return reading.searched(
                await _text(
                    session,
                    "search_datasets",
                    {"query": words, "page": page, "page_size": PAGE_SIZE},
                )
            )

    async def dataset(self, dataset_id: str) -> tuple[Dataset, tuple[PublicFile, ...]]:
        async with self._session() as session:
            asked = {"dataset_id": dataset_id}
            about = reading.dataset(await _text(session, "get_dataset_info", asked))
            files = reading.files(await _text(session, "list_dataset_resources", asked))
        if about.id != dataset_id:
            raise PublicDataError("unreachable")
        return about, files

    async def preview(self, file_id: str) -> Preview | None:
        async with self._session() as session:
            return reading.preview(
                await _text(
                    session,
                    "query_resource_data",
                    {"resource_id": file_id, "page_size": PREVIEW_ROWS},
                )
            )

    @asynccontextmanager
    async def file(self, address: str | None) -> AsyncIterator[AsyncIterator[bytes]]:
        async with (
            self._places,
            download.opened(address, resolver=self._resolver, transport=self._transport) as chunks,
        ):
            yield chunks

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[ToolServerSession]:
        try:
            async with (
                self._places,
                ToolServerSession(
                    ADDRESS,
                    HOSTS,
                    resolver=self._resolver,
                    inner=self._transport(),
                    limits=self._limits,
                ) as session,
            ):
                yield session
        except ToolServerError as error:
            raise PublicDataError("timeout" if error.kind == "timeout" else "unreachable") from None


async def _text(session: ToolServerSession, tool: str, arguments: dict[str, Any]) -> str:
    result = await session.call_tool(tool, arguments)
    content = result.get("content")
    if result.get("isError") or not isinstance(content, list) or not content:
        raise PublicDataError("unreachable")
    first = content[0]
    text = first.get("text") if isinstance(first, dict) else None
    if not isinstance(text, str):
        raise PublicDataError("unreachable")
    return text.replace("\r\n", "\n")
