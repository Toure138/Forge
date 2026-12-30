"""What the API tests of a discussion with « Forge » share (spec 040): one fake model that does the
work of every mode, and the browser's side of a message."""

import re
from collections.abc import Callable
from typing import Any, Final

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.rag.prompts import CONTEXTUALIZE_PROMPT, SYSTEM_PROMPT
from tests.api.analyst import STAGES as ANALYST_STAGES
from tests.api.analyst import Events, Worker, data_of, events_of
from tests.api.missions import MissionWorker, open_the_web  # noqa: F401
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.models import FakeModels

AGENTS: Final = {
    "direct": "assistant",
    "question": "rag",
    "analysis": "analyst",
    "mission": "mission",
}
Step = Callable[[list[BaseMessage]], AIMessage | str]


def cite_all(messages: list[BaseMessage]) -> str:
    """An answer that cites every passage given, or none."""
    found = re.findall(r'<passage id="([0-9a-f]{8})"', str(messages[-1].content))
    return "Trois mois " + "".join(f"[{one}]" for one in found)


class ForgeWorker:
    """The reply of a fake model, by the agent that asks. `seen`: what each mode was sent."""

    def __init__(self, direct: Step | None = None, question: Step = cite_all) -> None:
        self.direct = direct or (lambda messages: "Bonjour, je suis là.")
        self.question = question
        self.analyst, self.mission = Worker(), MissionWorker()
        self.seen: list[tuple[str, list[BaseMessage]]] = []

    def __call__(self, messages: list[BaseMessage]) -> AIMessage | str:
        asked = str(messages[0].content)
        if asked in ANALYST_STAGES:
            self.seen.append(("analysis", messages))
            return self.analyst(messages)
        if asked.startswith(SYSTEM_PROMPT):
            self.seen.append(("question", messages))
            return self.question(messages)
        if asked == CONTEXTUALIZE_PROMPT:
            self.seen.append(("rewording", messages))
            return "préavis"
        try:
            reply = self.mission(messages)
        except KeyError:  # the instructions of the assistant are deepagents' too
            self.seen.append(("direct", messages))
            return self.direct(messages)
        self.seen.append(("mission", messages))
        return reply

    def last(self, mode: str) -> str:
        """All that the last call of this mode was sent, its instructions aside."""
        sent = [messages for seen, messages in self.seen if seen == mode][-1]
        return "\n".join(str(message.text) for message in sent[1:])


def desk_of(
    world: World, worker: ForgeWorker, person: Person | None = None, **settings: Any
) -> TestClient:
    return world.client_as(
        person or world.carole,
        world.acme,
        models=FakeModels(default=worker, usage=(1_000, 100)),
        settings={"missions_enabled": True, "missions_verify": False} | settings,
    )


def send(
    client: TestClient,
    mode: str,
    message: str,
    *,
    thread: str | None = None,
    bases: list[KnowledgeBase] | None = None,
    **body: Any,
) -> httpx.Response:
    """A message to « Forge » in this mode, a second after what came before; `bases` None: those of
    the discussion."""
    client.app.state.clock.advance(seconds=1)  # type: ignore[attr-defined]
    if thread is not None:
        body["thread_id"] = thread
    if bases is not None:
        body["knowledge_base_ids"] = [str(kb.id) for kb in bases]
    return client.post(
        f"/api/agents/{AGENTS[mode]}/stream", json={"message": message, "forge": True, **body}
    )


def said(client: TestClient, mode: str, message: str, **more: Any) -> tuple[str, Events]:
    """The discussion that the message went to, and its events."""
    events = events_of(send(client, mode, message, **more))
    assert not [data for name, data in events if name == "error"], events
    return data_of(events, "metadata")["thread_id"], events


def ask_agent(client: TestClient, agent: Any, message: str, **body: Any) -> httpx.Response:
    client.app.state.clock.advance(seconds=1)  # type: ignore[attr-defined]
    return client.post(
        f"/api/configured-agents/{agent.id}/stream",
        json={"message": message, "forge": True, **body},
    )


def view_of(client: TestClient, thread: str) -> dict[str, Any]:
    response = client.get(f"/api/conversations/{thread}")
    assert response.status_code == 200, response.text
    view: dict[str, Any] = response.json()
    return view


def chosen(client: TestClient, message: str, **body: Any) -> httpx.Response:
    return client.post("/api/choices", json={"message": message, "forge": True, **body})
