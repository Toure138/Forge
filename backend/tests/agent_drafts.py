"""What the page of an agent does (spec 015): save its draft from what it shows, then publish it."""

import uuid
from typing import Any

import httpx

AGENTS = "/api/configured-agents"
FIELDS = ("name", "description", "instructions", "default_model_id", "suggested_questions")


def shown(client: httpx.Client, agent_id: uuid.UUID | str) -> dict[str, Any]:
    """The agent as its owner reads it."""
    detail = client.get(f"{AGENTS}/{agent_id}")
    assert detail.status_code == 200, detail.text
    body: dict[str, Any] = detail.json()
    return body


def state_of(detail: dict[str, Any]) -> dict[str, Any]:
    draft = detail["draft"]
    return {"version": detail["version"], "revision": draft and draft["revision"]}


def draft_of(detail: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """The body that saves what `detail` shows, with `changes`."""
    content = detail["draft"] or detail
    return (
        state_of(detail)
        | {field: content[field] for field in FIELDS}
        | {"knowledge_base_ids": [base["id"] for base in content["knowledge_bases"]]}
        | changes
    )


def save(client: httpx.Client, agent_id: uuid.UUID | str, **changes: Any) -> httpx.Response:
    body = draft_of(shown(client, agent_id), **changes)
    return client.put(f"{AGENTS}/{agent_id}/draft", json=body)


def publish(client: httpx.Client, agent_id: uuid.UUID | str) -> httpx.Response:
    state = state_of(shown(client, agent_id))
    return client.post(f"{AGENTS}/{agent_id}/publish", json=state)


def change(client: httpx.Client, agent_id: uuid.UUID | str, **changes: Any) -> httpx.Response:
    """The changes saved, then published; the first refusal, if any."""
    saved = save(client, agent_id, **changes)
    return publish(client, agent_id) if saved.is_success else saved
