"""The files of a conversation are searched with its bases, and nowhere else (spec 017, T011; FR-14,
FR-15, FR-17; AC-9, AC-10)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest

from app.services import search
from app.services.search import AttachedTo
from tests.api.test_attachment_routes import worker_sets
from tests.attachment_helpers import add, attached
from tests.conftest import RequestDbFactory
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.embedder import FakeEmbedder
from tests.services.test_search import MODEL, as_user

QUESTION = "Quelle remise pour Globex ?"
TEXT = "Remise pour Globex : douze pour cent."


class Attached:
    """Carole's conversations: one on « Contrats » with a file ready, another with another file."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.in_base = world.indexed_document(world.contrats, ["Remise habituelle : cinq."])
        client = world.client_as(world.carole, world.acme)
        base = [str(world.contrats.id)]
        self.thread, self.file = attached(world, client, TEXT, knowledge_base_ids=base)
        self.other, self.other_file = attached(world, client, TEXT, "other.txt")
        rows = world.worker_query(world.acme, "SELECT id, document_id FROM chunks")
        self.chunks = {row["document_id"]: row["id"] for row in rows}


@pytest.fixture
def files(kb_world: World) -> Attached:
    return Attached(kb_world)


async def found(
    factory: RequestDbFactory,
    person: Person,
    organization: UUID,
    bases: Sequence[KnowledgeBase],
    attached_to: AttachedTo | None,
) -> list[search.Passage]:
    vector = FakeEmbedder().embed_query(QUESTION)
    async with factory() as db:
        await as_user(db, person, organization)
        return await search.search(
            db,
            person.id,
            [base.id for base in bases],
            vector,
            MODEL,
            10,
            query_text=QUESTION,
            attached=attached_to,
        )


async def test_bases_and_file_in_one_ranking(
    files: Attached, request_db_factory: RequestDbFactory
) -> None:
    """AC-9: one ranking, the best first whatever its place; without a base, the file alone; without
    the conversation, the base alone."""
    world, here = files.world, AttachedTo(UUID(files.thread))
    both = await found(request_db_factory, world.carole, world.acme, [world.contrats], here)
    assert [(p.document_id, p.knowledge_base_id, p.attachment) for p in both] == [
        (files.file, None, True),
        (files.in_base.id, world.contrats.id, False),
    ]
    assert both[0].text == TEXT and both[0].word_rank == 1
    alone = await found(request_db_factory, world.carole, world.acme, [], here)
    assert [p.document_id for p in alone] == [files.file]
    base = await found(request_db_factory, world.carole, world.acme, [world.contrats], None)
    assert [p.document_id for p in base] == [files.in_base.id]


async def test_only_ready_files(files: Attached, request_db_factory: RequestDbFactory) -> None:
    world, here = files.world, AttachedTo(UUID(files.thread))
    client = world.client_as(world.carole, world.acme)
    add(client, b"Waiting.", "waiting.txt", files.thread)
    for state in ("pending", "processing", "error"):
        reason = "timeout" if state == "error" else None
        worker_sets(world, str(files.file), status=state, error_reason=reason)
        assert await found(request_db_factory, world.carole, world.acme, [], here) == []


async def test_nobody_else_and_nowhere_else(
    files: Attached, request_db_factory: RequestDbFactory
) -> None:
    """AC-10: another conversation of Carole, the others of Acme, and Globex find nothing, even
    given the identifier of the conversation."""
    world, here = files.world, AttachedTo(UUID(files.thread))
    other = await found(
        request_db_factory, world.carole, world.acme, [], AttachedTo(UUID(files.other))
    )
    assert [p.document_id for p in other] == [files.other_file]
    for person, organization in (
        (world.dave, world.acme),
        (world.alice, world.acme),
        (world.gina, world.globex),
        (world.carole, world.globex),
    ):
        assert await found(request_db_factory, person, organization, [], here) == []


async def test_confidential_files_left_out(
    files: Attached, request_db_factory: RequestDbFactory
) -> None:
    """FR-19: for a model that may not receive confidential content, the standard files only."""
    world = files.world
    everything = AttachedTo(UUID(files.thread))
    standard = AttachedTo(UUID(files.thread), standard_only=True)
    kept = await found(request_db_factory, world.carole, world.acme, [], standard)
    assert [p.document_id for p in kept] == [files.file]
    worker_sets(world, str(files.file), attachment_level="confidential")
    assert await found(request_db_factory, world.carole, world.acme, [], standard) == []
    both = await found(request_db_factory, world.carole, world.acme, [], everything)
    assert [p.document_id for p in both] == [files.file]


async def test_still_citable_in_its_conversation_only(
    files: Attached, request_db_factory: RequestDbFactory
) -> None:
    world, chunk = files.world, files.chunks[files.file]
    here, other = AttachedTo(UUID(files.thread)), AttachedTo(UUID(files.other))
    cited = [chunk, files.in_base.chunks[0]]

    async def citable(person: Person, **where: Any) -> set[UUID]:
        async with request_db_factory() as db:
            await as_user(db, person, world.acme)
            return await search.still_citable(db, person.id, cited, **where)

    bases = [world.contrats.id]
    assert await citable(world.carole, kb_ids=bases, attached=here) == set(cited)
    assert await citable(world.carole, kb_ids=[], attached=here) == {chunk}
    assert await citable(world.carole, kb_ids=bases, attached=other) == {cited[1]}
    assert await citable(world.carole) == {cited[1]}
    assert await citable(world.eve, attached=here) == {cited[1]}
    worker_sets(world, str(files.file), status="error", error_reason="timeout")
    assert await citable(world.carole, kb_ids=[], attached=here) == set()


async def test_no_other_reader_sees_a_file(
    files: Attached, request_db_factory: RequestDbFactory
) -> None:
    """FR-15: the lists and readings of documents, and the direct search, are about bases only."""
    world = files.world
    bases = [world.contrats.id]
    async with request_db_factory() as db:
        await as_user(db, world.carole, world.acme)
        user = world.carole.id
        by_id = await search.passages_by_id(db, user, bases, list(files.chunks.values()))
        assert set(by_id) == set(files.in_base.chunks)
        listed = await search.list_documents(db, user, bases, 100)
        assert [document.document_id for document in listed] == [files.in_base.id]
        for file in (files.file, files.other_file):
            assert await search.list_documents(db, user, bases, 9, document_ids=[file]) == []
            read = await search.read_document(db, user, bases, file, max_characters=1000)
            assert read is None or read.passages == []
    direct = world.client_as(world.carole, world.acme).post(
        "/api/knowledge-bases/search",
        json={"query": TEXT, "knowledge_base_ids": [str(world.contrats.id)]},
    )
    assert direct.status_code == 200, direct.text
    assert {hit["document_id"] for hit in direct.json()["hits"]} == {str(files.in_base.id)}
    assert "douze" not in direct.text
