"""The documents a person may give to an analysis (spec 012, T005 and T006; plan « Droits et
Drive »; FR-7, FR-15, FR-17, FR-19; AC-11 to AC-13, service side) or to a workflow (spec 018, T007;
FR-26, FR-28, FR-29, FR-32; AC-17, AC-19, AC-20, service side).

`DocumentAccess` is bound to one person, one organization and the bases of a conversation. It only
lists, searches, reads one document and checks citations; each of them is a short transaction that
reads the memberships again in the SQL. Whatever this person may not read answers as a document
that does not exist.
"""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.errors import ApiError
from app.services import document_access, search
from app.services.document_access import DocumentAccess, plugged_bases
from app.services.drive_access import CheckBounds, own_connection
from app.services.storage import OriginalStore
from tests.conftest import RequestDbFactory, create_test_engine, settings_for_tests
from tests.db.conftest import set_context
from tests.factories import (
    Block,
    IndexedDocument,
    KnowledgeBase,
    Person,
    SeededFile,
    Workflow,
    World,
)
from tests.fakes.drive import DriveItem, FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.google import FakeGoogle
from tests.services.test_drive_access import Checking, checked, checking, principal_of
from tests.services.test_search import as_user, statements, unit

EVERYTHING = 1_000_000  # characters: more than any document of these tests


@asynccontextmanager
async def engine_of_the_test() -> AsyncIterator[AsyncEngine]:
    engine = create_test_engine()
    try:
        yield engine
    finally:
        await engine.dispose()


def access_of(
    world: World,
    engine: AsyncEngine,
    person: Person,
    bases: Sequence[KnowledgeBase],
    settings: Settings | None = None,
) -> DocumentAccess:
    return DocumentAccess(
        engine,
        principal_of(person),
        world.acme,
        [kb.id for kb in bases],
        drive=None,
        embedder=world.embedder,
        settings=settings or settings_for_tests(),
        clock=world.clock,
    )


def drive_access_of(check: Checking, person: Person) -> DocumentAccess:
    """The access of `person` to « Contrats », with Drive as the application has it."""
    world = check.world
    return DocumentAccess(
        check.engine,
        principal_of(person),
        world.acme,
        [world.contrats.id],
        drive=check.drive,
        embedder=world.embedder,
        settings=check.settings,
        clock=world.clock,
    )


def leave(world: World, person: Person, kb: KnowledgeBase) -> None:
    world.execute(
        kb.organization_id,
        "DELETE FROM knowledge_base_members"
        " WHERE organization_id = %s AND knowledge_base_id = %s AND user_id = %s",
        kb.organization_id,
        kb.id,
        person.id,
    )


# --- T005 ---


async def test_only_readable_documents_are_listed_counted_or_read(kb_world: World) -> None:
    """FR-15, AC-11, AC-13 (service side): Eve asks for every base there is. Only the indexed
    documents of « Contrats », which she reads, come out; one of « RH », of Globex, of a base she
    has just lost, not indexed, or never written, all answer the same."""
    world = kb_world
    text = "Préavis de trois mois"
    contract = world.indexed_document(world.contrats, [text, "Pénalités"], name="contrat.pdf")
    lost = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "reader"})
    hidden = [
        world.indexed_document(world.rh, [text], name="rh.pdf"),
        world.indexed_document(world.ventes, [text], name="globex.pdf"),
        world.indexed_document(lost, [text], name="projet.pdf"),
        world.indexed_document(world.contrats, [text], name="erreur.pdf"),
    ]
    world.worker_execute(
        world.acme,
        "UPDATE documents SET status = 'error', error_reason = 'unreadable'"
        " WHERE organization_id = %s AND id = %s",
        world.acme,
        hidden[-1].id,
    )
    waiting = world.document(world.contrats, "attente.pdf")
    bases = [world.contrats, world.rh, world.ventes, lost]

    async with engine_of_the_test() as engine:
        access = access_of(world, engine, world.eve, bases)
        before = await access.list_documents()
        assert [d.document_id for d in before.documents] == [contract.id, hidden[2].id]

        leave(world, world.eve, lost)

        listing = await access.list_documents()
        assert [(d.document_id, d.name, d.knowledge_base_id) for d in listing.documents] == [
            (contract.id, "contrat.pdf", world.contrats.id)
        ]
        assert listing.documents[0].characters == len(text) + len("Pénalités")
        assert listing.incomplete is False
        everyone = [contract.id, waiting, uuid.uuid4(), *(document.id for document in hidden)]
        assert (await access.list_documents(everyone)).documents == listing.documents
        assert {p.document_id for p in await access.search(text, 50)} == {contract.id}
        assert await access.read(contract.id, max_characters=EVERYTHING) is not None
        for document_id in everyone[1:]:
            assert await access.read(document_id, max_characters=EVERYTHING) is None
        chunks = [chunk for document in (contract, *hidden) for chunk in document.chunks]
        assert await access.still_citable([*chunks, uuid.uuid4()]) == set(contract.chunks)

        # A base she reads, but that this conversation is not about.
        elsewhere = access_of(world, engine, world.eve, [world.rh])
        assert await elsewhere.read(contract.id, max_characters=EVERYTHING) is None
        # Bob administers Acme and is a member of no base.
        bob = access_of(world, engine, world.bob, bases)
        assert (await bob.list_documents()).documents == []
        assert await bob.search(text, 50) == []
        assert await bob.read(contract.id, max_characters=EVERYTHING) is None
        assert await bob.still_citable(chunks) == set()


