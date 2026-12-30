"""What the API tests of the automatic choice share (spec 038): a catalog with a cheap model, and
the three ranks of Acme."""

import dataclasses
import uuid
from typing import Any, Final

import httpx
from fastapi.testclient import TestClient

from app.agents.choice.facts import RecordFacts
from app.core.llm import Catalog
from app.core.llm.catalog import ModelCost
from tests.agents.test_choice_reader import recorded
from tests.api.analyst import CLAUDE, GEMINI, allow
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels, Script

FAST: Final = "google_genai:gemini-fast-test"
CATALOG: Final = Catalog(
    (
        *TEST_CATALOG.entries,
        dataclasses.replace(
            TEST_CATALOG.require(GEMINI),
            id=FAST,
            model_name="gemini-fast-test",
            display_name="Gemini rapide (test)",
            cost=ModelCost(input_usd_per_mtok=0.1, output_usd_per_mtok=0.4),
        ),
    )
)
RANKS: Final = {"fast": FAST, "balanced": GEMINI, "strong": CLAUDE}
REQUEST: Final = "Compare les préavis de nos contrats"


def rank(world: World, org: uuid.UUID | None = None, **ranks: str | None) -> None:
    """The ranks of the organization (Acme): `RANKS`, but for those given."""
    given = RANKS | ranks
    world.execute(
        org or world.acme,
        "UPDATE organizations SET fast_model_id = %s, balanced_model_id = %s,"
        " strong_model_id = %s WHERE id = %s",
        given["fast"],
        given["balanced"],
        given["strong"],
        org or world.acme,
    )


def ranked(world: World, *, confidential: tuple[str, ...] = ()) -> None:
    """Acme allows three models, one for each strength; the default is « équilibré »."""
    allow(world, GEMINI, FAST, CLAUDE, confidential=confidential)
    rank(world)


def reading(found: RecordFacts | None, **others: Script) -> FakeModels:
    """The model « rapide » records `found` (None: it answers with a text)."""
    script: Script = ["Je ne sais pas."] if found is None else [recorded(found.model_dump())]
    return FakeModels(by_model={FAST: script, **others}, usage=(1_000, 100))


def chooser(
    world: World, models: FakeModels, person: Person | None = None, **settings: Any
) -> TestClient:
    return world.client_as(
        person or world.carole,
        world.acme,
        models=models,
        catalog=CATALOG,
        settings={"missions_enabled": True} | settings,
    )


def choose(
    client: TestClient, *bases: KnowledgeBase, message: str = REQUEST, **body: Any
) -> httpx.Response:
    if bases:
        body["knowledge_base_ids"] = [str(kb.id) for kb in bases]
    return client.post("/api/choices", json={"message": message, **body})
