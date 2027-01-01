"""What the API tests of the Analyst share (spec 012, T017 to T022): a fake model that does the
work of each step, and the browser's side of an analysis."""

import asyncio
import json
import re
import uuid
from collections.abc import Callable, Sequence
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.analyst.prompts import SELECT_PROMPT, UNDERSTAND_PROMPT
from app.agents.blocks.prompts import READ_PROMPT, WRITE_PROMPT
from tests.agents.bench import noted, sent
from tests.api.test_conversations import sse_events
from tests.api.test_model_usage_log import WAIT_SECONDS
from tests.api.test_rag_agent import asgi_scope
from tests.db.conftest import DEFAULT_MODEL_ID, set_context
from tests.factories import KnowledgeBase, Person, World

CLAUDE = DEFAULT_MODEL_ID
GEMINI = "google_genai:gemini-test"
REQUEST = "Compare les préavis de nos contrats"
UNDERSTANDING = "Comparer les préavis des contrats"
GEMINI_REF = {"id": GEMINI, "display_name": "Gemini (test)", "provider": "google_genai"}

STAGES = {
    UNDERSTAND_PROMPT: "understand",
    SELECT_PROMPT: "select",
    READ_PROMPT: "read",
    WRITE_PROMPT: "write",
}
Events = list[tuple[str, dict[str, Any]]]
Step = Callable[[list[BaseMessage]], AIMessage | str]


def called(tool: str, **args: Any) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": tool, "args": args, "id": "c1"}])


def understand(messages: list[BaseMessage]) -> AIMessage:
    return called("ProposeSearches", understanding=UNDERSTANDING, searches=["préavis"])


def choose_all(messages: list[BaseMessage]) -> AIMessage:
    numbers = re.findall(r'<document number="(d\d+)"', sent(messages))
    return called("ChooseDocuments", documents=numbers)


def write_all(messages: list[BaseMessage]) -> str:
    """A result that cites every note."""
    cited = re.findall(r"\[[0-9a-f]{8}\]", str(messages[-1].content))
    return "# Préavis\n" + "\n".join(f"- Trois mois {short}" for short in cited)


class Worker:
    """The reply of a fake model (`FakeModels(default=Worker(...))`), by the step it is asked for;
    `stages`: those steps, in order."""

    def __init__(self, **steps: Step) -> None:
        self.steps: dict[str, Step] = {
            "understand": understand,
            "select": choose_all,
            "read": noted,
            "write": write_all,
            **steps,
        }
        self.stages: list[str] = []

    def __call__(self, messages: list[BaseMessage]) -> AIMessage | str:
        stage = STAGES[str(messages[0].content)]
        self.stages.append(stage)
        return self.steps[stage](messages)


def allow(
    world: World,
    *allowed: str,
    confidential: Sequence[str] = (),
    org: uuid.UUID | None = None,
) -> None:
    """The models of the organization (Acme), the first one being its default."""
    world.execute(
        org or world.acme,
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s,"
        " confidential_model_ids = %s WHERE id = %s",
        list(allowed),
        allowed[0],
        list(confidential),
        org or world.acme,
    )


def ask(
    client: TestClient,
    *bases: KnowledgeBase,
    message: str = REQUEST,
    path: str = "stream",
    **body: Any,
) -> httpx.Response:
    if bases:
        body["knowledge_base_ids"] = [str(kb.id) for kb in bases]
    return client.post(f"/api/agents/analyst/{path}", json={"message": message, **body})


def approve(client: TestClient, plan: dict[str, Any], *without: str) -> httpx.Response:
    """The person approves `plan`, some documents (by identifier) removed."""
    kept = [d["document_id"] for d in plan["documents"] if d["document_id"] not in without]
    path = f"/api/analyses/{plan['analysis_id']}/approve"
    return client.post(path, json={"document_ids": kept})


def events_of(response: httpx.Response) -> Events:
    assert response.status_code == 200, response.text
    return sse_events(response.text)


def names(events: Events) -> list[str]:
    """The events, a step by the name of the step."""
    return [data["step"] if name == "step" else name for name, data in events]


def data_of(events: Events, name: str) -> dict[str, Any]:
    (found,) = [data for event, data in events if event == name]
    return found


def runs(world: World) -> list[dict[str, Any]]:
    """The runs and the decisions of the usage log of Acme, in order."""
    return [
        {"action": e["action"], "outcome": e["outcome"], "by": e["actor_user_id"], **e["details"]}
        for e in world.audit(world.acme)
        if e["action"] in ("agent.run", "agent.plan_decided")
    ]


def rows(world: World, table: str, person: Person | None = None) -> list[dict[str, Any]]:
    """The rows of `table` that `person` (Carole) sees in Acme."""
    set_context(world.conn, org=world.acme, user=(person or world.carole).id)
    cursor = world.conn.execute(f"SELECT * FROM {table}")  # type: ignore[arg-type]
    columns = [column.name for column in cursor.description or ()]
    found = [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
    world.conn.commit()
    return found


class Page:
    """What a person's page does without waiting for the answer: a request, straight through ASGI,
    whose messages can be read as they come, and which can be closed. The lifespan of `app` runs."""

    def __init__(
        self,
        app: FastAPI,
        world: World,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        person: Person | None = None,
        method: str = "POST",
        on_message: Callable[[dict[str, Any]], None] = lambda message: None,
    ) -> None:
        content = json.dumps(body or {}).encode()
        self.app, self._content, self._on_message = app, content, on_message
        self._scope = asgi_scope(world, person or world.carole, path, content, method)
        self.messages: list[dict[str, Any]] = []
        self.closed = asyncio.Event()  # by the person
        self.over = asyncio.Event()  # for the server

    @property
    def text(self) -> str:
        return b"".join(message.get("body", b"") for message in self.messages).decode()

    @property
    def status(self) -> int:
        return int(self.messages[0]["status"])

    @property
    def events(self) -> Events:
        return sse_events(self.text)

    async def read(self) -> "Page":
        """The whole answer, or what came before the page was closed."""
        asked = False

        async def receive() -> dict[str, Any]:
            nonlocal asked
            if not asked:
                asked = True
                return {"type": "http.request", "body": self._content, "more_body": False}
            await self.closed.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            self._on_message(message)
            self.messages.append(message)

        try:
            await asyncio.wait_for(self.app(self._scope, receive, send), timeout=WAIT_SECONDS)
        finally:
            self.over.set()
        return self


def leave(world: World, kb: KnowledgeBase, person: Person) -> None:
    """The person loses `kb`."""
    world.execute(
        kb.organization_id,
        "DELETE FROM knowledge_base_members"
        " WHERE organization_id = %s AND knowledge_base_id = %s AND user_id = %s",
        kb.organization_id,
        kb.id,
        person.id,
    )
