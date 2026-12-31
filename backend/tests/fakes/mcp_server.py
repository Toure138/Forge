"""Fake MCP over an injected HTTPX transport, never an actual network server."""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

HOST = "tools.example.com"
URL = f"https://{HOST}/mcp"
SEARCH = {"name": "search", "description": "Search tickets", "inputSchema": {"type": "object"}}
Failure = Literal["network", "redirect", "unauthorized", "unreadable", "large", "slow"]


@dataclass
class FakeMcpServer:
    protocol_version: str = "2025-11-25"
    session_id: str = "fake-session"
    pages: list[list[dict[str, Any]]] = field(default_factory=lambda: [[SEARCH.copy()]])
    tool_result: dict[str, Any] = field(
        default_factory=lambda: {"content": [{"type": "text", "text": "Found"}]}
    )
    stream: bool = False
    server_requests: bool = False
    failures: dict[str, Failure] = field(default_factory=dict)
    delay: float = 1.0
    # Spec 054: names, page after page; declared only when there are some.
    resources: list[list[str]] = field(default_factory=list)
    prompts: list[list[str]] = field(default_factory=list)
    requests: list[tuple[httpx.Headers, dict[str, Any]]] = field(default_factory=list)
    requested_hosts: list[str] = field(default_factory=list)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        self.requests.append((request.headers, payload))
        self.requested_hosts.append(request.url.host)
        method = payload.get("method")
        failure = self.failures.get(method)
        if failure == "network":
            raise httpx.ConnectError("fake failure", request=request)
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://elsewhere.example.com/mcp"})
        if failure == "unauthorized":
            return httpx.Response(401)
        if failure == "unreadable":
            return httpx.Response(
                200, headers={"Content-Type": "application/json"}, content=b"not-json"
            )
        if failure == "large":
            return httpx.Response(
                200,
                headers={"Content-Type": "application/json"},
                content=b"x" * (2 * 1024 * 1024 + 1),
            )
        if failure == "slow":
            await asyncio.sleep(self.delay)
        headers = {}
        if method == "initialize":
            headers["Mcp-Session-Id"] = self.session_id
            capabilities: dict[str, Any] = {"tools": {}}
            capabilities |= {k: {} for k in ("resources", "prompts") if getattr(self, k)}
            result = {"protocolVersion": self.protocol_version, "capabilities": capabilities}
        elif method == "notifications/initialized":
            return httpx.Response(202)
        elif method == "tools/list":
            page = int(payload.get("params", {}).get("cursor", "0"))
            result = {"tools": self.pages[page]}
            if page + 1 < len(self.pages):
                result["nextCursor"] = str(page + 1)
        elif method in ("resources/list", "prompts/list"):
            what = method.split("/")[0]
            pages = getattr(self, what)
            page = int(payload.get("params", {}).get("cursor", "0"))
            result = {what: [{"name": name} for name in pages[page]]}
            if page + 1 < len(pages):
                result["nextCursor"] = str(page + 1)
        elif method == "tools/call":
            result = self.tool_result
        else:
            return httpx.Response(400)
        response = {"jsonrpc": "2.0", "id": payload["id"], "result": result}
        if not self.stream:
            return httpx.Response(200, headers=headers, json=response)
        headers["Content-Type"] = "text/event-stream"
        messages = []
        if self.server_requests:
            messages.extend(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": payload["id"],
                        "method": "sampling/createMessage",
                        "params": {},
                    },
                    {"jsonrpc": "2.0", "id": 9999, "method": "elicitation/create"},
                    {"jsonrpc": "2.0", "method": "notifications/message"},
                    {"jsonrpc": "2.0", "id": 9999, "result": {"unexpected": True}},
                ]
            )
        messages.append(response)
        content = "".join(
            f"event: message\ndata: {json.dumps(message)}\n\n" for message in messages
        )
        return httpx.Response(200, headers=headers, content=content.encode())
