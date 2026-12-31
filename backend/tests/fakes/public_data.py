"""A made-up data.gouv.fr over an injected HTTPX transport: its MCP server and its files. The texts
have the shape of those of the real one (version 1.30.0, read on 2026-12-31)."""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.core.clock import Clock
from app.public_data.client import LIMITS, TOOLS, PublicData
from app.tool_servers.limits import ToolLimits
from tests.fakes.resolver import FakeResolver

DATASET = "5f0a1b2c3d4e5f6a7b8c9d0e"
CSV = "11111111-2222-4333-8444-555555555555"
AWAY = "66666666-2222-4333-8444-555555555555"
ZIP = "77777777-2222-4333-8444-555555555555"
FILES = "https://static.data.gouv.fr/resources/marches/2026"
SEARCHED = f"""Found 12 dataset(s) for query: 'marchés'
Page 1 of results:

1. Marchés de plein air
   ID: {DATASET}
   Description: Les marchés et leurs places...
   Organization: Ville de Démonstration
   Tags: commerce, marche
   Resources: 3
   URL: https://www.data.gouv.fr/datasets/marches-de-plein-air
"""
ABOUT = f"""Dataset Information: Marchés de plein air

ID: {DATASET}
Slug: marches-de-plein-air
URL: https://www.data.gouv.fr/datasets/marches-de-plein-air/

Full description: Les marchés et leurs places.
Mis à jour chaque année....

Organization: Ville de Démonstration
  Organization ID: 534fff8da3a7292c64a77eee

Tags: commerce, marche

Resources: 3 file(s)

Created: 2023-11-27T13:16:13.092000+00:00
Last updated: 2026-08-11T12:37:53.751000+00:00

License: lov2
Update frequency: annual"""
LISTED = f"""Resources in dataset: Marchés de plein air
Dataset ID: {DATASET}
Total resources: 3

1. marches-2026.csv
   Resource ID: {CSV}
   Format: csv
   Size: 347.5 KB
   MIME type: text/csv
   Type: main
   URL: {FILES}/marches-2026.csv

2. Ailleurs
   Resource ID: {AWAY}
   Format: csv
   URL: https://ville.example.com/marches.csv

3. Archives
   Resource ID: {ZIP}
   Format: zip
   Size: 2.0 GB
   URL: {FILES}/archives.zip
"""
QUERIED = f"""Querying resource: marches-2026.csv
Resource ID: {CSV}
Dataset: Marchés de plein air (ID: {DATASET})

Total rows (Tabular API): 3
Total pages: 1 (page size: 5)
Retrieved: 3 row(s) from page 1
Columns: __id, Marché, Ville, code, Places

Data (3 rows):
  Row 1:
    __id: 1
    Marché: Halles
    Ville, code: Nord 01
    Places: 40
  Row 2:
    __id: 2
    Marché: Quai
    Ville, code: Sud 02
    Places: 25
  Row 3:
    __id: 3
    Marché: Gare
    Ville, code: 
    Places: 35
"""
CONTENT = "Marché;Ville;Places\nHalles;Nord;40\nQuai;Sud;25\nGare;Est;35\n".encode()
Failure = Literal["network", "redirect", "slow", "missing"]


@dataclass
class FakePublicData:
    texts: dict[str, str] = field(
        default_factory=lambda: {
            "search_datasets": SEARCHED,
            "get_dataset_info": ABOUT,
            "list_dataset_resources": LISTED,
            "query_resource_data": QUERIED,
        }
    )
    files: dict[str, bytes] = field(
        default_factory=lambda: {"/resources/marches/2026/marches-2026.csv": CONTENT}
    )
    tools: frozenset[str] = TOOLS
    failure: Failure | None = None  # of the service
    file_failure: Failure | None = None
    delay: float = 1.0
    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # the calls of tools
    requests: list[httpx.Request] = field(default_factory=list)
    resolver: FakeResolver = field(
        default_factory=lambda: FakeResolver(
            {"mcp.data.gouv.fr": ["8.8.8.8"], "static.data.gouv.fr": ["8.8.4.4"]}
        )
    )

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        failure = self.failure if request.method == "POST" else self.file_failure
        if failure == "network":
            raise httpx.ConnectError("fake failure", request=request)
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://elsewhere.example.com/"})
        if failure == "missing":
            return httpx.Response(404)
        if failure == "slow":
            await asyncio.sleep(self.delay)
        if request.method == "GET":
            content = self.files.get(request.url.path)
            return httpx.Response(404) if content is None else httpx.Response(200, content=content)
        payload = json.loads(request.content)
        method = payload["method"]
        result: dict[str, Any] = {}
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"tools": [{"name": name} for name in sorted(self.tools)]}
        else:
            asked = payload["params"]
            self.sent.append((asked["name"], asked["arguments"]))
            result = {"content": [{"type": "text", "text": self.texts[asked["name"]]}]}
        message = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result})
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=f"event: message\ndata: {message}\n\n".encode(),
        )


def source_of(fake: FakePublicData, clock: Clock, limits: ToolLimits = LIMITS) -> PublicData:
    return PublicData(clock, resolver=fake.resolver, transport=fake.transport, limits=limits)
