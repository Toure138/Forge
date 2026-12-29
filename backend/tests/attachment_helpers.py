"""Files attached to a conversation, for the tests of spec 017: added through the API, as a
person does, and read by the worker, as the installation does (fake reader and embedder)."""

import hashlib
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient

from tests.api.test_attachment_checks import headers
from tests.factories import World
from tests.fakes.reader import Answer, FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle

RAG = "/api/agents/rag/attachments"


def add(
    client: TestClient,
    content: bytes,
    name: str = "notes.txt",
    thread: str | None = None,
    *,
    level: str = "standard",
    path: str = RAG,
    **params: Any,
) -> dict[str, Any]:
    """Attach a file: to the conversation `thread`, or to a new one of the agent at `path`."""
    if thread is not None:
        path = f"/api/conversations/{thread}/attachments"
    response = client.post(
        path, params=params, content=content, headers=headers(name, len(content), level)
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def reader(answers: Mapping[bytes, Answer | str]) -> FakeReader:
    """Reads each content as scripted; a plain string is the text of a one-page document."""
    return FakeReader(
        {
            hashlib.sha256(content).hexdigest(): simple_document(answer)
            if isinstance(answer, str)
            else answer
            for content, answer in answers.items()
        }
    )


def read(world: World, answers: Mapping[bytes, Answer | str], **options: Any) -> int:
    """Let the worker read the files waiting. Returns the number of jobs processed."""
    return run_worker_until_idle(world, reader=reader(answers), **options)


def attached(
    world: World,
    client: TestClient,
    text: str,
    name: str = "notes.txt",
    thread: str | None = None,
    **options: Any,
) -> tuple[str, UUID]:
    """A file ready to be searched, whose text is `text`: its conversation and its identifier."""
    content = f"{name}: {text}".encode()
    added = add(client, content, name, thread, **options)
    assert read(world, {content: text}) == 1
    return added["conversation"]["id"], UUID(added["attachment"]["id"])
