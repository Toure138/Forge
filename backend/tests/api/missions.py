"""What the API tests of the Missions share (spec 033): a fake model that prepares, reads and
writes, and the browser's side of a Mission."""

from collections.abc import Callable
from typing import Any

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.method.variables import VARIABLES_PROMPT
from app.agents.mission.prompts import (
    CALLS_PROMPT,
    EMAILS_PROMPT,
    OPINION_PROMPT,
    PREPARE_PROMPT,
    PREPARE_SERVICES_PROMPT,
    PREPARE_WEB_PROMPT,
    PREPARE_WEB_SERVICES_PROMPT,
    READ_PROMPT,
    RECIPE_PROMPT,
    REVISE_PROMPT,
    WRITE_PROMPT,
)
from tests.agents.missions import THREE, answer, called, prepared, writer
from tests.api.analyst import GEMINI, data_of, events_of
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.models import FakeModels
from tests.web.sites import FakeEngine, Sites

REQUEST = "Compare les préavis de nos contrats"
SETTINGS = {"missions_enabled": True}
USAGE = (1_000, 100)
STAGES = {
    PREPARE_PROMPT: "prepare",
    PREPARE_WEB_PROMPT: "prepare",
    READ_PROMPT: "read",
    RECIPE_PROMPT: "recipe",
    WRITE_PROMPT: "write",
    PREPARE_SERVICES_PROMPT: "prepare",
    PREPARE_WEB_SERVICES_PROMPT: "prepare",
    CALLS_PROMPT[:200]: "calls",
    REVISE_PROMPT[:200]: "revise",  # it tells how many documents are left
    OPINION_PROMPT: "opinion",
    VARIABLES_PROMPT: "variables",
    EMAILS_PROMPT: "emails",
}
Step = Callable[[list[BaseMessage]], AIMessage | str]


def planned(messages: list[BaseMessage]) -> AIMessage:
    """Search « préavis », read, write."""
    return prepared(answer(tasks=[THREE[0] | {"instructions": "préavis"}, *THREE[1:]]))


def unchanged(messages: list[BaseMessage]) -> str:
    """No revision that can be read."""
    return "Rien à changer"


def content(messages: list[BaseMessage]) -> AIMessage:
    """An opinion without any doubt."""
    return called("Opinion", doubts=[])


class MissionWorker:
    """The reply of a fake model (`FakeModels(default=MissionWorker(...))`), by the step it is asked
    for; `stages`: those steps, in order."""

    def __init__(self, **steps: Step) -> None:
        self.steps: dict[str, Step] = {
            "prepare": planned,
            "read": writer,
            "write": writer,
            "revise": unchanged,
            "opinion": content,
            **steps,
        }
        self.stages: list[str] = []

    def __call__(self, messages: list[BaseMessage]) -> AIMessage | str:
        asked = str(messages[0].content)
        stage = STAGES.get(asked) or STAGES[asked[:200]]
        self.stages.append(stage)
        return self.steps[stage](messages)


def working(**steps: Step) -> FakeModels:
    return FakeModels(default=MissionWorker(**steps), usage=USAGE)


def desk_of(
    world: World,
    models: FakeModels,
    person: Person | None = None,
    **settings: Any,
) -> TestClient:
    """The browser of `person` (Carole), in Acme, where the Missions are on."""
    return world.client_as(
        person or world.carole, world.acme, models=models, settings=SETTINGS | settings
    )


def open_the_web(world: World, app: Any, engine: FakeEngine, sites: Sites) -> None:
    """Acme allows it, and `app` has a search engine and sites that do not exist (spec 037)."""
    world.execute(
        world.acme, "UPDATE organizations SET web_enabled = true WHERE id = %s", world.acme
    )
    app.state.web_engine, app.state.web_fetcher = engine, sites.fetcher


def ask(
    client: TestClient, *bases: KnowledgeBase, message: str = REQUEST, **body: Any
) -> httpx.Response:
    if bases:
        body["knowledge_base_ids"] = [str(kb.id) for kb in bases]
    return client.post("/api/agents/mission/stream", json={"message": message, **body})


def plan_of(client: TestClient, *bases: KnowledgeBase, **body: Any) -> dict[str, Any]:
    """The Mission that a request gives, waiting for its approval."""
    mission = data_of(events_of(ask(client, *bases, **body)), "mission")
    assert mission["status"] == "pending", mission
    return mission


def approve(client: TestClient, mission: dict[str, Any], offer: str | None = None) -> Any:
    """The person approves `mission` as it was shown."""
    path = f"/api/missions/{mission['mission_id']}/approve"
    return client.post(path, json={"offer": offer or mission["offer"]["fingerprint"]})


def zone(messages: list[BaseMessage], tag: str) -> str:
    """What the user message holds in a zone."""
    return str(messages[1].content).split(f"<{tag}>")[1].split(f"</{tag}>")[0].strip()


def code(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


__all__ = ["GEMINI", "data_of", "events_of"]
