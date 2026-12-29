"""Conversation history remains personal across roles and organizations."""

from uuid import uuid4

import pytest

from tests.api.test_conversation_history import HISTORY
from tests.api.test_conversation_reading import seed_rag
from tests.api.test_rag_agent import messages_of
from tests.api.test_tool_server_conversations import STREAM, events, metadata


@pytest.mark.parametrize("person", ["alice", "dave", "gina"])
def test_other_people_cannot_manage_a_conversation(world, person):
    thread = seed_rag(world, 1)
    organization = world.globex if person == "gina" else world.acme
    client = world.client_as(getattr(world, person), organization)
    assert client.get(f"/api/conversations/{thread}").status_code == 404
    assert (
        client.get(f"/api/conversations/{thread}/exchanges", params={"before": 2}).status_code
        == 404
    )
    assert (
        client.put(f"/api/conversations/{thread}/title", json={"title": "Changed"}).status_code
        == 404
    )
    answer_id = messages_of(world, world.carole, str(thread))[1]["id"]
    assert (
        client.get(f"/api/conversations/{thread}/messages/{answer_id}/citations/1").status_code
        == 404
    )
    continuation = client.post(
        "/api/agents/rag/invoke", json={"thread_id": str(thread), "message": "Next"}
    )
    unknown = client.post(
        "/api/agents/rag/invoke", json={"thread_id": str(uuid4()), "message": "Next"}
    )
    assert (continuation.status_code, continuation.json()) == (
        unknown.status_code,
        unknown.json(),
    )
    assert client.delete(f"/api/conversations/{thread}").status_code == 404
    for query in ({}, {"words": "user 0"}):
        listing = client.post("/api/conversations/list", json=query)
        assert listing.status_code == 200
        assert listing.json()["entries"] == []
    assert client.delete("/api/conversations").json() == {"deleted": 0}
    owner = world.client_as(world.carole, world.acme)
    assert owner.get(f"/api/conversations/{thread}").status_code == 200


def test_guest_sees_configured_only(kb_world):
    world = kb_world
    agent = world.agent(
        world.alice, [world.contrats], shared_with=[world.dave], name="Shared agent"
    )
    configured = seed_rag(
        world, 1, person=world.dave, agent_name="configured", configured_agent_id=agent.id
    )
    hidden = seed_rag(world, 1, person=world.dave)
    guest = world.client_as(world.dave, world.acme)
    listed = guest.post("/api/conversations/list", json={})
    assert listed.status_code == 200
    assert [entry["id"] for entry in listed.json()["entries"]] == [str(configured)]
    assert guest.get(f"/api/conversations/{configured}").status_code == 200
    assert guest.get(f"/api/conversations/{hidden}").status_code == 404


def test_guest_deletes_all(kb_world):
    world = kb_world
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.dave])
    seed_rag(world, 1, person=world.dave, agent_name="configured", configured_agent_id=agent.id)
    seed_rag(world, 1, person=world.dave)
    another = seed_rag(world, 1)
    guest = world.client_as(world.dave, world.acme)
    assert guest.delete("/api/conversations").json() == {"deleted": 2}
    assert guest.post("/api/conversations/list", json={}).json()["entries"] == []
    owner = world.client_as(world.carole, world.acme)
    assert owner.get(f"/api/conversations/{another}").status_code == 200


def test_same_person_only_sees_active_organization(world):
    acme_thread = seed_rag(world, 1)
    world.add_member(world.globex, world.carole, "member")
    globex = world.client_as(world.carole, world.globex, replies=["Globex answer"])
    globex_thread = metadata(events(globex.post(STREAM, json={"message": "Globex question"})))[
        "thread_id"
    ]
    globex_entries = globex.post(HISTORY + "/list", json={}).json()["entries"]
    assert [entry["id"] for entry in globex_entries] == [globex_thread]
    assert globex.get(f"{HISTORY}/{acme_thread}").status_code == 404

    acme = world.client_as(world.carole, world.acme)
    acme_entries = acme.post(HISTORY + "/list", json={}).json()["entries"]
    assert [entry["id"] for entry in acme_entries] == [str(acme_thread)]
    assert acme.get(f"{HISTORY}/{globex_thread}").status_code == 404
    assert "Globex question" not in str(world.audit(world.acme))


def test_administrator_cannot_read_private_title_or_count(world):
    thread = seed_rag(world, 1)
    secret = "PRIVATE_TITLE_90145"
    owner = world.client_as(world.carole, world.acme)
    assert (
        owner.put(f"/api/conversations/{thread}/title", json={"title": secret}).status_code == 200
    )
    admin = world.client_as(world.alice, world.acme)
    history = admin.post("/api/conversations/list", json={})
    assert history.status_code == 200
    assert history.json()["entries"] == []
    assert history.json()["deletable_count"] == 0
    assert secret not in str(world.audit(world.acme))