async def test_listing_is_bounded_and_says_so(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Droits et Drive »: 200 documents at most, by name; `incomplete` counts the
    documents this person may read only."""
    world = kb_world
    monkeypatch.setattr("app.services.document_access.MAX_LISTED_DOCUMENTS", 2)
    for name in ("c.pdf", "a.pdf"):
        world.indexed_document(world.contrats, ["Texte"], name=name)
    world.indexed_document(world.rh, ["Texte"], name="b.pdf")
    async with engine_of_the_test() as engine:
        access = access_of(world, engine, world.eve, [world.contrats, world.rh])
        listing = await access.list_documents()
        assert ([d.name for d in listing.documents], listing.incomplete) == (
            ["a.pdf", "c.pdf"],
            False,
        )
        world.indexed_document(world.contrats, ["Texte"], name="b.pdf")
        listing = await access.list_documents()
        assert ([d.name for d in listing.documents], listing.incomplete) == (
            ["a.pdf", "b.pdf"],
            True,
        )


async def test_queries_filter_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: each query names the organization for every table it reads, in addition to
    RLS. Under Acme's RLS context, the same documents asked as if Globex were active are not
    found."""
    world = kb_world
    document = world.indexed_document(world.contrats, ["Préavis"], name="contrat.pdf")
    bases, eve = [world.contrats.id], world.eve.id

    async def read_all(db: Any) -> tuple[int, int]:
        listed = await search.list_documents(db, eve, bases, 10)
        read = await search.read_document(db, eve, bases, document.id, max_characters=EVERYTHING)
        return len(listed), 0 if read is None else len(read.passages)

    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        with statements(db.connection) as seen:
            assert await read_all(db) == (1, 1)
        assert len(seen) == 2
        for sql, _ in seen:
            for table in ("chunks", "documents", "knowledge_base_members"):
                assert f"{table}.organization_id = %(" in sql, (table, sql)
        db.organization_id = world.globex
        assert await read_all(db) == (0, 0)


async def test_document_is_the_ordered_sequence_of_its_passages(kb_world: World) -> None:
    """FR-7, plan P5 and « Lire un document »: a document is its passages in the order of the
    text, up to the share of the plan; when it is too long, those nearest to the request are taken
    first, then given in the order of the text."""
    world = kb_world
    wish = "Les pénalités"
    texts = [f"{letter}{'x' * 9}" for letter in "abcd"]  # 10 characters each
    distances = [0.1, 0.4, 0.2, 0.3]
    embedder = FakeEmbedder(
        overrides={wish: unit((0, 1.0))}
        | {t: unit((0, 1.0), (1, d)) for t, d in zip(texts, distances, strict=True)}
    )
    world.embedder = embedder
    document = world.indexed_document(
        world.contrats,
        [Block(t, heading_path=("Titre",), page=n) for n, t in enumerate(texts, start=1)],
        name="long.pdf",
    )
    async with engine_of_the_test() as engine:
        access = access_of(world, engine, world.eve, [world.contrats])

        whole = await access.read(document.id, max_characters=40)
        assert whole is not None
        assert (whole.document_id, whole.name, whole.characters) == (document.id, "long.pdf", 40)
        assert [p.chunk_id for p in whole.passages] == list(document.chunks)
        assert [(p.text, p.page_start, p.heading_path) for p in whole.passages] == [
            (text, n, ["Titre"]) for n, text in enumerate(texts, start=1)
        ]
        assert whole.complete

        # Never beyond the share, even when a passage would only overflow by one character.
        start = await access.read(document.id, max_characters=39)
        assert start is not None and not start.complete
        assert [p.text for p in start.passages] == texts[:3]
        assert start.characters == 40  # of the document, whatever was taken

        near = await access.vector_of(wish)
        nearest = await access.read(document.id, max_characters=30, near=near)
        assert nearest is not None and not nearest.complete
        assert [p.text for p in nearest.passages] == [texts[0], texts[2], texts[3]]

        # Vectors of another version of the model cannot be compared: the order of the text.
        world.embedder = FakeEmbedder("fake-embedder@2")
        other = access_of(world, engine, world.eve, [world.contrats])
        first = await other.read(document.id, max_characters=30, near=near)
        assert first is not None and [p.text for p in first.passages] == texts[:3]


async def test_no_connection_is_held_while_a_text_is_embedded(kb_world: World) -> None:
    """Plan P7: the embedding service answers with no connection held; unavailable, it is the 503
    of a direct search."""
    world = kb_world
    world.indexed_document(world.contrats, ["Préavis"])
    held: list[int] = []

    class Watching(FakeEmbedder):
        def embed_query(self, text: str) -> list[float]:
            held.append(engine.sync_engine.pool.checkedout())  # type: ignore[attr-defined]
            return super().embed_query(text)

    async with engine_of_the_test() as engine:
        world.embedder = Watching()
        access = access_of(world, engine, world.eve, [world.contrats])
        assert len(await access.search("Préavis", 8)) == 1
        assert held == [0]

        world.embedder = FakeEmbedder(available=False)
        with pytest.raises(ApiError, match="embedding_model_unavailable"):
            await access_of(world, engine, world.eve, [world.contrats]).search("Préavis", 8)


# --- Spec 035, T008 ---


async def bytes_of(access: DocumentAccess, document_id: uuid.UUID) -> bytes | None:
    async with access.original(document_id) as original:
        return None if original is None else original.path.read_bytes()


def files_in(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


async def test_the_original_of_an_upload_needs_the_rights_of_now(
    kb_world: World, tmp_path: Path
) -> None:
    """Spec 035, FR-1: the file itself, only while its passages may be read."""
    world = kb_world
    content = b"Client;Montant\nDupont;3\n"
    mine = world.indexed_document(world.contrats, ["Client", "Dupont"], name="v.csv")
    gone = world.indexed_document(world.contrats, ["Client"], name="absent.csv")
    others = [
        world.indexed_document(world.rh, ["Client"], name="rh.csv"),
        world.indexed_document(world.ventes, ["Client"], name="globex.csv"),
    ]
    settings = settings_for_tests(originals_dir=tmp_path / "originals")
    store = OriginalStore.from_settings(settings)
    for document in (mine, *others):
        path = store.path_for(document.knowledge_base.organization_id, document.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    async with engine_of_the_test() as engine:
        access = access_of(
            world, engine, world.eve, [world.contrats, world.rh, world.ventes], settings
        )
        async with access.original(mine.id) as original:
            assert original is not None
            assert (original.media_type, original.path.read_bytes()) == ("csv", content)
            assert original.first.chunk_id == mine.chunks[0]
        for document_id in (gone.id, *(document.id for document in others), uuid.uuid4()):
            assert await bytes_of(access, document_id) is None
        leave(world, world.eve, world.contrats)
        assert await bytes_of(access, mine.id) is None


# --- T006 ---


class DriveBase:
    """« Contrats » with a mounted folder: files that Eve may, or may not, open in Drive."""

    def __init__(self, world: World, fake_drive: FakeDrive) -> None:
        self.world, self.fake_drive = world, fake_drive
        self.mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
        world.connect_drive(world.carole)
        self.connection = world.connect_drive(world.eve)

    def file(
        self, name: str, *, shared: bool = True, acl: Sequence[str] | None = None
    ) -> tuple[uuid.UUID, DriveItem]:
        """An indexed file (« Texte de `name` »); `shared`: Eve may open it in Drive; `acl`: the
        copied rights are certain, and name these addresses only."""
        item = self.fake_drive.add_file(name, parent=self.mount.folder_id)
        if shared:
            self.fake_drive.share(item.id, user=self.world.eve.email)
        (seeded,) = self.world.seed_drive_documents(
            self.mount, SeededFile(name, blocks=(f"Texte de {name}",), file=item)
        )
        if acl is not None:
            self.world.worker_execute(
                self.world.acme,
                "UPDATE drive_items SET acl_emails = %s, acl_uncertain = false WHERE id = %s",
                list(acl),
                seeded.item_id,
            )
        assert seeded.document_id is not None
        return seeded.document_id, item

    def chunks(self, document_id: uuid.UUID) -> list[uuid.UUID]:
        rows = self.world.query(
            self.world.acme, "SELECT id FROM chunks WHERE document_id = %s", document_id
        )
        return [row["id"] for row in rows]


@pytest.fixture
def drive_base(drive_world: World, fake_drive: FakeDrive) -> DriveBase:
    return DriveBase(drive_world, fake_drive)


async def names(access: DocumentAccess) -> list[str]:
    return [document.name for document in (await access.list_documents()).documents]


async def gives(access: DocumentAccess, base: DriveBase, document_id: uuid.UUID) -> set[str]:
    """What still comes out of a document, by each of the four readings."""
    chunks = base.chunks(document_id)
    found = {
        "list": bool((await access.list_documents([document_id])).documents),
        "search": document_id in {p.document_id for p in await access.search("Texte", 50)},
        "read": await access.read(document_id, max_characters=EVERYTHING) is not None,
        "cite": await access.still_citable(chunks) == set(chunks),
    }
    return {reading for reading, given in found.items() if given}


EVERY_READING = {"list", "search", "read", "cite"}


async def test_drive_is_checked_before_counting(drive_base: DriveBase) -> None:
    """FR-17, AC-12 (service side): of the Drive files, only those that Google lets Eve open now,
    asked with her own token, are listed, counted, searched, read or cited. Ruled out by the
    copied rights (Google is not even asked), refused live, or without an answer: nothing."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    uploaded = world.indexed_document(world.contrats, ["Texte déposé"], name="a.pdf").id
    allowed, _ = drive_base.file("b.pdf")
    ruled_out, ruled_out_file = drive_base.file("c.pdf", acl=[world.carole.email])
    refused, _ = drive_base.file("d.pdf", shared=False)
    silent, silent_file = drive_base.file("e.pdf")
    fake_drive.fail("server_error", operation="files.get", file_id=silent_file.id)
    fake_drive.clear_requests()

    async with checking(world) as check:
        access = drive_access_of(check, world.eve)
        listing = await access.list_documents()
        assert [d.document_id for d in listing.documents] == [uploaded, allowed]
        assert listing.incomplete is False
        for document_id in (uploaded, allowed):
            assert await gives(access, drive_base, document_id) == EVERY_READING
        for document_id in (ruled_out, refused, silent):
            assert await gives(access, drive_base, document_id) == set()

        asked = checked(fake_drive)
        assert {account for account, _ in asked} == {world.eve.email}  # never the holder's
        assert ruled_out_file.id not in {file_id for _, file_id in asked}

        # Drive not permitted any more in this organization, then disconnected: read each time.
        role = "UPDATE memberships SET role = %s WHERE organization_id = %s AND user_id = %s"
        world.execute(world.acme, role, "guest", world.acme, world.eve.id)
        assert await gives(access, drive_base, allowed) == set()
        assert await gives(access, drive_base, uploaded) == EVERY_READING
        world.execute(world.acme, role, "member", world.acme, world.eve.id)
        assert await gives(access, drive_base, allowed) == EVERY_READING
        world.forget_drive(world.eve)
        assert await gives(access, drive_base, allowed) == set()


@pytest.mark.parametrize("silent", ["file", "token"])
async def test_time_of_drive_is_bounded(
    drive_base: DriveBase, monkeypatch: pytest.MonkeyPatch, silent: str
) -> None:
    """Plan P4: Google that never answers, for a file or for the access token, holds neither the
    preparation nor a reading beyond their bounds; the Drive documents are left out in silence,
    and an uploaded one waits for nothing."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    uploaded = world.indexed_document(world.contrats, ["Texte déposé"], name="a.pdf").id
    document_id, item = drive_base.file("b.pdf")
    for bounds in ("PREPARATION", "READING", "WRITING"):
        monkeypatch.setattr(document_access, bounds, CheckBounds(files=20, seconds=0.3))

    async def never_answers(request: httpx.Request) -> httpx.Response:
        waits = item.id in request.url.path if silent == "file" else "token" in request.url.path
        if waits:
            await asyncio.sleep(60)
        return fake_drive.handler(request)

    async with checking(world, never_answers) as check:
        access = drive_access_of(check, world.eve)
        began = time.monotonic()
        assert await names(access) == ["a.pdf"]
        assert await gives(access, drive_base, document_id) == set()
        assert await gives(access, drive_base, uploaded) == EVERY_READING
        assert time.monotonic() - began < 10


@pytest.mark.parametrize("reading", ["list", "search", "read", "cite"])
@pytest.mark.parametrize("withdrawn", [True, False], ids=["retire", "en_retard"])
async def test_refused_token_is_renewed_or_marks_the_connection(
    drive_base: DriveBase, fake_google: FakeGoogle, reading: str, withdrawn: bool
) -> None:
    """T077 (AC-7, FR-8): the readings of the Analyst and of the workflows too see an access token
    refused by Drive: renewed, the person loses nothing; the access withdrawn at Google, nothing
    of Drive comes out and the connection is « to be renewed »."""
    world = drive_base.world
    document_id, _ = drive_base.file("b.pdf")
    chunks = drive_base.chunks(document_id)
    async with checking(world) as check:
        access = drive_access_of(check, world.eve)
        assert await names(access) == ["b.pdf"]
        fake_google.forget_access_tokens()
        if withdrawn:
            fake_google.revoke_grants_of(world.google_account(world.eve))
        world.clock.advance(minutes=5, seconds=1)

        given = {
            "list": lambda: access.list_documents([document_id]),
            "search": lambda: access.search("Texte", 50),
            "read": lambda: access.read(document_id, max_characters=EVERYTHING),
            "cite": lambda: access.still_citable(chunks),
        }[reading]
        found = await given()
        if reading == "list":
            found = found.documents
        assert bool(found) is not withdrawn
        connection = await own_connection(check.engine, principal_of(world.eve), world.acme)
        assert connection is not None
        assert connection.status == ("reconnect_required" if withdrawn else "connected")


async def test_preparation_and_reading_have_their_own_bounds(
    drive_base: DriveBase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Droits et Drive »: the list and the searches of a preparation share one bound (200
    files, 20 s); a reading asks about its own file, whatever they have used."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    assert CheckBounds(files=200, seconds=20) == document_access.PREPARATION
    assert CheckBounds(files=1, seconds=5) == document_access.READING
    assert CheckBounds(files=20, seconds=10) == document_access.WRITING
    documents = [drive_base.file(f"{n}.pdf") for n in range(3)]
    monkeypatch.setattr(document_access, "PREPARATION", CheckBounds(files=2, seconds=20))
    fake_drive.clear_requests()

    async with checking(world) as check:
        access = drive_access_of(check, world.eve)
        assert await names(access) == ["0.pdf", "1.pdf"]
        assert len(await access.search("Texte", 50)) == 2  # the third is not asked any more
        assert len(checked(fake_drive)) == 2
        assert await access.read(documents[2][0], max_characters=EVERYTHING) is not None

        # On the clock: an answer after 5 s does not count for a reading.
        world.clock.advance(minutes=6)
        fake_drive.fail("delay", operation="files.get", seconds=5.5)
        assert await access.read(documents[0][0], max_characters=EVERYTHING) is None
        # The same answer is in time for the writing, not before a part of a document.
        chunks = drive_base.chunks(documents[0][0])
        assert await access.still_citable(chunks, bounds=document_access.READING) == set()
        assert await access.still_citable(chunks) == set(chunks)


async def test_the_original_of_a_drive_file_comes_with_the_token_of_the_reader(
    drive_base: DriveBase, tmp_path: Path
) -> None:
    """Spec 035, FR-1: brought for this person only while Google lets them open it, and never
    kept."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    document_id, item = drive_base.file("ventes.csv")
    fake_drive.set_content(item.id, b"Client;Montant\nDupont;3\n")
    refused, _ = drive_base.file("autres.csv", shared=False)
    wrong, false_table = drive_base.file("faux.xlsx")
    fake_drive.set_content(false_table.id, b"MZ not a workbook")

    async with checking(world, staging_dir=tmp_path) as check:
        access = drive_access_of(check, world.eve)
        assert await bytes_of(access, document_id) == b"Client;Montant\nDupont;3\n"
        assert await bytes_of(access, refused) is None
        assert await bytes_of(access, wrong) is None
        downloads = [r for r in fake_drive.requests if r.operation == "files.media"]
        assert [(r.account, r.file_id) for r in downloads] == [
            (world.eve.email, item.id),
            (world.eve.email, false_table.id),
        ]
        assert not files_in(tmp_path)
        fake_drive.unshare(item.id, world.eve.email)
        world.clock.advance(minutes=6)
        assert await bytes_of(access, document_id) is None
        assert len([r for r in fake_drive.requests if r.operation == "files.media"]) == 2


async def test_hidden_file_takes_the_place_of_no_other(
    drive_base: DriveBase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-17, plan « Droits et Drive »: the list holds the first documents Eve may read, and says
    whether there are others among those only. No file is asked about when it cannot be there."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    monkeypatch.setattr(document_access, "MAX_LISTED_DOCUMENTS", 2)
    for name in ("a.pdf", "b.pdf"):
        drive_base.file(name, shared=False)
    for name in ("c.pdf", "d.pdf"):
        drive_base.file(name)
    async with checking(world) as check:
        listing = await drive_access_of(check, world.eve).list_documents()
        assert ([d.name for d in listing.documents], listing.incomplete) == (
            ["c.pdf", "d.pdf"],
            False,
        )
        drive_base.file("e.pdf")
        listing = await drive_access_of(check, world.eve).list_documents()
        assert ([d.name for d in listing.documents], listing.incomplete) == (
            ["c.pdf", "d.pdf"],
            True,
        )

        for name in ("0.pdf", "1.pdf", "2.pdf"):
            world.indexed_document(world.contrats, ["Texte"], name=name)
        world.clock.advance(minutes=6)
        fake_drive.clear_requests()
        listing = await drive_access_of(check, world.eve).list_documents()
        assert ([d.name for d in listing.documents], listing.incomplete) == (
            ["0.pdf", "1.pdf"],
            True,
        )
        assert checked(fake_drive) == []


async def test_each_check_asks_again_after_the_cache(drive_base: DriveBase) -> None:
    """AC-13: each reading asks again; a share withdrawn in Drive takes effect once the answer of
    Google is older than five minutes, for the same `DocumentAccess`, whatever it gave before."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    document_id, item = drive_base.file("a.pdf")
    async with checking(world) as check:
        access = drive_access_of(check, world.eve)
        assert await gives(access, drive_base, document_id) == EVERY_READING
        assert len(checked(fake_drive)) == 1
        fake_drive.unshare(item.id, world.eve.email)

        world.clock.advance(minutes=4, seconds=59)
        assert await gives(access, drive_base, document_id) == EVERY_READING
        assert len(checked(fake_drive)) == 1

        world.clock.advance(seconds=2)
        assert await gives(access, drive_base, document_id) == set()


async def test_no_connection_is_held_while_google_answers(drive_base: DriveBase) -> None:
    """CLAUDE.md « Attentes longues »: neither for the access token, nor for a check."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    document_id, _ = drive_base.file("a.pdf")
    held: list[int] = []

    def watching(request: httpx.Request) -> httpx.Response:
        held.append(check.engine.sync_engine.pool.checkedout())  # type: ignore[attr-defined]
        return fake_drive.handler(request)

    async with checking(world, watching) as check:
        access = drive_access_of(check, world.eve)
        await names(access)
        world.clock.advance(minutes=6)
        await access.read(document_id, max_characters=EVERYTHING)
        world.clock.advance(minutes=6)
        await access.still_citable(drive_base.chunks(document_id))
    assert len(checked(fake_drive)) == 3
    assert set(held) == {0}


# --- spec 018, T007: the documents of a workflow ---


def workflow_access(
    world: World,
    engine: AsyncEngine,
    person: Person,
    workflow: Workflow,
    launched: Sequence[KnowledgeBase],
    **drive: Any,
) -> DocumentAccess:
    """The access of a run of `workflow`, launched on the bases `launched`."""
    return DocumentAccess(
        engine,
        principal_of(person),
        world.acme,
        plugged_bases(workflow.id, [kb.id for kb in launched]),
        **{
            "drive": None,
            "embedder": world.embedder,
            "settings": settings_for_tests(),
            "clock": world.clock,
            **drive,
        },
    )


def as_owner(world: World, workflow: Workflow, statement: str, *params: Any) -> None:
    """Change the workflow as its owner's requests do, in the context of its organization."""
    set_context(world.conn, org=workflow.organization_id, user=workflow.owner.id)
    assert world.conn.execute(statement, params).rowcount == 1  # type: ignore[arg-type]
    world.conn.commit()


def unplug(world: World, workflow: Workflow, kb: KnowledgeBase) -> None:
    as_owner(
        world,
        workflow,
        "DELETE FROM workflow_knowledge_bases WHERE workflow_id = %s AND knowledge_base_id = %s",
        workflow.id,
        kb.id,
    )


def plug(world: World, workflow: Workflow, kb: KnowledgeBase) -> None:
    as_owner(
        world,
        workflow,
        "INSERT INTO workflow_knowledge_bases VALUES (%s, %s, %s, %s)",
        workflow.organization_id,
        workflow.id,
        kb.id,
        world.now,
    )


EVERY_WORKFLOW_READING = {*EVERY_READING, "passages", "recent"}


async def given(access: DocumentAccess, *documents: IndexedDocument) -> list[set[str]]:
    """What comes out of each document, by each reading of a workflow."""
    listed = {d.document_id for d in (await access.list_documents()).documents}
    since = access._clock.now() - timedelta(days=7)
    recent = {d.document_id for d in (await access.list_documents(added_since=since)).documents}
    searched = {p.document_id for p in await access.search("Texte", 60)}
    results = []
    for document in documents:
        found = {
            "list": document.id in listed,
            "recent": document.id in recent,
            "search": document.id in searched,
            "read": await access.read(document.id, max_characters=EVERYTHING) is not None,
            "cite": bool(await access.still_citable(document.chunks)),
            "passages": bool(await access.passages(document.chunks)),
        }
        results.append({reading for reading, yes in found.items() if yes})
    return results


async def test_bases_are_read_again_each_time(kb_world: World) -> None:
    """FR-26, FR-32, AC-20: one access, used all along a run. A base unplugged, or that Eve can no
    longer read, gives nothing more from the next reading on; one plugged after the launch gives
    nothing; a workflow deleted, nothing at all. The fixed list of the Analyst knows no workflow,
    and its bases follow the memberships only."""
    world, every, nothing = kb_world, EVERY_WORKFLOW_READING, set[str]()
    readers = {world.carole: "owner", world.eve: "reader"}
    projects = world.kb("Projets", world.acme, members=readers)
    later = world.kb("Achats", world.acme, members=readers)
    launched = [world.contrats, projects]
    documents = [world.indexed_document(kb, [f"Texte {kb.name}"]) for kb in (*launched, later)]
    workflow = world.workflow(world.eve, launched)
    hers = world.workflow(world.carole, launched)

    async with engine_of_the_test() as engine:
        access = workflow_access(world, engine, world.eve, workflow, launched)
        fixed = access_of(world, engine, world.eve, launched)
        assert await given(access, *documents) == [every, every, nothing]
        assert await given(fixed, *documents) == [every, every, nothing]

        plug(world, workflow, later)
        assert await given(access, *documents) == [every, every, nothing]
        unplug(world, workflow, projects)
        assert await given(access, *documents) == [every, nothing, nothing]
        assert await given(fixed, *documents) == [every, every, nothing]
        plug(world, workflow, projects)
        assert await given(access, *documents) == [every, every, nothing]

        leave(world, world.eve, projects)  # still plugged
        assert await given(access, *documents) == [every, nothing, nothing]
        assert await given(fixed, *documents) == [every, nothing, nothing]

        # In a run of someone else's workflow (spec 020), Eve reads what she may read herself, and
        # nothing of a base that only its owner reads. Whether she may launch it is decided before.
        other = workflow_access(world, engine, world.eve, hers, launched)
        assert await given(other, *documents) == [every, nothing, nothing]

        as_owner(world, workflow, "DELETE FROM workflows WHERE id = %s", workflow.id)
        assert await given(access, *documents) == [nothing] * 3


async def test_base_unplugged_while_google_answers(drive_base: DriveBase) -> None:
    """AC-20: the bases are read again after the answer of Google too, which takes its time."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    workflow = world.workflow(world.eve, [world.contrats])
    document_id, _ = drive_base.file("a.pdf")
    chunks = drive_base.chunks(document_id)
    plugged = True

    def unplugging(request: httpx.Request) -> httpx.Response:
        nonlocal plugged
        if plugged and "/files/" in request.url.path:
            unplug(world, workflow, world.contrats)
            plugged = False
        return fake_drive.handler(request)

    async with checking(world, unplugging) as check:
        access = workflow_access(
            world,
            check.engine,
            world.eve,
            workflow,
            [world.contrats],
            drive=check.drive,
            settings=check.settings,
        )
        for reading in (
            lambda: access.read(document_id, max_characters=EVERYTHING),
            lambda: access.passages(chunks),
            lambda: access.still_citable(chunks),
            lambda: names(access),
            lambda: access.search("Texte", 60),
        ):
            if not plugged:
                plug(world, workflow, world.contrats)
                plugged = True
                world.clock.advance(minutes=6)  # Google is asked again
            assert not await reading()
            assert not plugged, "Google was not asked"


async def test_recent_documents_newest_first(drive_base: DriveBase) -> None:
    """FR-29, AC-17, AC-19: of the documents added 10, 30 and 40 days ago, those of the last 30
    days, the last added first. A Drive file that Eve may not open, or about which Google says
    nothing, changes nothing: neither the list, nor what is said of the others."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    world.indexed_document(world.contrats, ["Texte"], name="a.pdf")
    _, too_old = drive_base.file("b.pdf")
    world.clock.advance(days=10)
    world.indexed_document(world.contrats, ["Texte"], name="z.pdf")
    world.clock.advance(days=20)
    world.indexed_document(world.contrats, ["Texte", "Suite"], name="y.pdf")
    drive_base.file("x.pdf")
    world.clock.advance(days=10)
    since = world.now - timedelta(days=30)

    async def listings() -> list[document_access.Listing]:
        async with checking(world) as check:
            access = drive_access_of(check, world.eve)
            return [await access.list_documents(added_since=since, limit=limit) for limit in (2, 3)]

    without = await listings()
    assert [([d.name for d in found.documents], found.incomplete) for found in without] == [
        (["x.pdf", "y.pdf"], True),  # the same day: by name
        (["x.pdf", "y.pdf", "z.pdf"], False),
    ]
    assert without[0].documents[1].characters == len("TexteSuite")
    assert too_old.id not in {file_id for _, file_id in checked(fake_drive)}

    for name in ("0.pdf", "00.pdf", "000.pdf"):  # with « 1.pdf », as many as the list and one more
        drive_base.file(name, shared=False)
    _, silent = drive_base.file("1.pdf")
    fake_drive.fail("server_error", operation="files.get", file_id=silent.id)
    drive_base.file("2.pdf", acl=[world.carole.email])
    assert await listings() == without
    assert silent.id in {file_id for _, file_id in checked(fake_drive)}

    async with engine_of_the_test() as engine:
        access = access_of(world, engine, world.eve, [world.contrats])
        day = world.now - timedelta(days=30, seconds=-1)
        found = await access.list_documents(added_since=day)
        assert [d.name for d in found.documents] == ["y.pdf"]


async def test_passages_by_id_need_the_rights_of_now(drive_base: DriveBase) -> None:
    """FR-26, FR-28, FR-29, AC-20: the texts of passages known by their identifiers, in the order
    asked, with what a source shows. One of a base lost, of a document deleted, of another
    organization, or of a Drive file refused or without an answer is absent, like one that never
    existed."""
    world, fake_drive = drive_base.world, drive_base.fake_drive
    lost = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "reader"})
    world.add_member(world.globex, world.eve, "member")
    world.add_kb_member(world.ventes, world.eve, "reader")
    kept = world.indexed_document(
        world.contrats,
        [Block("Préavis", heading_path=("Fin",), page=3), "Pénalités"],
        name="contrat.pdf",
    )
    deleted = world.indexed_document(world.contrats, ["Supprimé"])
    project = world.indexed_document(lost, ["Projet"])
    globex = world.indexed_document(world.ventes, ["Globex"])
    files = {name: drive_base.file(f"{name}.pdf") for name in ("open", "refused", "silent")}
    chunk = {name: drive_base.chunks(document_id)[0] for name, (document_id, _) in files.items()}
    bases = [world.contrats, lost, world.ventes]
    asked = [
        chunk["silent"],
        kept.chunks[1],
        *project.chunks,
        chunk["refused"],
        *globex.chunks,
        chunk["open"],
        *deleted.chunks,
        uuid.uuid4(),
        kept.chunks[0],
    ]

    async with checking(world) as check:
        access = DocumentAccess(
            check.engine,
            principal_of(world.eve),
            world.acme,
            [kb.id for kb in bases],
            drive=check.drive,
            embedder=world.embedder,
            settings=check.settings,
            clock=world.clock,
        )

        async def texts() -> list[str]:
            found = await access.passages(asked)
            assert {p.chunk_id for p in found} == await access.still_citable(asked)
            return [p.text for p in found]

        everything = [
            "Texte de silent.pdf",
            "Pénalités",
            "Projet",
            "Texte de refused.pdf",
            "Texte de open.pdf",
            "Supprimé",
            "Préavis",
        ]
        assert await texts() == everything

        leave(world, world.eve, lost)
        world.execute(world.acme, "DELETE FROM documents WHERE id = %s", deleted.id)
        fake_drive.unshare(files["refused"][1].id, world.eve.email)
        fake_drive.fail("server_error", operation="files.get", file_id=files["silent"][1].id)
        world.clock.advance(minutes=6)
        assert await texts() == ["Pénalités", "Texte de open.pdf", "Préavis"]

        source = (await access.passages([kept.chunks[0]]))[0]
        assert (source.chunk_id, source.document_id, source.knowledge_base_id) == (
            kept.chunks[0],
            kept.id,
            world.contrats.id,
        )
        assert (source.document_name, source.page_start, source.heading_path) == (
            "contrat.pdf",
            3,
            ["Fin"],
        )
        assert (source.location_kind, source.drive_path) == ("page", None)
        from_drive = (await access.passages([chunk["open"]]))[0]
        assert from_drive.drive_path == [drive_base.mount.folder_name]
        assert await access.passages([]) == []


async def test_queries_of_a_workflow_filter_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: the plugged bases name the organization, and the passages by identifier the
    organization and the person, in addition to RLS: under Eve's context, asked as if Globex were
    active, nothing is found. Since spec 020 a run may be of someone else's workflow: its bases are
    the same for everyone, and only the passages depend on who asks."""
    world, bases = kb_world, [kb_world.contrats.id]
    document = world.indexed_document(world.contrats, ["Préavis"])
    workflow = world.workflow(world.eve, [world.contrats])
    now = plugged_bases(workflow.id, bases)

    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        with statements(db.connection) as seen:
            assert list(await now(db)) == bases
            found = await search.passages_by_id(db, world.eve.id, bases, document.chunks)
            assert set(found) == set(document.chunks)
        assert [
            all(f"{table}.organization_id = %(" in sql for table in tables)
            for (sql, _), tables in zip(
                seen,
                (["workflow_knowledge_bases"], ["chunks", "documents", "knowledge_base_members"]),
                strict=True,
            )
        ] == [True, True]
        db.user_id = world.carole.id
        assert list(await now(db)) == bases
        assert await search.passages_by_id(db, world.bob.id, bases, document.chunks) == {}
        db.user_id, db.organization_id = world.eve.id, world.globex
        assert list(await now(db)) == []
        assert await search.passages_by_id(db, world.eve.id, bases, document.chunks) == {}
