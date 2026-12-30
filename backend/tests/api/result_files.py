"""What the tests of the files made from a result share (spec 036): results of the Analyst and of a
Mission, asked by Carole on Contrats, and what a file says once it is opened."""

import io
import re
from typing import Any
from urllib.parse import unquote

import httpx
from docx import Document
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage
from pptx import Presentation

from tests.agents.bench import MAX_TOKENS
from tests.agents.missions import THREE, answer, claims, prepared
from tests.api import analyst
from tests.api.analyst import GEMINI, allow, data_of, events_of
from tests.api.missions import MissionWorker, approve, desk_of, plan_of
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.models import FakeModels

SETTING = "/api/organization/result-files"
FORMATS = {"word": "docx", "slides": "pptx"}


def slides_planned(messages: list[BaseMessage]) -> AIMessage:
    tasks = [THREE[0] | {"instructions": "préavis"}, *THREE[1:]]
    return prepared(answer(tasks=tasks, slides=True))


def written(text: str) -> Any:
    """A model that writes `text`, where « [#] » is the first passage of its notes."""

    def write(messages: list[BaseMessage]) -> str:
        found = re.findall(r"\[([0-9a-f]{8})\]", str(messages[1].content))[0]
        return "\n".join([text.replace("[#]", f"[{found}]"), *claims(messages, [found])])

    return write


class Given:
    """A result of `person`, and the path of its file."""

    def __init__(
        self, client: TestClient, models: FakeModels, final: dict[str, Any], thread: str
    ) -> None:
        self.client, self.models, self.final = client, models, final
        self.path = f"/api/conversations/{thread}/messages/{final['message_id']}/file"

    def ask(
        self,
        client: TestClient | None = None,
        *,
        format: str = "word",
        title: str = "Bilan",
        **body: Any,
    ) -> httpx.Response:
        asked = {"format": format, "title": title, **body}
        response: httpx.Response = (client or self.client).post(self.path, json=asked)
        return response

    def check(self, client: TestClient | None = None) -> httpx.Response:
        response: httpx.Response = (client or self.client).get(self.path)
        return response


def mission_result(
    world: World,
    text: str,
    *bases: KnowledgeBase,
    slides: bool = False,
    person: Person | None = None,
    **steps: Any,
) -> Given:
    allow(world, GEMINI, confidential=[GEMINI])
    given = {"write": written(text)} | ({"prepare": slides_planned} if slides else {}) | steps
    models = FakeModels(default=MissionWorker(**given), usage=(1_000, 100))
    client = desk_of(world, models, person)
    events = events_of(approve(client, plan_of(client, *(bases or (world.contrats,)))))
    assert "final" in dict(events), events[-2]
    thread = data_of(events, "metadata")["thread_id"]
    return Given(client, models, data_of(events, "final"), thread)


def analyst_result(world: World, text: str, *, truncated: bool = False) -> Given:
    allow(world, GEMINI, confidential=[GEMINI])

    def write(messages: list[BaseMessage]) -> AIMessage | str:
        said = str(written(text)(messages))
        return AIMessage(said, response_metadata=MAX_TOKENS if truncated else {})

    worker = analyst.Worker(write=write)
    models = FakeModels(default=worker, usage=(1_000, 100))
    client = world.client_as(world.carole, world.acme, models=models)
    asked = events_of(analyst.ask(client, world.contrats))
    plan, thread = data_of(asked, "plan"), data_of(asked, "metadata")["thread_id"]
    return Given(client, models, data_of(events_of(analyst.approve(client, plan)), "final"), thread)


# --- what a file says ---


def name_of(response: httpx.Response) -> str:
    found = re.fullmatch(
        r"attachment; filename\*=UTF-8''(\S+)", response.headers["content-disposition"]
    )
    assert found is not None
    return unquote(found[1])


def word_of(response: httpx.Response) -> Any:
    assert response.status_code == 200, response.text
    return Document(io.BytesIO(response.content))


def lines_of(response: httpx.Response) -> list[str]:
    """Its paragraphs, without its tables."""
    return [one.text for one in word_of(response).paragraphs if one.text]


def deck_of(response: httpx.Response) -> list[list[str]]:
    """The texts of each slide."""
    assert response.status_code == 200, response.text
    return [
        [shape.text_frame.text for shape in slide.shapes if shape.has_text_frame]
        for slide in Presentation(io.BytesIO(response.content)).slides
    ]


def made(world: World) -> list[dict[str, Any]]:
    """The entries of the files, oldest first."""
    return [
        {
            "outcome": e["outcome"],
            "target": e["target_id"],
            **e["details"],
        }
        for e in world.audit(world.acme)
        if e["action"] == "result.file_made"
    ]
