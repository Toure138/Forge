from tests.api.test_conversation_reading import seed_rag
from tests.api.test_tool_server_conversations import STREAM, events, metadata
from tests.db.conftest import insert, org_row, set_context
from tests.fakes.models import fake_models

HISTORY = "/api/conversations"


def test_list_rename_and_delete(world):
    models = fake_models("Private answer", "Another response")
    client = world.client_as(world.carole, world.acme, models=models)
    thread = metadata(events(client.post(STREAM, json={"message": "Été planning"})))["thread_id"]
    count = len(models.calls)
    response = client.post(HISTORY + "/list", json={"words": "ete"})
    assert response.status_code == 200
    entries = response.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["id"] == thread and entries[0]["title"] == "Été planning"
    assert set(entries[0]) == {"id", "title", "agent", "last_message_at"}
    assert "Private answer" not in response.text and len(models.calls) == count
    title_path = f"{HISTORY}/{thread}/title"
    for title in ("", "x" * 101, "bad\nline"):
        assert client.put(title_path, json={"title": title}).status_code == 422
    title = '<img src="https://example.test/">'
    renamed = client.put(title_path, json={"title": title})
    assert renamed.status_code == 200 and renamed.json()["title"] == title
    events(client.post(STREAM, json={"message": "Next", "thread_id": thread}))
    assert client.post(HISTORY + "/list", json={}).json()["entries"][0]["title"] == title
    assert client.delete(f"{HISTORY}/{thread}").status_code == 204
    assert client.delete(f"{HISTORY}/{thread}").status_code == 404
    assert client.post(HISTORY + "/list", json={}).json()["entries"] == []


def test_delete_all_is_personal_and_organization_scoped(world):
    alice = world.client_as(world.alice, world.acme, replies=["A"])
    carole = world.client_as(world.carole, world.acme, replies=["B", "C"])
    gina = world.client_as(world.gina, world.globex, replies=["D"])
    for client, message in ((alice, "Alice"), (carole, "Carole"), (carole, "More"), (gina, "Gina")):
        events(client.post(STREAM, json={"message": message}))
    assert carole.delete(HISTORY).json() == {"deleted": 2}
    assert alice.post(HISTORY + "/list", json={}).json()["deletable_count"] == 1
    assert gina.post(HISTORY + "/list", json={}).json()["deletable_count"] == 1
    assert carole.delete(HISTORY).json() == {"deleted": 0}


def test_configured_agent_renamed_unshared_deleted(kb_world):
    world = kb_world
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.carole], name="Juridique")
    thread = seed_rag(world, 1, agent_name="configured", configured_agent_id=agent.id)
    client = world.client_as(world.carole, world.acme)

    def entry():
        return next(
            e
            for e in client.post(HISTORY + "/list", json={}).json()["entries"]
            if e["id"] == str(thread)
        )

    assert entry()["agent"]["name"] == "Juridique"
    world.execute(
        world.acme, "UPDATE configured_agents SET name = %s WHERE id = %s", "New name", agent.id
    )
    assert entry()["agent"]["name"] == "New name"
    world.execute(
        world.acme,
        "DELETE FROM configured_agent_shares WHERE agent_id = %s AND user_id = %s",
        agent.id,
        world.carole.id,
    )
    assert entry()["agent"]["name"] is None
    world.execute(world.acme, "DELETE FROM configured_agents WHERE id = %s", agent.id)
    assert entry()["agent"] == {"kind": "configured", "name": None}


def test_four_entries_sorted_titled(kb_world):
    world = kb_world
    client = world.client_as(world.carole, world.acme, replies=["Answer marker"])
    events(client.post(STREAM, json={"message": "Assistant question"}))
    seed_rag(world, 1)
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.carole])
    seed_rag(world, 1, agent_name="configured", configured_agent_id=agent.id)
    person = world.carole
    conv = org_row(
        "conversations",
        world.acme,
        person.id,
        agent_name="analyst",
        created_at=world.now,
        last_message_at=world.now,
    )
    empty = org_row(
        "conversations",
        world.acme,
        person.id,
        agent_name="rag",
        created_at=world.now,
        last_message_at=world.now,
    )
    set_context(world.conn, org=world.acme, user=person.id)
    insert(world.conn, "conversations", conv)
    insert(world.conn, "conversations", empty)
    insert(
        world.conn,
        "analyses",
        org_row(
            "analyses", world.acme, person.id, conversation_id=conv["id"], created_at=world.now
        ),
    )
    world.conn.commit()
    entries = client.post(HISTORY + "/list", json={}).json()["entries"]
    assert {e["agent"]["kind"] for e in entries} == {"assistant", "rag", "configured", "analyst"}
    assert len(entries) == 4 and str(empty["id"]) not in [e["id"] for e in entries]
    assert all(set(e) == {"id", "title", "agent", "last_message_at"} for e in entries)
    assert entries == sorted(entries, key=lambda e: (e["last_message_at"], e["id"]), reverse=True)
