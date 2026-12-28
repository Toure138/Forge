from tests.api.test_conversation_reading import seed_rag
from tests.api.test_rag_agent import rag_run, received_text
from tests.db.conftest import citation, set_context
from tests.fakes.models import fake_models


def test_hidden_answer_not_given_to_the_model(kb_world):
    world = kb_world
    private = world.kb(
        "Private", world.acme, members={world.alice: "owner", world.carole: "reader"}
    )
    document = world.indexed_document(private, ["Private passage"])
    thread = seed_rag(
        world,
        3,
        bases=(world.contrats, private),
        citations=(
            citation(
                document_id=str(document.id),
                chunk_id=str(document.chunks[0]),
                knowledge_base_id=str(private.id),
            ),
        ),
        answer_text="SECRET_ANSWER",
    )
    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        private.id,
        world.carole.id,
    )
    models = fake_models("New answer")
    client = world.client_as(world.carole, world.acme, models=models)
    response = rag_run(client, None, "Next question", thread_id=str(thread))
    assert response.status_code == 200
    prompt = received_text(models)
    assert all(f"user {index}" in prompt for index in range(3))
    assert "SECRET_ANSWER" not in prompt


def test_message_moves_deadline_and_keeps_title(kb_world):
    world = kb_world
    models = fake_models("Answer")
    client = world.client_as(world.carole, world.acme, models=models)
    thread = seed_rag(world, 1, bases=(world.contrats,))
    client.put(f"/api/conversations/{thread}/title", json={"title": "Custom title"})
    world.clock.advance(minutes=2)
    response = rag_run(client, None, "Next question", thread_id=str(thread))
    assert response.status_code == 200
    set_context(world.conn, org=world.acme, user=world.carole.id)
    row = world.conn.execute(
        "SELECT title, last_message_at FROM conversations WHERE id = %s", (thread,)
    ).fetchone()
    world.conn.commit()
    assert row is not None
    assert row[0] == "Custom title"
    assert row[1] == world.clock.now()
    assert "Custom title" not in received_text(models)
