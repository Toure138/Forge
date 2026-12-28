"""Conversation history remains personal across roles and organizations."""

import pytest

from tests.api.test_conversation_reading import seed_rag


@pytest.mark.parametrize("person", ["alice", "dave", "gina"])
def test_other_people_cannot_manage_a_conversation(world, person):
    thread = seed_rag(world, 1)
    organization = world.globex if person == "gina" else world.acme
    client = world.client_as(getattr(world, person), organization)
    assert client.get(f"/api/conversations/{thread}").status_code == 404
    assert client.get(
        f"/api/conversations/{thread}/exchanges", params={"before": 2}
    ).status_code == 404
    assert client.put(
        f"/api/conversations/{thread}/title", json={"title": "Changed"}
    ).status_code == 404
    assert client.delete(f"/api/conversations/{thread}").status_code == 404
    listing = client.post("/api/conversations/list", json={})
    assert listing.status_code in (200, 403)
    if listing.status_code == 200:
        assert listing.json()["entries"] == []
    owner = world.client_as(world.carole, world.acme)
    assert owner.get(f"/api/conversations/{thread}").status_code == 200
