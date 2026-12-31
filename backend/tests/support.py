"""The people and the gestures of the support access (spec 031), for its tests: Omar, a designated
operator who is a member of no organization, and what an Owner answers him."""

import uuid
from typing import Any

from fastapi.testclient import TestClient

from tests.factories import Person, World

RECEIVED = "/api/organization/support/requests"
CODE = "/api/organization/support/code"
OPEN = "/api/organization/support"
MINE = "/api/support/requests"
PARTS = ("organization", "settings", "documents", "drive", "errors", "spending")
REASON = "Documents bloqués depuis lundi"


class Support:
    def __init__(self, world: World) -> None:
        self.world = world
        self.omar = world.add_person("omar", "Omar", "Omar@Forge.test")
        self.settings = {"support_operators": "omar@forge.test, nina@forge.test"}

    def client(self, person: Person, org: uuid.UUID | None = None) -> TestClient:
        return self.world.client_as(person, org, settings=self.settings)

    def operator(self) -> TestClient:
        """Omar's browser, with his present session."""
        return self.client(self.world.people["omar"])

    def code(self, owner: Person | None = None, org: uuid.UUID | None = None) -> str:
        client = self.client(owner or self.world.alice, org or self.world.acme)
        code: str = client.get(RECEIVED).json()["code"]
        return code

    def ask(self, code: str, *, by: TestClient | None = None, **body: Any) -> Any:
        asked = {"code": code, "reason": REASON} | body
        return (by or self.operator()).post(MINE, json=asked)

    def last(self) -> dict[str, Any]:
        """The last request that Alice received. The clock of the tests does not move by itself: of
        two requests of the same instant, none is the last."""
        received = self.client(self.world.people["alice"], self.world.acme).get(RECEIVED)
        requests: list[dict[str, Any]] = received.json()["requests"]
        dates = [request["created_at"] for request in requests]
        assert dates.count(dates[0]) == 1, "advance the clock between two requests"
        return requests[0]

    def decide(
        self, request: str, decision: str, *, by: Person | None = None, org: uuid.UUID | None = None
    ) -> Any:
        client = self.client(by or self.world.people["alice"], org or self.world.acme)
        return client.post(f"{RECEIVED}/{request}/{decision}")

    def opened(self, **body: Any) -> str:
        """The id of an access to Acme that Omar asked and Alice accepted."""
        assert self.ask(self.code(), **body).status_code == 202
        request: str = self.last()["id"]
        assert self.decide(request, "accept").status_code == 204
        return request

    def sheet(
        self, request: str, part: str = "organization", *, by: TestClient | None = None
    ) -> Any:
        return (by or self.operator()).get(f"{MINE}/{request}/sheet/{part}")


def refusal(answer: Any) -> tuple[int, str]:
    return answer.status_code, answer.json().get("code", answer.text)


def told(world: World, org: uuid.UUID) -> list[tuple[str, uuid.UUID | None, dict[str, Any]]]:
    """What the log of `org` says about the support, oldest first."""
    return [
        (e["action"].removeprefix("support."), e["actor_user_id"], e["details"])
        for e in world.audit(org)
        if e["action"].startswith("support.")
    ]
