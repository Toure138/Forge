"""The search service (spec 004, T039; plan P9, P10, « Requête de recherche »; FR-37 to FR-39,
AC-38, AC-46 and AC-48 on the service side).

`search(db, user_id, kb_ids, query_vector, model_id, k)` is ONE parameterized query: the passages
of `indexed` documents, made by the same embedding model, in the bases asked for AND that the user
is a member of (in the SQL itself, P10: even without the route's checks), of the active
organization (explicit filter, RLS underneath), nearest first. `still_citable` keeps the passages
that still exist, in an `indexed` document of a base the user is a member of.

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme, confidential:
Alice owner), « Ventes » (Globex: Gina owner). The services are called directly, in a request
transaction (`request_db_factory`) with the user's and the organization's context.
"""

import math
import re
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.agents.rag.citations import short_id, verify_citations
from app.db.context import RequestDb
from app.ingestion.drive_mirror import copied_shares
from app.services import search
from tests.conftest import RequestDbFactory
from tests.factories import Block, KnowledgeBase, Mount, Person, SeededFile, World
from tests.fakes.embedder import DIMENSION, FakeEmbedder

MODEL = "fake-embedder@1"


def unit(*weights: tuple[int, float]) -> list[float]:
    """A vector of norm 1 with the given (dimension, weight) components."""
    vector = [0.0] * DIMENSION
    for index, weight in weights:
        vector[index] = weight
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


@contextmanager
def statements(connection: AsyncConnection) -> Iterator[list[tuple[str, Any]]]:
    """Every SQL statement sent on `connection` meanwhile, with its parameters."""
    seen: list[tuple[str, Any]] = []

    def record(conn: Any, cursor: Any, statement: str, parameters: Any, *args: Any) -> None:
        seen.append((statement, parameters))

    engine = connection.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


async def as_user(db: RequestDb, person: Person, org: uuid.UUID) -> None:
    await db.set_user(person.id, person.email)
    await db.set_organization(org)


async def run_search(
    factory: RequestDbFactory,
    person: Person,
    org: uuid.UUID,
    bases: Sequence[KnowledgeBase],
    vector: Sequence[float],
    *,
    model_id: str = MODEL,
    k: int = 10,
) -> list[search.Passage]:
    async with factory() as db:
        await as_user(db, person, org)
        return await search.search(db, person.id, [kb.id for kb in bases], vector, model_id, k)


