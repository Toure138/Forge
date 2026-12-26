"""What the API tests of the proposals of a workflow share (spec 021, T009 to T015): the person's
side of a request, the answers of a fake model, and what the accounts and the journal then say.

The model is `google_genai:gemini-test`: with `USAGE`, a call costs `COST`."""

import uuid
from collections.abc import Sequence
from copy import deepcopy
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.proposal.agent import max_cost_micros
from app.core.llm import bounded
from tests.agents.test_proposal import IMPOSSIBLE, PRECISIONS, PROPOSAL, WRONG, answered
from tests.api.analyst import GEMINI, Page, allow, rows
from tests.api.spending import USAGE
from tests.conftest import create_test_app
from tests.factories import Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels

PROPOSALS = "/api/workflow-proposals"
OPTIONS = f"{PROPOSALS}/options"
NEED = "Comparer les durées de nos contrats."
MAXIMUM = max_cost_micros(bounded(TEST_CATALOG.require(GEMINI), OUTPUT_TOKENS))

GOOD = answered(PROPOSAL)
BAD = answered(WRONG["base"])
OUTCOMES = {
    "proposal": GOOD,
    "precisions": answered(PRECISIONS),
    "impossible": answered(IMPOSSIBLE),
}


def answering(*replies: AIMessage | str, **options: Any) -> FakeModels:
    return FakeModels(default=[deepcopy(reply) for reply in replies], usage=USAGE, **options)


class Counter:
    """Where a person of Acme (Carole) asks for a proposal."""

    def __init__(self, world: World, person: Person | None = None) -> None:
        self.world, self.person = world, person or world.carole
        allow(world, GEMINI)

    def client(self, models: FakeModels, **more: Any) -> TestClient:
        return self.world.client_as(self.person, self.world.acme, models=models, **more)

    def body(self, **fields: Any) -> dict[str, Any]:
        return {
            "need": NEED,
            "model_id": GEMINI,
            "max_cost_usd": MAXIMUM / 1_000_000,
            **fields,
        }

    def ask(self, client: TestClient, **fields: Any) -> httpx.Response:
        return client.post(PROPOSALS, json=self.body(**fields))

    def app(self, models: FakeModels, **settings: Any) -> FastAPI:
        world = self.world
        return create_test_app(
            world.clock, world.fake_google, models=models, embedder=world.embedder, **settings
        )

    def page(self, app: FastAPI, **options: Any) -> Page:
        return Page(app, self.world, PROPOSALS, self.body(), person=self.person, **options)

    # --- what is written ---

    def reservations(self) -> list[tuple[int, int | None]]:
        """(set aside, real cost or None)."""
        found = rows(self.world, "spending_reservations", self.person)
        return [(row["amount_micros"], row["spent_micros"]) for row in found]

    @property
    def used(self) -> int:
        return self.world.spending(self.world.acme).get(self.person.id, 0)

    def journal(self) -> list[dict[str, Any]]:
        return journal(self.world, self.world.acme)

    def nothing_was_paid(self, models: FakeModels) -> None:
        """No call, nothing set aside."""
        assert (models.calls, self.reservations(), self.used) == ([], [], 0)


def journal(world: World, org: uuid.UUID) -> list[dict[str, Any]]:
    return [
        {"by": e["actor_user_id"], "outcome": e["outcome"], "target": e["target_id"]} | e["details"]
        for e in world.audit(org)
        if e["action"] == "workflow.proposed"
    ]


def logged(person: Person, result: str, outcome: str, calls: int, **more: Any) -> dict[str, Any]:
    """The whole entry of a request whose calls all told what they used."""
    return {
        "by": person.id,
        "outcome": outcome,
        "target": None,
        "user_id": str(person.id),
        "model_id": GEMINI,
        "provider": "google_genai",
        "result": result,
        "model_calls": calls,
        "input_tokens": calls * USAGE[0],
        "output_tokens": calls * USAGE[1],
        "cost_micros": calls * (USAGE[0] + 2 * USAGE[1]),
        **more,
    }


def names(events: Sequence[tuple[str, dict[str, Any]]]) -> list[str]:
    return [name for name, _ in events]
