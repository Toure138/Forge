"""The search of a tool at Hugging Face: what is sent, what is kept (spec 062, T001; AC-2, AC-3,
AC-5). The answer is the one read on 2027-01-01, shortened."""

import json
from typing import Any

import httpx
import pytest

from app.registry.discovery import HOST, MAX_BYTES, Discovery, Found, read_found
from app.registry.reading import RegistryError
from tests.fakes.resolver import FakeResolver

URL = "https://someone-translate.hf.space/gradio_api/mcp/"


def entry(url: str = URL, **metadata: Any) -> dict[str, Any]:
    return {
        "identifier": "urn:air:huggingface.co:spaces/someone/translate:mcp",
        "displayName": "Translate MCP Server",
        "description": "Translate text\nbetween languages",
        "type": "application/mcp-server-card+json",
        "url": "https://huggingface-hf-discover.hf.space/mcp/huggingface/someone/translate/server.json",
        "score": 61,
        "metadata": {"spaceId": "someone/translate", "runtimeStage": "RUNNING", "mcpUrl": url}
        | metadata,
    }


def page(*entries: Any) -> bytes:
    return json.dumps({"results": list(entries), "pageToken": "x"}).encode()


class Service:
    def __init__(self, status: int = 200, content: bytes = b"") -> None:
        self.status, self.content = status, content or page(entry())
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def answer(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(
                self.status, content=self.content, headers={"Location": "https://elsewhere.test"}
            )

        return httpx.MockTransport(answer)

    def client(self, address: str = "8.8.8.8") -> Discovery:
        return Discovery(resolver=FakeResolver({HOST: [address]}), transport=self.transport)


async def test_only_the_words_are_sent() -> None:
    """AC-2: to the address that was checked, with no cookie, no token and no name."""
    service = Service()
    [found] = await service.client().search("traduire un texte")
    assert found == Found(
        name="someone/translate",
        title="Translate",
        description="Translate text between languages",
        url=URL,
        host="someone-translate.hf.space",
    )
    [request] = service.requests
    assert request.url.host == "8.8.8.8" and request.headers["Host"] == HOST
    assert json.loads(request.content) == {
        "query": {
            "text": "traduire un texte",
            "filter": {"type": ["application/mcp-server-card+json"]},
        },
        "federation": "none",
        "pageSize": 20,
    }
    assert set(request.headers) == {"host", "user-agent", "content-type", "content-length"}


@pytest.mark.parametrize(
    "url",
    [
        "http://someone-translate.hf.space/mcp",
        "https://elsewhere.example.com/mcp",
        "https://hf.space.example.com/mcp",
        "https://someone-translate.hf.space:8443/mcp",
        "https://me:secret@someone-translate.hf.space/mcp",
        "https://someone-translate.hf.space/mcp?key=1",
        "https://127.0.0.1/mcp",
        "javascript:alert(1)",
    ],
)
def test_another_address_is_left_out(url: str) -> None:
    """AC-3."""
    assert read_found(page(entry(url), entry())) == read_found(page(entry()))


def test_what_cannot_be_used_is_left_out() -> None:
    """AC-3: stopped, a skill, a strange name; the same address is there once."""
    skill = entry() | {"type": "application/agent-skills+md"}
    others = [
        entry(runtimeStage="SLEEPING"),
        skill,
        entry(spaceId="../../admin"),
        entry(spaceId=None),
        "text",
        {},
    ]
    assert read_found(page(*others)) == []
    assert len(read_found(page(entry(), entry()))) == 1


@pytest.mark.parametrize(
    ("service", "address", "problem"),
    [
        (Service(500), "8.8.8.8", "unreachable"),
        (Service(302), "8.8.8.8", "unreachable"),
        (Service(content=b"<html>"), "8.8.8.8", "unreadable"),
        (Service(content=b'{"results": {}}'), "8.8.8.8", "unreadable"),
        (Service(content=b" " * (MAX_BYTES + 1)), "8.8.8.8", "too_large"),
        (Service(), "10.0.0.1", "unreachable"),
    ],
)
async def test_a_failure_is_one_closed_word(service: Service, address: str, problem: str) -> None:
    """AC-5: no redirection is followed, and a private address is never joined."""
    with pytest.raises(RegistryError) as failure:
        await service.client(address).search("traduire")
    assert failure.value.problem == problem
    assert len(service.requests) == (0 if address == "10.0.0.1" else 1)
