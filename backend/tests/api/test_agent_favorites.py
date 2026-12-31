"""The assistants that a person keeps at hand (spec 050, FR-2, AC-2)."""

import uuid

from fastapi.testclient import TestClient

from tests.api.test_configured_agents import AGENT_NOT_FOUND, AGENTS
from tests.factories import World


def favorites(client: TestClient) -> dict[str, bool]:
    return {row["name"]: row["is_favorite"] for row in client.get(AGENTS).json()}


def test_mine_only_and_twice_is_once(kb_world: World) -> None:
    world = kb_world
    agent = world.agent(world.carole, [world.contrats], name="Ventes", shared_with=[world.dave])
    carole, dave = (world.client_as(one, world.acme) for one in (world.carole, world.dave))
    path = f"{AGENTS}/{agent.id}/favorite"
    assert [dave.put(path).status_code for _ in range(2)] == [204, 204]
    assert (favorites(dave), favorites(carole)) == ({"Ventes": True}, {"Ventes": False})
    assert [dave.delete(path).status_code for _ in range(2)] == [204, 204]
    assert favorites(dave) == {"Ventes": False}


def test_it_gives_no_right_and_goes_with_the_agent(kb_world: World) -> None:
    world = kb_world
    agent = world.agent(world.carole, [world.contrats], name="Ventes", shared_with=[world.dave])
    carole, dave = (world.client_as(one, world.acme) for one in (world.carole, world.dave))
    path = f"{AGENTS}/{agent.id}/favorite"
    dave.put(path)
    carole.delete(f"{AGENTS}/{agent.id}/shares/{world.dave.id}")
    assert favorites(dave) == {}
    refused = [
        dave.put(path),
        dave.delete(path),
        dave.put(f"{AGENTS}/{uuid.uuid4()}/favorite"),
        world.client_as(world.gina, world.globex).put(path),
    ]
    assert {(one.status_code, str(one.json())) for one in refused} == {(404, str(AGENT_NOT_FOUND))}
    carole.put(path)
    assert carole.delete(f"{AGENTS}/{agent.id}").status_code == 204
    assert favorites(carole) == {}