async def test_membership_filter_is_in_the_sql(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """P10, FR-37, constitution XI: called directly, without any route check, the service gives
    nothing of a base the user is not a member of, even when asked for it: Eve (reader of
    « Contrats ») asking for « Contrats » and « RH » gets « Contrats » only; Bob (Admin of Acme,
    member of no base) gets nothing; Alice (owner of « RH ») gets « RH ». The search is one
    statement after the `set_config` of the transaction, whose values are all bound (no user id,
    base id nor vector in the SQL text), and which reads the memberships itself. A base the user
    is a member of but did not ask for is not searched either."""
    world = kb_world
    contrats = world.indexed_document(world.contrats, ["Clause de préavis"], name="c.pdf")
    rh = world.indexed_document(world.rh, ["Clause de préavis"], name="rh.pdf")
    query = FakeEmbedder().embed_query("Clause de préavis")
    bases = [world.contrats, world.rh]

    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        with statements(db.connection) as seen:
            eve = await search.search(db, world.eve.id, [kb.id for kb in bases], query, MODEL, 10)

    assert [p.chunk_id for p in eve] == list(contrats.chunks)
    assert len(seen) == 2
    (setting, _), (sql, parameters) = seen
    assert "set_config" in setting and "hnsw.iterative_scan" in setting
    assert "knowledge_base_members" in sql and "chunks" in sql
    for value in (world.eve.id, world.contrats.id, world.rh.id, world.acme):
        assert str(value) not in sql
        assert str(value) in repr(parameters) or value in _values(parameters)
    assert not re.search(r"\[-?\d", sql)  # no vector literal

    assert await run_search(request_db_factory, world.bob, world.acme, bases, query) == []
    alice = await run_search(request_db_factory, world.alice, world.acme, bases, query)
    assert [p.chunk_id for p in alice] == list(rh.chunks)

    # A base the user IS a member of, but did not ask for, stays out too.
    projets = world.kb("Projets", world.acme, members={world.eve: "owner"})
    world.indexed_document(projets, ["Clause de préavis"], name="p.pdf")
    asked = await run_search(request_db_factory, world.eve, world.acme, [world.contrats], query)
    assert [p.chunk_id for p in asked] == list(contrats.chunks)


def _values(parameters: Any) -> list[Any]:
    """The bound values of a statement (psycopg: a mapping or a sequence), flattened."""
    items = parameters.values() if isinstance(parameters, dict) else parameters
    flat: list[Any] = []
    for item in items:
        flat.extend(item if isinstance(item, list | tuple) else [item])
    return flat


async def test_closest_passage_in_forbidden_base_never_returned(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """AC-46 (service side): the embedder puts the passage of « RH » exactly on the question, and
    a passage of identical text in « Ventes » (Globex); Eve, asking for the three bases, gets the
    passage of « Contrats » only, although it is farther."""
    world = kb_world
    question, secret, allowed = "Quel est le salaire ?", "Salaire du directeur", "Grille Contrats"
    embedder = FakeEmbedder(
        overrides={
            question: unit((0, 1.0)),
            secret: unit((0, 1.0)),
            allowed: unit((0, 1.0), (1, 1.0)),
        }
    )
    kept = world.indexed_document(world.contrats, [allowed], embedder=embedder)
    world.indexed_document(world.rh, [secret], embedder=embedder)
    world.indexed_document(world.ventes, [secret], embedder=embedder)

    passages = await run_search(
        request_db_factory,
        world.eve,
        world.acme,
        [world.contrats, world.rh, world.ventes],
        embedder.embed_query(question),
    )

    assert [(p.chunk_id, p.text) for p in passages] == [(kept.chunks[0], allowed)]
    assert passages[0].score < 0.75  # the nearest ones (score 1) were never returned


async def test_only_indexed_documents(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """FR-38, AC-48 (service side): passages of a document `pending`, `processing` or `error`
    are never returned, even when they match the question exactly (a document being indexed
    again, say); the `indexed` one is."""
    world = kb_world
    text_ = "Délai de préavis de trois mois"
    indexed = world.indexed_document(world.contrats, [text_], name="indexed.pdf")
    for name, status, reason in (
        ("pending.pdf", "pending", None),
        ("processing.pdf", "processing", None),
        ("error.pdf", "error", "unreadable"),
    ):
        document = world.indexed_document(world.contrats, [text_], name=name).id
        world.worker_execute(
            world.acme,
            "UPDATE documents SET status = %s, error_reason = %s"
            " WHERE organization_id = %s AND id = %s",
            status,
            reason,
            world.acme,
            document,
        )

    passages = await run_search(
        request_db_factory,
        world.carole,
        world.acme,
        [world.contrats],
        FakeEmbedder().embed_query(text_),
    )

    assert [p.document_id for p in passages] == [indexed.id]


async def test_same_embedding_model_only(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """FR-32, AC-38 (service side): passages made by another version of the embedding model are
    never returned, and each passage carries the model that made it."""
    world = kb_world
    text_ = "Pénalités de retard"
    v1 = world.indexed_document(world.contrats, [text_], name="v1.pdf")
    world.indexed_document(
        world.contrats, [text_], name="v2.pdf", embedder=FakeEmbedder("fake-embedder@2")
    )
    query = FakeEmbedder().embed_query(text_)

    passages = await run_search(
        request_db_factory, world.carole, world.acme, [world.contrats], query
    )
    other = await run_search(
        request_db_factory,
        world.carole,
        world.acme,
        [world.contrats],
        query,
        model_id="fake-embedder@2",
    )

    assert [(p.document_id, p.embedding_model) for p in passages] == [(v1.id, MODEL)]
    assert [p.embedding_model for p in other] == ["fake-embedder@2"]


async def test_ordered_by_distance_with_score(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """FR-39, FR-40, R15: nearest first; the score is the cosine similarity (1 - distance); `k`
    passages at most; each passage carries its document, base, text and address."""
    world = kb_world
    question = "question"
    vectors = {
        question: unit((0, 1.0)),
        "Exact": unit((0, 1.0)),
        "Proche": unit((0, 1.0), (1, 1.0)),
        "Orthogonal": unit((2, 1.0)),
        "Opposé": unit((0, -1.0)),
    }
    embedder = FakeEmbedder(overrides=vectors)
    document = world.indexed_document(
        world.contrats,
        [
            Block("Orthogonal", page=3),
            Block("Proche", heading_path=("Titre", "Section"), page=2, page_end=4),
            Block("Opposé", page=None),
            Block("Exact", page=1),
        ],
        name="Contrat cadre.pdf",
        embedder=embedder,
    )
    query = embedder.embed_query(question)

    passages = await run_search(request_db_factory, world.eve, world.acme, [world.contrats], query)
    first_two = await run_search(
        request_db_factory, world.eve, world.acme, [world.contrats], query, k=2
    )

    assert [p.text for p in passages] == ["Exact", "Proche", "Orthogonal", "Opposé"]
    expected = [1.0, 1 / math.sqrt(2), 0.0, -1.0]
    assert all(
        math.isclose(p.score, s, abs_tol=1e-6) for p, s in zip(passages, expected, strict=True)
    )
    proche = passages[1]
    assert proche.chunk_id == document.chunks[1]
    assert (proche.document_id, proche.document_name) == (document.id, "Contrat cadre.pdf")
    assert proche.knowledge_base_id == world.contrats.id
    assert (proche.location_kind, proche.page_start, proche.page_end) == ("page", 2, 4)
    assert proche.heading_path == ["Titre", "Section"]
    assert (passages[3].location_kind, passages[3].page_start) == ("none", None)
    assert [p.text for p in first_two] == ["Exact", "Proche"]

    assert await run_search(request_db_factory, world.eve, world.acme, [], query) == []


async def test_still_citable_drops_deleted_unindexed_or_unreadable(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Plan P11 (`verify`), AC-42: of the passages given, `still_citable` keeps those that still
    exist, in an `indexed` document of a base the user is a member of now; a deleted document, a
    document no longer `indexed`, a base the user is not (or no longer) a member of, another
    organization and an unknown id are dropped, in one query."""
    world = kb_world
    kept = world.indexed_document(world.contrats, ["Gardé"]).chunks[0]
    deleted = world.indexed_document(world.contrats, ["Supprimé"])
    unindexed = world.indexed_document(world.contrats, ["En cours"])
    lost = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "reader"})
    in_lost = world.indexed_document(lost, ["Perdu"]).chunks[0]
    unreadable = world.indexed_document(world.rh, ["RH"]).chunks[0]
    foreign = world.indexed_document(world.ventes, ["Ventes"]).chunks[0]
    world.execute(world.acme, "DELETE FROM documents WHERE id = %s", deleted.id)
    world.worker_execute(
        world.acme,
        "UPDATE documents SET status = 'processing' WHERE organization_id = %s AND id = %s",
        world.acme,
        unindexed.id,
    )
    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        lost.id,
        world.eve.id,
    )
    given = [
        kept,
        deleted.chunks[0],
        unindexed.chunks[0],
        in_lost,
        unreadable,
        foreign,
        uuid.uuid4(),
    ]

    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        with statements(db.connection) as seen:
            citable = await search.still_citable(db, world.eve.id, given)
        assert await search.still_citable(db, world.eve.id, []) == set()

    assert citable == {kept}
    assert len(seen) == 1


async def test_iterative_scan_set_in_transaction(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """P9: `hnsw.iterative_scan = strict_order` (pgvector 0.8) is set for the search, transaction-
    local (`set_config(…, true)`), so a selective filter never loses results through HNSW; the
    next transaction on the connection is back to the default."""
    world = kb_world
    world.indexed_document(world.contrats, ["Passage"])
    query = FakeEmbedder().embed_query("Passage")
    scan = text("SELECT current_setting('hnsw.iterative_scan', true)")

    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        before = (await db.connection.execute(scan)).scalar_one()
        await search.search(db, world.eve.id, [world.contrats.id], query, MODEL, 5)
        during = (await db.connection.execute(scan)).scalar_one()
        await db.connection.commit()
        await db.connection.begin()
        after = (await db.connection.execute(scan)).scalar_one()

    assert before != "strict_order"
    assert during == "strict_order"
    assert after != "strict_order"


# --- spec 006, T043: the Drive documents, filtered before anything leaves the database ---

READER = "eve@acme.example"


def drive_document(
    world: World,
    mount: Mount,
    name: str,
    *texts: str,
    permissions: Any = (),
    path: Sequence[str] | None = None,
) -> tuple[str, uuid.UUID]:
    """An indexed file of `mount`, its rights copied from `permissions` as the worker copies them
    (None: the holder cannot see them). Returns its Drive identifier and its document."""
    (item,) = world.seed_drive_documents(mount, SeededFile(name, blocks=texts))
    shares = copied_shares(None if permissions is None else list(permissions))
    world.worker_execute(
        mount.knowledge_base.organization_id,
        "UPDATE drive_items SET acl_emails = %s, acl_uncertain = %s, path = %s WHERE id = %s",
        list(shares.emails),
        shares.uncertain,
        list(path or (mount.folder_name,)),
        item.item_id,
    )
    assert item.document_id is not None
    return item.file_id, item.document_id


def shared_with(email: str) -> dict[str, str]:
    return {"type": "user", "emailAddress": email, "role": "reader"}


async def search_as(
    factory: RequestDbFactory, person: Person, kb: KnowledgeBase, *args: Any, **kwargs: Any
) -> list[search.Passage]:
    async with factory() as db:
        await as_user(db, person, kb.organization_id)
        return await search.search(db, person.id, [kb.id], *args, **kwargs)


SHARES: dict[str, tuple[Any, bool]] = {
    "nomme": ([shared_with("carole@acme.example"), shared_with("Eve@ACME.example")], True),
    "groupe": ([{"type": "group", "emailAddress": "juridique@acme.example"}], True),
    "domaine": ([{"type": "domain", "domain": "acme.example"}], True),
    "lien": ([{"type": "anyone"}], True),
    "incomplet": (None, True),
    "autre_personne": ([shared_with("carole@acme.example")], False),
}


@pytest.mark.parametrize("case", SHARES)
async def test_prefilter_keeps_named_or_uncertain_drive_files(
    drive_world: World, request_db_factory: RequestDbFactory, case: str
) -> None:
    """FR-37: a Drive passage stays a candidate when the copied rights name the reader, or cannot
    tell that they leave them out; never when they name others only. `still_citable` applies the
    same rule, and keeps only the files that were allowed for this message."""
    world = drive_world
    permissions, kept = SHARES[case]
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    file_id, _ = drive_document(world, mount, "a.pdf", "Clause", permissions=permissions)
    vector = FakeEmbedder().embed_query("Clause")
    reader = search.DriveReader(READER)

    found = await search_as(
        request_db_factory, world.eve, world.contrats, vector, MODEL, 10, drive=reader
    )

    assert [p.drive_file_id for p in found] == ([file_id] if kept else [])
    (chunk,) = world.query(world.acme, "SELECT id FROM chunks")
    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)

        async def citable(**kwargs: Any) -> set[uuid.UUID]:
            return await search.still_citable(db, world.eve.id, [chunk["id"]], **kwargs)

        assert await citable(drive=reader, allowed_files={file_id}) == (
            {chunk["id"]} if kept else set()
        )
        assert await citable(drive=reader, allowed_files={"1AnotherFileId"}) == set()
        assert await citable(drive=reader) == set()
        assert await citable(allowed_files={file_id}) == set()


async def test_no_drive_passage_without_a_reader(
    drive_world: World, request_db_factory: RequestDbFactory
) -> None:
    """FR-39: without a usable connection, which is the default of `search`, no Drive passage comes
    out, whatever its rights; the uploaded documents do."""
    world = drive_world
    uploaded = world.indexed_document(world.contrats, ["Clause"])
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    for name, permissions in (("a.pdf", [shared_with(READER)]), ("b.pdf", [{"type": "anyone"}])):
        drive_document(world, mount, name, "Clause", permissions=permissions)
    vector = FakeEmbedder().embed_query("Clause")

    for options in ({}, {"drive": None}, {"drive": None, "allowed_files": {"1AnyFileAtAll"}}):
        found = await search_as(
            request_db_factory, world.eve, world.contrats, vector, MODEL, 10, **options
        )
        assert [p.chunk_id for p in found] == list(uploaded.chunks)


async def test_prefilter_runs_inside_the_sql(
    drive_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution XI, FR-37: the file that is not shared with Eve is exactly on the question, and
    she asks for ONE passage: she gets the next one, so the file was dropped before the limit, in
    the query. One statement, every value bound, and nothing of the file in what comes back."""
    world = drive_world
    question = "Quel montant ?"
    embedder = FakeEmbedder(
        overrides={
            question: unit((0, 1.0)),
            "SECRET": unit((0, 1.0)),
            "Autorisé": unit((0, 1.0), (1, 1.0)),
        }
    )
    world.embedder = embedder
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    drive_document(
        world, mount, "Avenant.pdf", "SECRET", permissions=[shared_with("carole@acme.example")]
    )
    _, allowed = drive_document(
        world, mount, "Cadre.pdf", "Autorisé", permissions=[shared_with(READER)]
    )

    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        with statements(db.connection) as seen:
            found = await search.search(
                db,
                world.eve.id,
                [world.contrats.id],
                embedder.embed_query(question),
                MODEL,
                1,
                drive=search.DriveReader(READER),
            )

    assert [p.document_id for p in found] == [allowed]
    assert len(seen) == 2
    sql, parameters = seen[1]
    assert "drive_items" in sql and "acl_emails" in sql and "acl_uncertain" in sql
    assert READER not in sql and READER in _values(parameters)


async def test_prefilter_never_replaces_the_membership(
    drive_world: World, request_db_factory: RequestDbFactory
) -> None:
    """FR-35: the rights of Drive alone give nothing: Eve is named by a file of « RH », and by one
    of « Ventes » (Globex), bases she is not a member of."""
    world = drive_world
    vector = FakeEmbedder().embed_query("Clause")
    for kb, person in ((world.rh, world.alice), (world.ventes, world.gina)):
        mount = world.mount(kb, world.drive.shared_folder, person)
        drive_document(world, mount, "a.pdf", "Clause", permissions=[shared_with(READER)])
    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        bases = [world.rh.id, world.ventes.id, world.contrats.id]
        reader = search.DriveReader(READER)
        assert await search.search(db, world.eve.id, bases, vector, MODEL, 10, drive=reader) == []


async def test_uploaded_documents_are_unchanged(
    drive_world: World, request_db_factory: RequestDbFactory
) -> None:
    """The uploaded documents do not depend on Drive: same passages, order and scores, with or
    without a reader, with files left out or not, and next to Drive documents."""
    world = drive_world
    for i, words in enumerate(("Clause de préavis", "Clause", "Autre texte")):
        world.indexed_document(world.contrats, [words], name=f"{i}.pdf")
    vector = FakeEmbedder().embed_query("Clause de préavis")

    async def found(**options: Any) -> list[search.Passage]:
        return await search_as(
            request_db_factory, world.eve, world.contrats, vector, MODEL, 10, **options
        )

    before = await found()
    assert len(before) == 3
    assert {(p.drive_file_id, p.drive_path) for p in before} == {(None, None)}
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    file_id, _ = drive_document(world, mount, "d.pdf", "Clause", permissions=None)
    reader = search.DriveReader(READER)
    assert await found() == before
    assert await found(drive=reader, excluded_files={file_id}) == before
    assert await found(drive=reader, allowed_files=set()) == before
    with_drive = await found(drive=reader)
    assert [p for p in with_drive if p.drive_file_id is None] == before
    assert len(with_drive) == 4
    chunks = [p.chunk_id for p in before]
    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        assert await search.still_citable(db, world.eve.id, chunks) == set(chunks)


async def test_drive_path_is_returned(
    drive_world: World, request_db_factory: RequestDbFactory
) -> None:
    """FR-52: the address of a Drive passage has its path in the mounted folder, the name of the
    folder included; the citation carries it."""
    world = drive_world
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    path = [mount.folder_name, "Archives", "<b>2024</b>"]
    drive_document(world, mount, "a.pdf", "Clause", permissions=None, path=path)
    vector = FakeEmbedder().embed_query("Clause")
    (passage,) = await search_as(
        request_db_factory,
        world.eve,
        world.contrats,
        vector,
        MODEL,
        10,
        drive=search.DriveReader(READER),
    )
    assert passage.drive_path == path

    draft = f"Clause [{short_id(passage.chunk_id)}]."
    (citation,) = verify_citations(draft, [passage], {passage.chunk_id}).citations
    assert citation.drive_path == path
