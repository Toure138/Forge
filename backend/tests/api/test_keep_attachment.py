"""« Garder » a file of a conversation in a base (spec 047, T006; FR-10, FR-11, AC-7)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest

from tests.api.test_attachment_checks import headers
from tests.api.test_documents_upload import stored_files
from tests.api.test_immediate_attachments import SALES
from tests.api.test_rag_confidentiality import LOCAL, set_rules
from tests.attachment_helpers import RAG
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.clock import FakeClock


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime.now(UTC))  # the end of a file: the clock of the database


def given(world: World, level: str = "standard") -> dict[str, str]:
    client = world.client_as(world.carole, world.acme)
    response = client.post(
        RAG, content=SALES, headers=headers("ventes.csv", len(SALES), level, reading=None)
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "conversation_id": body["conversation"]["id"],
        "attachment_id": body["attachment"]["id"],
    }


def keep(world: World, who: Person, base: KnowledgeBase, file: dict[str, str]) -> httpx.Response:
    client = world.client_as(who, base.organization_id)
    return client.post(f"/api/knowledge-bases/{base.id}/documents/from-attachment", json=file)


def jobs(world: World) -> list[UUID]:
    rows = world.worker_query(world.acme, "SELECT document_id FROM ingestion_jobs")
    return [row["document_id"] for row in rows]


def test_indexed_only_once_kept(world: World) -> None:
    file = given(world)
    base = world.kb("Ventes", world.acme, members={world.carole: "owner"})
    assert jobs(world) == []
    kept = keep(world, world.carole, base, file)
    assert kept.status_code == 201, kept.text
    document = UUID(kept.json()["id"])
    assert (kept.json()["name"], kept.json()["status"]) == ("ventes.csv", "pending")
    assert jobs(world) == [document]
    assert world.store is not None
    assert world.store.path_for(world.acme, document).read_bytes() == SALES
    # The file of the conversation stays, with its own end.
    [first] = world.worker_query(
        world.acme, "SELECT reading FROM documents WHERE id = %s", UUID(file["attachment_id"])
    )
    assert first["reading"] == "immediate"
    # A second gesture makes no double, and leaves no copy behind.
    again = keep(world, world.carole, base, file)
    assert (again.status_code, again.json()["code"]) == (409, "duplicate_name")
    assert len(stored_files(world)) == 2


def test_only_where_one_may_deposit(world: World) -> None:
    file = given(world)
    base = world.kb("Lue", world.acme, members={world.alice: "owner", world.carole: "reader"})
    refused = keep(world, world.carole, base, file)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    assert jobs(world) == [] and len(stored_files(world)) == 1


def test_a_confidential_file_only_in_a_confidential_base(world: World) -> None:
    set_rules(world, [LOCAL], [LOCAL])
    file = given(world, "confidential")
    open_base = world.kb("Ouverte", world.acme, members={world.carole: "owner"})
    refused = keep(world, world.carole, open_base, file)
    assert (refused.status_code, refused.json()["code"]) == (409, "attachment_confidential")
    assert jobs(world) == []
    closed = world.kb("Paie", world.acme, "confidential", members={world.carole: "owner"})
    assert keep(world, world.carole, closed, file).status_code == 201


def test_the_file_of_somebody_else_does_not_exist(world: World) -> None:
    """In the organization or from another one, and after its end: the answer of an unknown file."""
    file = given(world)
    mine = world.kb("Alice", world.acme, members={world.alice: "owner", world.carole: "editor"})
    theirs = world.kb("Bob", world.globex, members={world.gina: "owner"})
    unknown = keep(world, world.alice, mine, file | {"attachment_id": str(uuid4())})
    assert (unknown.status_code, unknown.json()["code"]) == (404, "attachment_not_found")
    assert keep(world, world.alice, mine, file).json() == unknown.json()
    assert keep(world, world.gina, theirs, file).json() == unknown.json()
    world.worker_query(
        world.acme,
        "UPDATE documents SET expires_at = now() - interval '1 second' WHERE id = %s RETURNING id",
        UUID(file["attachment_id"]),
    )
    assert keep(world, world.carole, mine, file).json() == unknown.json()
    assert jobs(world) == []
