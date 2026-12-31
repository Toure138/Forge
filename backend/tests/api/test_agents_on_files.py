"""An agent without any base works on the files given to it (spec 049, FR-9, AC-7)."""

from datetime import UTC, datetime
from typing import Any

import pytest

from tests.agent_drafts import AGENTS, change
from tests.api.test_attachment_calculations import ASKED, NOTHING, SALES
from tests.api.test_attachment_checks import headers
from tests.api.test_configured_agent_runs import events_of
from tests.api.test_immediate_attachments import person
from tests.api.test_rag_agent import received_text
from tests.factories import World
from tests.fakes.clock import FakeClock
from tests.fakes.models import FakeModels

MINE = {
    "kind": "rag",
    "name": "Mes ventes",
    "instructions": "Consigne UN",
    "knowledge_base_ids": [],
}


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime.now(UTC))


def made(world: World) -> Any:
    response = person(world).post(AGENTS, json=MINE)
    assert response.status_code == 201, response.text
    return response.json()


def test_it_asks_for_a_file_then_answers_on_it(world: World) -> None:
    agent = made(world)
    assert agent["knowledge_bases"] == []
    path = f"{AGENTS}/{agent['id']}"
    models = FakeModels(default=[NOTHING, "Voici."])
    carole = person(world, models)
    [listed] = [a for a in carole.get(AGENTS).json() if a["id"] == agent["id"]]
    assert (listed["readable_knowledge_bases"], listed["total_knowledge_bases"]) == (0, 0)
    # The model can be chosen before the file is given.
    assert carole.get(f"{path}/models").json()["models"]

    refused = carole.post(f"{path}/stream", json={"message": ASKED})
    assert (refused.status_code, refused.json()["code"]) == (409, "agent_needs_file")
    assert models.calls == []

    sent = carole.post(
        f"{path}/attachments",
        content=SALES,
        headers=headers("ventes.csv", len(SALES), reading=None),
    )
    assert sent.status_code == 201, sent.text
    thread = sent.json()["conversation"]["id"]
    answered = carole.post(f"{path}/stream", json={"message": ASKED, "thread_id": thread})
    assert "error" not in events_of(answered)
    text = received_text(models)
    assert "Consigne UN" in text and "Koffi" in text


def test_a_base_may_be_unplugged_and_plugged_again(world: World) -> None:
    """The draft and its publication accept none, as the creation does."""
    carole, agent = person(world), made(world)["id"]
    base = str(world.kb("Projets", world.acme, members={world.carole: "owner"}).id)
    for bases in ([base], []):
        published = change(carole, agent, knowledge_base_ids=bases)
        assert published.status_code == 200, published.text
        assert [b["id"] for b in published.json()["knowledge_bases"]] == bases
    assert carole.post(f"{AGENTS}/{agent}/duplicate").json()["agent"]["knowledge_bases"] == []
