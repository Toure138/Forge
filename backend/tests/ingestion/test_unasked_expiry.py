"""A conversation started by a file and that gets no question lasts a day (spec 017, T010; FR-4,
FR-22; AC-2, AC-14)."""

from datetime import datetime
from uuid import UUID

from tests.api.test_documents_upload import stored_files
from tests.attachment_helpers import add, reader
from tests.db.conftest import set_context
from tests.factories import World
from tests.ingestion.conftest import wait_until, worker_in_background


def conversations(world: World) -> dict[str, tuple[str | None, datetime | None]]:
    set_context(world.conn, org=world.acme, user=world.carole.id)
    rows = world.conn.execute("SELECT id, title, unasked_until FROM conversations").fetchall()
    world.conn.commit()
    return {str(row[0]): (row[1], row[2]) for row in rows}


def all_read(world: World) -> bool:
    """Nothing is left to read. A conversation that ends while its file is read may have to wait for
    the next pass, an hour later, on a clock that only the test moves."""
    return not world.worker_query(world.acme, "SELECT document_id FROM ingestion_jobs")


def test_unasked_conversation_lasts_a_day(kb_world: World) -> None:
    world = kb_world
    client = world.client_as(world.carole, world.acme, settings={"session_idle_timeout_hours": 100})
    alone = add(client, b"Alone.")
    asked = add(client, b"Asked.", knowledge_base_ids=[str(world.contrats.id)])
    pushed = add(client, b"Pushed back.")
    ids = {
        key: one["conversation"]["id"]
        for key, one in (("alone", alone), ("asked", asked), ("pushed", pushed))
    }

    # The first question: kept from now on, with its title (no document is indexed: no model).
    question = "Quelle remise propose Globex ?"
    answer = client.post(
        "/api/agents/rag/invoke", json={"message": question, "thread_id": ids["asked"]}
    )
    assert answer.status_code == 200, answer.text
    assert conversations(world)[ids["asked"]] == (question, None)
    # A question later does not change the title.
    client.post(
        "/api/agents/rag/invoke", json={"message": "Et Initech ?", "thread_id": ids["asked"]}
    )
    assert conversations(world)[ids["asked"]] == (question, None)

    texts = {b"Alone.": "Alone.", b"Asked.": "Asked.", b"Pushed back.": "Pushed", b"More.": "More"}
    with worker_in_background(world, reader=reader(texts)):
        wait_until(lambda: all_read(world))
        world.clock.advance(hours=20)
        add(client, b"More.", "more.txt", ids["pushed"])
        wait_until(lambda: all_read(world))
        world.clock.advance(hours=5)
        wait_until(lambda: ids["alone"] not in conversations(world))
        assert set(conversations(world)) == {ids["asked"], ids["pushed"]}
        rows = world.worker_query(world.acme, "SELECT conversation_id FROM documents")
        assert {str(row["conversation_id"]) for row in rows} == {ids["asked"], ids["pushed"]}
        world.clock.advance(hours=20)
        wait_until(lambda: set(conversations(world)) == {ids["asked"]})
    gone = client.get(f"/api/conversations/{ids['alone']}/attachments")
    assert gone.status_code == 404
    assert str(UUID(asked["attachment"]["id"])) in {file.name for file in stored_files(world)}
