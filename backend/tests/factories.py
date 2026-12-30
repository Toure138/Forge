"""Test world for API tests (spec 001): organizations Acme and Globex, users, memberships and
sessions, and one authenticated client per user.

Default world (fixture `world` in `tests/conftest.py`):

| Organization | Owner | Admin | Member | Guest |
|---|---|---|---|---|
| Acme   | Alice | Bob | Carole | Dave |
| Globex | Gina  |     |        |      |

- Users and sessions are created by the application's own services (`upsert_user`,
  `create_session`), on the test database, with the fake clock's `now`.
- Organizations and memberships are inserted as `forge_app` under the organization's context, like
  the API: with FORCE ROW LEVEL SECURITY, nothing else can write there.
- `world.client_as(person, org)` is a browser signed in as `person`: session cookie,
  `X-CSRF-Token` and (optionally) `X-Organization-Id` are set on every request. Each call builds
  its own application (never two `TestClient` on the same app: each lifespan replaces the engine);
  all of them share the fake clock, the fake Google and the database.
- Reads and writes done here are committed at once (`pg_app` is not in autocommit): the API sees
  them, and no lock is left behind.

Spec 004 (fixture `kb_world`, T011): the same world, plus `populate_knowledge_bases()` (RP7:
`populate()` is unchanged, so the tests of specs 001 and 003 keep their world):

| Base | Organization | Level | Members |
|---|---|---|---|
| Contrats (`world.contrats`) | Acme   | standard     | Carole owner, Eve reader |
| RH (`world.rh`)             | Acme   | confidential | Alice owner |
| Ventes (`world.ventes`)     | Globex | standard     | Gina owner |

Eve (`world.eve`) is a Member of Acme. `world.kb(name, org, level, members={person: role})` adds
a base (« Projets », on demand). Documents are written as the platform writes them: the row and
its ingestion job by `forge_app` (the upload), then the status, the passages and the deletion of
the job by `forge_worker` under the organization's context (the worker): `world.document(kb,
name, status=…, reason=…)`, `world.indexed_document(kb, blocks)` (one passage per block, vectors
of `FakeEmbedder`). `world.worker_query` / `world.worker_execute` read and write as `forge_worker`.
`world.original(document)` puts a document's original in `world.store` (the `OriginalStore` of
the test, in `tmp_path`, shared by every `client_as` application unless `store=` is given).

Spec 006 (fixture `drive_world`, T018): the `kb_world`, plus `populate_drive(fake_drive)`: Frank
(`world.frank`), Member of Acme and Reader of « Contrats », and the fake Drive of the spec's
« Critères d'acceptation » (`world.drive`, files of `tests/corpus/drive/`):

| Item | Owner | Also readable by |
|---|---|---|
| « Contrats partagés » (folder)               | Carole | — |
| ├ « Contrat-cadre.pdf »                      | Carole | Eve, Alice |
| ├ « Avenant confidentiel » (Google document) | Carole | — |
| ├ « Procédure badges » (Google document)     | Carole | group juridique@acme.example (Eve) |
| ├ « Tarifs » (Google spreadsheet, 2 sheets)  | Carole | Eve |
| └ « Archives » (folder)                      | Carole | — |
|   └ « Ancien-contrat.pdf »                   | Carole | Eve |
| « Notes Eve » (folder)                       | Eve    | — |
| « Privé » (folder)                           | Carole | — |

Bob is not in the group juridique@acme.example.

Every person has a Google account (`world.google_account(person)`: their Forge `google_sub` and
email). `world.connect_drive(person, status=…)` writes the Drive connection the callback would
write: an offline grant of the fake Google, its refresh token encrypted with the test key
(`DRIVE_TEST_SETTINGS` of `tests/conftest.py`). `world.mount(kb, folder, by, **overrides)` writes
the mount the API would write (T027), `world.seed_drive_documents(mount, SeededFile(…), …)` the
files and documents the worker would write (T029): nothing asked of the fake Drive, nothing
audited.

Every `client_as` application talks to the fake Drive (which hands sign-in requests to the fake
Google).

Spec 009: `world.agent(owner, kbs, shared_with=…, shared_with_organization=…)` writes a configured
agent, whatever the rights of its owner; `world.agent_row(agent)` reads it back.

Spec 018: `world.workflow(owner, kbs, steps=…)` writes a workflow of `owner`, the comparison of
the spec by default, whatever their rights; `world.workflow_row(workflow)` reads it back. Spec
020: `shared_with=…` and `shared_with_organization=…`, as for an agent.
"""

import asyncio
import hashlib
import unicodedata
import uuid
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path, PurePath
from typing import Any

import psycopg
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from sqlalchemy.pool import NullPool

from app.auth.provider import VerifiedIdentity
from app.auth.sessions import SESSION_COOKIE, NewSession, create_session
from app.auth.users import User, normalize_email, upsert_user
from app.core.aio import selector_loop_factory
from app.core.llm import Catalog
from app.db import tables
from app.db.context import RequestDb, request_transaction
from app.drive.tokens import TokenCipher
from app.services.storage import OriginalStore
from tests.corpus.drive import generate_corpus as drive_corpus
from tests.db.conftest import (
    DEFAULT_MODEL_ID,
    insert,
    insert_chunk,
    organization_rules,
    set_context,
)
from tests.fakes.clock import FakeClock
from tests.fakes.drive import DOCUMENT, DOCX, SPREADSHEET, XLSX, DriveItem, FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.google import FakeGoogle, GoogleAccount, OfflineGrant
from tests.fakes.models import FakeModels

ORG_HEADER = "X-Organization-Id"
CSRF_HEADER = "X-CSRF-Token"


@dataclass(frozen=True)
class Person:
    """A user of the test world, with a valid session (token and CSRF token)."""

    key: str
    id: uuid.UUID
    name: str
    email: str
    session_token: str
    csrf_token: str
    google_sub: str = ""  # spec 006: the `sub` of their Google account (`users.google_sub`)


DEFAULT_PEOPLE = (
    ("alice", "Alice Martin", "alice@acme.example"),
    ("bob", "Bob Durand", "bob@acme.example"),
    ("carole", "Carole Petit", "carole@acme.example"),
    ("dave", "Dave Moreau", "dave@gmail.com"),
    ("gina", "Gina Rossi", "gina@globex.example"),
)
DEFAULT_MEMBERSHIPS = {
    "Acme": {"alice": "owner", "bob": "admin", "carole": "member", "dave": "guest"},
    "Globex": {"gina": "owner"},
}

# Spec 004 (`populate_knowledge_bases`, fixture `kb_world`). Roles are test data here: their
# meaning lives in `app/core/authz.py` only (the CHECK constraints accept `tables.ROLE_VALUES` and
# `tables.KNOWLEDGE_BASE_ROLE_VALUES`).
KB_PEOPLE = (("eve", "Eve Lambert", "eve@acme.example"),)
KB_MEMBERSHIPS = {"Acme": {"eve": "member"}}
# (name, organization, level, {person: base role}); the first member is the creator.
REFERENCE_BASES = (
    ("Contrats", "Acme", "standard", {"carole": "owner", "eve": "reader"}),
    ("RH", "Acme", "confidential", {"alice": "owner"}),
    ("Ventes", "Globex", "standard", {"gina": "owner"}),
)
REFERENCE_BASE_ATTRIBUTES = {"Contrats": "contrats", "RH": "rh", "Ventes": "ventes"}

# Spec 006 (`populate_drive`, fixture `drive_world`).
DRIVE_PEOPLE = (("frank", "Frank Garnier", drive_corpus.ACCOUNTS["frank"]),)
DRIVE_MEMBERSHIPS = {"Acme": {"frank": "member"}}
DRIVE_BASE_MEMBERS = {"Contrats": {"frank": "reader"}}

# File extension → `documents.media_type` (FR-15; mirror of the upload's list, plan « Dépôt »).
MEDIA_TYPES_BY_EXTENSION = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".xlsx": "xlsx",
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".tif": "tiff",
    ".tiff": "tiff",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".csv": "csv",
    ".html": "html",
    ".htm": "html",
}
# The worker's lease (Settings.ingestion_lease_seconds default), for a `processing` document.
LEASE = timedelta(seconds=120)


@dataclass(frozen=True)
class KnowledgeBase:
    """A knowledge base of the test world."""

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    level: str
    created_by: uuid.UUID  # its first member: the default uploader of its documents


@dataclass(frozen=True)
class Agent:
    """A configured agent of the test world (spec 009, `world.agent`)."""

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str


@dataclass(frozen=True)
class Workflow:
    """A workflow of the test world (spec 018, `world.workflow`)."""

    id: uuid.UUID
    organization_id: uuid.UUID
    owner: Person
    name: str


# The first example of spec 018: ask, search, approve, read, write.
WORKFLOW_STEPS: tuple[dict[str, Any], ...] = (
    {
        "block": "ask",
        "name": "Que comparer ?",
        "questions": [{"text": "Quel sujet ?", "kind": "short", "required": True}],
    },
    {
        "block": "search",
        "name": "Trouver les contrats",
        "mode": "topic",
        "text": "contrat",
        "question_indexes": [0],
        "recent_days": 30,
        "max_documents": 12,
    },
    {"block": "approve", "name": "Choisir les contrats", "message": ""},
    {"block": "read", "name": "Lire", "instructions": "Notez les préavis."},
    {"block": "write", "name": "Comparer", "instructions": "Comparez les préavis."},
)


@dataclass(frozen=True)
class Block:
    """One passage of an indexed test document (`world.indexed_document`): its text and its
    address. `page=None` is a passage without location (`location_kind` « none »)."""

    text: str
    heading_path: tuple[str, ...] = ()
    page: int | None = 1
    page_end: int | None = None  # default: `page`
    location_kind: str | None = None  # default: « page », or « none » without a page


@dataclass(frozen=True)
class DriveWorldItems:
    """The items of the fake Drive of the spec's « Critères d'acceptation » (`world.drive`)."""

    shared_folder: DriveItem  # « Contrats partagés »
    framework_contract: DriveItem  # « Contrat-cadre.pdf »
    amendment: DriveItem  # « Avenant confidentiel »
    badges: DriveItem  # « Procédure badges »
    tariffs: DriveItem  # « Tarifs »
    archives: DriveItem  # « Archives »
    old_contract: DriveItem  # « Ancien-contrat.pdf »
    eve_notes: DriveItem  # « Notes Eve »
    private_folder: DriveItem  # « Privé »


@dataclass(frozen=True)
class DriveConnection:
    """A Drive connection written by `world.connect_drive`: its id and the fake Google's grant
    (`grant.refresh_token`, `fake_google.issue_access_token(grant)`)."""

    connection_id: uuid.UUID
    grant: OfflineGrant


@dataclass(frozen=True)
class Mount:
    """A Drive folder mounted on a base of the test world (`world.mount`)."""

    id: uuid.UUID
    knowledge_base: KnowledgeBase
    folder_id: str
    folder_name: str


@dataclass(frozen=True)
class SeededFile:
    """A file of a mount to seed (`world.seed_drive_documents`): the status of its document, or
    « ignored » (no document); `reason`: the error reason, or the reason it is ignored. `blocks`:
    passages of an indexed document. `stale`: indexed, its new version still to be read. `file`:
    the file of the fake Drive it is (default: an identifier of its own)."""

    name: str
    status: str = "indexed"
    reason: str | None = None
    blocks: tuple["str | Block", ...] = ()
    stale: bool = False
    file: DriveItem | None = None


@dataclass(frozen=True)
class SeededItem:
    """What `world.seed_drive_documents` wrote: the item and its document, if any."""

    item_id: uuid.UUID
    file_id: str
    document_id: uuid.UUID | None


@dataclass(frozen=True)
class IndexedDocument:
    """An indexed test document and its passages (identifiers in `ordinal` order)."""

    id: uuid.UUID
    knowledge_base: KnowledgeBase
    chunks: tuple[uuid.UUID, ...]


def _vector_literal(vector: Sequence[float]) -> str:
    """The text form of a pgvector value (`repr` keeps every digit of the float)."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def _run_in_transaction[T](work: Callable[[RequestDb], Awaitable[T]]) -> T:
    """Run `work` in one request transaction on `forge_test`, from synchronous test code."""
    from tests.conftest import create_test_engine  # tests.conftest imports this module

    async def run() -> T:
        engine = create_test_engine(poolclass=NullPool)
        try:
            async with request_transaction(engine) as db:
                return await work(db)
        finally:
            await engine.dispose()

    return asyncio.run(run(), loop_factory=selector_loop_factory)


def _create_people(
    specs: Sequence[tuple[str, str, str]], now: datetime
) -> list[tuple[User, NewSession, str]]:
    """Each person signed in once: their user, a session and their Google `sub`."""

    async def work(db: RequestDb) -> list[tuple[User, NewSession, str]]:
        created = []
        for key, name, email in specs:
            identity = VerifiedIdentity(
                sub=f"sub-{key}-{uuid.uuid4().hex}",
                email=email,
                email_verified=True,
                name=name,
                picture=None,
            )
            user = await upsert_user(db, identity, now=now)
            session = await create_session(db, user.id, now=now)
            created.append((user, session, identity.sub))
        return created

    return _run_in_transaction(work)


def _create_sessions(user_ids: Sequence[uuid.UUID], now: datetime) -> list[NewSession]:
    async def work(db: RequestDb) -> list[NewSession]:
        return [await create_session(db, user_id, now=now) for user_id in user_ids]

    return _run_in_transaction(work)


class World:
    """Acme / Globex world. People are attributes (`world.alice`); organizations too
    (`world.acme`, `world.globex`)."""

    alice: Person
    bob: Person
    carole: Person
    dave: Person
    gina: Person
    acme: uuid.UUID
    globex: uuid.UUID
    # Spec 004 (`populate_knowledge_bases`, fixture `kb_world` only).
    eve: Person
    contrats: KnowledgeBase
    rh: KnowledgeBase
    ventes: KnowledgeBase
    # Spec 006 (`populate_drive`, fixture `drive_world` only).
    frank: Person
    drive: DriveWorldItems

    def __init__(
        self,
        clock: FakeClock,
        fake_google: FakeGoogle,
        conn: psycopg.Connection,
        *,
        store: OriginalStore | None = None,
    ) -> None:
        self.clock = clock
        self.fake_google = fake_google
        self.conn = conn
        self._clients: list[TestClient] = []
        self.people: dict[str, Person] = {}
        self.organizations: dict[str, uuid.UUID] = {}
        # Spec 004: bases by name (the last one of that name), the embedder of the indexed
        # documents, and a `forge_worker` connection, opened on first use.
        self.kbs: dict[str, KnowledgeBase] = {}
        self.embedder = FakeEmbedder()
        self._worker_conn: psycopg.Connection | None = None
        # The store of the originals of the world's applications, and what each document was
        # uploaded with: (organization, content), for `original`.
        self.store = store
        self._uploads: dict[uuid.UUID, tuple[uuid.UUID, bytes]] = {}
        # Spec 006: the fake Drive of the world's applications (`populate_drive`), else none.
        self.fake_drive: FakeDrive | None = None

    # --- building ---

    def populate(self) -> "World":
        self.add_people(*DEFAULT_PEOPLE)
        for org_name, members in DEFAULT_MEMBERSHIPS.items():
            org = self.add_organization(org_name)
            setattr(self, org_name.lower(), org)
            self.organizations[org_name] = org
            for key, role in members.items():
                self.add_member(org, self.people[key], role)
        return self

    def populate_knowledge_bases(self) -> "World":
        """Spec 004 (`kb_world`): Eve, Member of Acme, and the reference bases (module docstring).
        Nothing is audited: the world is a starting point, not a sequence of API actions."""
        self.add_people(*KB_PEOPLE)
        for org_name, members in KB_MEMBERSHIPS.items():
            for key, role in members.items():
                self.add_member(self.organizations[org_name], self.people[key], role)
        for name, org_name, level, base_members in REFERENCE_BASES:
            kb = self.kb(
                name,
                self.organizations[org_name],
                level,
                members={self.people[key]: role for key, role in base_members.items()},
            )
            setattr(self, REFERENCE_BASE_ATTRIBUTES[name], kb)
        return self

    def populate_drive(self, fake_drive: FakeDrive) -> "World":
        """Spec 006 (`drive_world`, on a `kb_world`): Frank and the fake Drive (module docstring).
        Nothing is audited, nobody is connected, and nothing is asked of the fake Drive."""
        self.add_people(*DRIVE_PEOPLE)
        for org_name, members in DRIVE_MEMBERSHIPS.items():
            for key, role in members.items():
                self.add_member(self.organizations[org_name], self.people[key], role)
        for base_name, base_members in DRIVE_BASE_MEMBERS.items():
            for key, role in base_members.items():
                self.add_kb_member(self.kbs[base_name], self.people[key], role)
        self.fake_drive = fake_drive
        self.drive = _build_spec_drive(fake_drive)
        return self

    def google_account(self, person: Person) -> GoogleAccount:
        """`person`'s Google account in the fake Google: their Forge `sub` and email."""
        return GoogleAccount(sub=person.google_sub, email=person.email, name=person.name)

    def connect_drive(
        self, person: Person, *, status: str = "connected", cipher: TokenCipher | None = None
    ) -> DriveConnection:
        """The Drive connection the callback would write for `person` (`status`: « connected » or
        « reconnect_required »), replacing theirs: an offline grant of the fake Google (identity
        and Drive read-only), its refresh token encrypted with the test key (or
        by `cipher`), a new `connection_id`; as `forge_app` under `person`'s context (personal
        RLS)."""
        from tests.conftest import drive_test_settings  # avoid an import cycle

        cipher = cipher or TokenCipher.from_settings(drive_test_settings())
        assert cipher is not None
        grant = self.fake_google.grant(self.google_account(person))
        connection = DriveConnection(uuid.uuid4(), grant)
        row = {
            "user_id": person.id,
            "connection_id": connection.connection_id,
            "google_sub": person.google_sub,
            "google_email": person.email,
            "refresh_token_ciphertext": cipher.encrypt(person.id, grant.refresh_token),
            "status": status,
            "granted_at": self.now,
            "updated_at": self.now,
        }
        with _transaction(self.conn):
            set_context(self.conn, user=person.id)
            self.conn.execute("DELETE FROM drive_connections WHERE user_id = %s", (person.id,))
            insert(self.conn, "drive_connections", row)
        return connection

    def forget_drive(self, person: Person) -> None:
        """Delete `person`'s Drive connection, under their own context (personal RLS)."""
        with _transaction(self.conn):
            set_context(self.conn, user=person.id)
            self.conn.execute("DELETE FROM drive_connections WHERE user_id = %s", (person.id,))

    def mount(self, kb: KnowledgeBase, folder: DriveItem, by: Person, **overrides: Any) -> Mount:
        """`folder` mounted on `kb` by `by`, its holder, as the API writes it (`forge_app` under
        the organization's context): active, first synchronization requested, to be reconciled.
        `overrides`: other columns of `drive_mounts` (state, dates, lease…)."""
        assert self.fake_drive is not None
        mount = Mount(uuid.uuid4(), kb, folder.id, folder.name)
        row = {
            "id": mount.id,
            "organization_id": kb.organization_id,
            "knowledge_base_id": kb.id,
            "folder_id": folder.id,
            "drive_id": folder.drive_id,
            "folder_name": folder.name,
            "ancestor_ids": [ancestor.id for ancestor in self.fake_drive.ancestors(folder)],
            "holder_user_id": by.id,
            "created_by": by.id,
            "created_at": self.now,
            "state": "active",
            "reconcile_pending": True,
            "reconcile_generation": 0,
            "next_sync_at": self.now + timedelta(days=1),
            "sync_requested_at": self.now,
            "delay_count": 0,
        }
        self._write(kb.organization_id, "drive_mounts", row | overrides)
        return mount

    def follow_folder(self, mount: Mount, folder: DriveItem) -> None:
        """`folder` in the mirror of `mount`, as a synchronization writes it (`forge_worker`)."""
        org = mount.knowledge_base.organization_id
        row = {
            "id": uuid.uuid4(),
            "organization_id": org,
            "mount_id": mount.id,
            "file_id": folder.id,
            "kind": "folder",
            "parent_file_id": mount.folder_id,
            "depth": 1,
            "name": folder.name,
            "path": [mount.folder_name],
            "mime_type": folder.mime_type,
            "acl_emails": [],
            "acl_uncertain": False,
            "listed": True,
            "seen_generation": 1,
            "updated_at": self.now,
        }
        conn = self.worker_connection()
        with _transaction(conn):
            set_context(conn, org=org)
            insert(conn, "drive_items", row)

    def seed_drive_documents(self, mount: Mount, *files: SeededFile) -> list[SeededItem]:
        """The files of `mount` as the worker leaves them: the item, its document (unless ignored)
        and, while its content waits or is processed, its job; one transaction per file, as
        `forge_worker` under the organization's context."""
        return [self._seed_drive_document(mount, file) for file in files]

    def _seed_drive_document(self, mount: Mount, file: SeededFile) -> SeededItem:
        kb, now = mount.knowledge_base, self.now
        org = kb.organization_id
        ignored = file.status == "ignored"
        if not ignored and file.status not in tables.DOCUMENT_STATUS_VALUES:
            raise ValueError(f"unknown status {file.status!r}")
        item_id, file_id = uuid.uuid4(), file.file.id if file.file else f"1seed{uuid.uuid4().hex}"
        waits = file.status in ("pending", "processing")
        item = {
            "id": item_id,
            "organization_id": org,
            "mount_id": mount.id,
            "file_id": file_id,
            "kind": "file",
            "parent_file_id": mount.folder_id,
            "depth": 1,
            "name": file.name,
            "path": [mount.folder_name],
            "mime_type": file.file.mime_type if file.file else "application/pdf",
            "size_bytes": 1024,
            "remote_version": "v2" if file.stale else "v1",
            "indexed_version": None if waits or ignored else "v1",
            "acl_emails": [],
            "acl_uncertain": True,
            "skip_reason": file.reason if ignored else None,
            "listed": False,
            "seen_generation": 1,
            "updated_at": now,
        }
        document_id = None if ignored else uuid.uuid4()
        conn = self.worker_connection()
        with _transaction(conn):
            set_context(conn, org=org)
            insert(conn, "drive_items", item)
            if document_id is not None:
                document = {
                    "id": document_id,
                    "organization_id": org,
                    "knowledge_base_id": kb.id,
                    "name": file.name,
                    "name_key": unicodedata.normalize("NFC", file.name).lower(),
                    "media_type": MEDIA_TYPES_BY_EXTENSION.get(
                        PurePath(file.name).suffix.lower(), "pdf"
                    ),
                    "size_bytes": 1024,
                    "sha256": hashlib.sha256(document_id.bytes).hexdigest(),
                    "status": file.status,
                    "error_reason": file.reason,
                    "page_count": None,
                    "uploaded_by": None,
                    "created_at": now,
                    "updated_at": now,
                    "indexed_at": now if file.status == "indexed" else None,
                    "drive_item_id": item_id,
                }
                insert(conn, "documents", document)
        if document_id is not None and file.blocks:
            blocks = [b if isinstance(b, Block) else Block(b) for b in file.blocks]
            self._write_index(kb, document_id, blocks, self.embedder, page_count=None)
        if document_id is not None and (waits or file.stale):
            job = {
                "id": uuid.uuid4(),
                "organization_id": org,
                "document_id": document_id,
                "attempts": 0,
                "created_at": now,
            }
            with _transaction(conn):
                set_context(conn, org=org)
                insert(conn, "ingestion_jobs", job)
        return SeededItem(item_id, file_id, document_id)

    def sync(self, *, drive_handler: Any = None, **settings: Any) -> int:
        """Synchronize the due mounts with the real worker, until none is due; returns how many.
        No content is read: the documents stay « pending »."""
        from tests.fakes.reader import FakeReader
        from tests.ingestion.conftest import worker_session  # avoid an import cycle

        with worker_session(
            self, reader=FakeReader({}), settings=settings, drive_handler=drive_handler
        ) as session:
            return session.sync_until_idle()

    def mounts(self, org: uuid.UUID) -> dict[uuid.UUID, dict[str, Any]]:
        """The rows of `drive_mounts` of `org`, by id."""
        rows = self.query(org, "SELECT * FROM drive_mounts WHERE organization_id = %s", org)
        return {row["id"]: row for row in rows}

    def add_people(self, *specs: tuple[str, str, str]) -> list[Person]:
        """Users created by the sign-in services, each with a fresh valid session."""
        people = []
        for (key, _, _), (user, session, sub) in zip(
            specs, _create_people(specs, self.now), strict=True
        ):
            person = Person(
                key, user.id, user.name, user.email, session.token, session.csrf_token, sub
            )
            self._set_person(person)
            people.append(person)
        return people

    def add_person(self, key: str, name: str, email: str) -> Person:
        return self.add_people((key, name, email))[0]

    def renew_sessions(self) -> None:
        """A new session for everyone, at the clock's current time: for tests that move the clock
        beyond the session timeouts (idle 24 h, absolute 7 days). Clients built before keep the old
        session; build new ones with `client_as`."""
        people = list(self.people.values())
        sessions = _create_sessions([p.id for p in people], self.now)
        for person, session in zip(people, sessions, strict=True):
            renewed = replace(person, session_token=session.token, csrf_token=session.csrf_token)
            self._set_person(renewed)

    def _set_person(self, person: Person) -> None:
        self.people[person.key] = person
        setattr(self, person.key, person)

    def add_organization(
        self,
        name: str,
        *,
        allowed_model_ids: Sequence[str] = (DEFAULT_MODEL_ID,),
        default_model_id: str | None = None,
        confidential_model_ids: Sequence[str] | None = None,
    ) -> uuid.UUID:
        """An organization with its model rules: by default, the initial state of FR-9 (the
        platform default of `settings_for_tests()` as sole allowed model and default) and of
        spec 004 FR-53 (the allowed local models are permitted for confidential bases)."""
        org = uuid.uuid4()
        row = {"id": org, "name": name, "created_at": self.now}
        confidential = None if confidential_model_ids is None else tuple(confidential_model_ids)
        row |= organization_rules(tuple(allowed_model_ids), default_model_id, confidential)
        self._write(org, "organizations", row)
        return org

    def add_member(self, org: uuid.UUID, person: Person, role: str) -> None:
        row = {
            "organization_id": org,
            "user_id": person.id,
            "role": role,
            "created_at": self.now,
            "updated_at": self.now,
        }
        self._write(org, "memberships", row)

    def add_invitation(
        self,
        org: uuid.UUID,
        email: str,
        role: str,
        invited_by: Person,
        *,
        status: str = "pending",
        ttl: timedelta = timedelta(days=7),
    ) -> uuid.UUID:
        invitation = uuid.uuid4()
        row = {
            "id": invitation,
            "organization_id": org,
            "email_normalized": normalize_email(email),
            "role": role,
            "invited_by": invited_by.id,
            "created_at": self.now,
            "expires_at": self.now + ttl,
            "status": status,
        }
        self._write(org, "invitations", row)
        return invitation

    def _write(self, org: uuid.UUID, table: str, row: dict[str, Any]) -> None:
        set_context(self.conn, org=org)
        insert(self.conn, table, row)
        self.conn.commit()

    # --- knowledge bases and documents (spec 004) ---

    def kb(
        self,
        name: str,
        org: uuid.UUID,
        level: str = "standard",
        *,
        members: Mapping[Person, str],
    ) -> KnowledgeBase:
        """A base of `org` and its members ({person: base role}), as `forge_app` under the
        organization's context, in one transaction. Its first member is its creator."""
        if not members:
            raise ValueError("a knowledge base needs at least one member (its creator)")
        creator = next(iter(members))
        kb = KnowledgeBase(uuid.uuid4(), org, name, level, creator.id)
        now = self.now
        base_row = {
            "id": kb.id,
            "organization_id": org,
            "name": name,
            "level": level,
            "created_by": creator.id,
            "created_at": now,
            "updated_at": now,
        }
        member_rows = [
            {
                "organization_id": org,
                "knowledge_base_id": kb.id,
                "user_id": person.id,
                "role": role,
                "added_as_admin_at": None,
                "created_at": now,
                "updated_at": now,
            }
            for person, role in members.items()
        ]
        with _transaction(self.conn):
            set_context(self.conn, org=org)
            insert(self.conn, "knowledge_bases", base_row)
            for row in member_rows:
                insert(self.conn, "knowledge_base_members", row)
        self.kbs[name] = kb
        return kb

    def add_kb_member(self, kb: KnowledgeBase, person: Person, role: str) -> None:
        """A member added to an existing base (as `forge_app` under its organization)."""
        row = {
            "organization_id": kb.organization_id,
            "knowledge_base_id": kb.id,
            "user_id": person.id,
            "role": role,
            "added_as_admin_at": None,
            "created_at": self.now,
            "updated_at": self.now,
        }
        self._write(kb.organization_id, "knowledge_base_members", row)

    # --- configured agents (spec 009) ---

    def agent(
        self,
        owner: Person | None,
        kbs: Sequence[KnowledgeBase],
        *,
        name: str = "Juridique",
        description: str = "",
        instructions: str = "",
        default_model_id: str | None = None,
        suggested_questions: Sequence[str] = (),
        shared_with: Sequence[Person] = (),
        shared_with_organization: bool = False,
        org: uuid.UUID | None = None,
    ) -> Agent:
        """An agent of `owner` (None: ownerless) plugged into `kbs`, shared by name with
        `shared_with`, as `forge_app` under the organization's context (`org`, by default that of
        its bases), in one transaction. Nothing is checked nor audited."""
        org = org or kbs[0].organization_id
        agent = Agent(uuid.uuid4(), org, name)
        row = {
            "id": agent.id,
            "organization_id": org,
            "owner_user_id": None if owner is None else owner.id,
            "kind": "rag",
            "name": name,
            "description": description,
            "instructions": instructions,
            "default_model_id": default_model_id,
            "suggested_questions": list(suggested_questions),
            "shared_with_organization": shared_with_organization,
            "created_at": self.now,
            "updated_at": self.now,
        }
        link = {"organization_id": org, "agent_id": agent.id, "created_at": self.now}
        with _transaction(self.conn):
            set_context(self.conn, org=org)
            insert(self.conn, "configured_agents", row)
            for kb in kbs:
                plug = link | {"knowledge_base_id": kb.id}
                insert(self.conn, "configured_agent_knowledge_bases", plug)
            for person in shared_with:
                insert(self.conn, "configured_agent_shares", link | {"user_id": person.id})
            version = {
                "organization_id": org,
                "agent_id": agent.id,
                "number": 1,
                "name": name,
                "description": description,
                "instructions": instructions,
                "default_model_id": default_model_id,
                "knowledge_base_ids": [kb.id for kb in kbs],
                "suggested_questions": list(suggested_questions),
                "changed_fields": [],
                "published_at": self.now,
            }
            insert(self.conn, "configured_agent_versions", version)
        return agent

    def draft(self, agent: Agent, kbs: Sequence[KnowledgeBase], **fields: Any) -> uuid.UUID:
        """The draft of `agent` (spec 015), as its owner would have saved it; its revision."""
        row = {
            "organization_id": agent.organization_id,
            "agent_id": agent.id,
            "revision": uuid.uuid4(),
            "name": agent.name,
            "description": "",
            "instructions": "",
            "default_model_id": None,
            "knowledge_base_ids": [kb.id for kb in kbs],
            "suggested_questions": [],
            "updated_at": self.now,
        } | fields
        self._write(agent.organization_id, "configured_agent_drafts", row)
        revision: uuid.UUID = row["revision"]
        return revision

    def agent_row(self, agent: Agent) -> dict[str, Any] | None:
        """The row of `agent`, with its bases and the people it is shared with by name (`bases`,
        `shares`: sets of ids); None once deleted."""
        org = agent.organization_id
        rows = self.query(
            org,
            "SELECT * FROM configured_agents WHERE organization_id = %s AND id = %s",
            org,
            agent.id,
        )
        if not rows:
            return None
        links = {
            "bases": ("configured_agent_knowledge_bases", "knowledge_base_id"),
            "shares": ("configured_agent_shares", "user_id"),
        }
        return rows[0] | {
            key: {
                row[column]
                for row in self.query(
                    org,
                    f"SELECT {column} FROM {table} WHERE organization_id = %s AND agent_id = %s",
                    org,
                    agent.id,
                )
            }
            for key, (table, column) in links.items()
        }

    def workflow(
        self,
        owner: Person,
        kbs: Sequence[KnowledgeBase],
        *,
        name: str = "Comparer des contrats",
        description: str = "",
        default_model_id: str | None = None,
        steps: Sequence[Mapping[str, Any]] = WORKFLOW_STEPS,
        shared_with: Sequence[Person] = (),
        shared_with_organization: bool = False,
        org: uuid.UUID | None = None,
    ) -> Workflow:
        """A workflow of `owner` plugged into `kbs`, shared by name with `shared_with`, as
        `forge_app` under the organization's context (`org`, by default that of its bases), in one
        transaction. Nothing is checked nor audited."""
        org = org or kbs[0].organization_id
        workflow = Workflow(uuid.uuid4(), org, owner, name)
        row = {
            "id": workflow.id,
            "organization_id": org,
            "owner_user_id": owner.id,
            "name": name,
            "description": description,
            "default_model_id": default_model_id,
            "steps": Jsonb(list(steps)),
            "shared_with_organization": shared_with_organization,
            "revision": uuid.uuid4(),
            "created_at": self.now,
            "updated_at": self.now,
        }
        link = {"organization_id": org, "workflow_id": workflow.id, "created_at": self.now}
        with _transaction(self.conn):
            set_context(self.conn, org=org)
            insert(self.conn, "workflows", row)
            for kb in kbs:
                insert(self.conn, "workflow_knowledge_bases", link | {"knowledge_base_id": kb.id})
            for person in shared_with:
                insert(self.conn, "workflow_shares", link | {"user_id": person.id})
        return workflow

    def workflow_row(self, workflow: Workflow) -> dict[str, Any] | None:
        """The row of `workflow`, with its bases and the people it is shared with by name (`bases`,
        `shares`: sets of ids); None once deleted."""
        org = workflow.organization_id
        rows = self.query(org, "SELECT * FROM workflows WHERE id = %s", workflow.id)
        if not rows:
            return None
        links = {
            "bases": ("workflow_knowledge_bases", "knowledge_base_id"),
            "shares": ("workflow_shares", "user_id"),
        }
        return rows[0] | {
            key: {
                row[column]
                for row in self.query(
                    org, f"SELECT {column} FROM {table} WHERE workflow_id = %s", workflow.id
                )
            }
            for key, (table, column) in links.items()
        }

    def document(
        self,
        kb: KnowledgeBase,
        name: str,
        status: str = "pending",
        reason: str | None = None,
        *,
        uploaded_by: Person | None = None,
        content: bytes | None = None,
        media_type: str | None = None,
    ) -> uuid.UUID:
        """A document of `kb` in `status` (`reason`: the closed error reason, for « error » only).

        Uploaded by `forge_app` (row `pending` and its ingestion job, like the upload), then moved
        by `forge_worker` (like the worker): « processing » = job under lease (one attempt);
        « error » = reason set, job deleted; « indexed » = indexed without any passage (use
        `indexed_document` for passages). The media type follows the extension of `name`."""
        if status not in tables.DOCUMENT_STATUS_VALUES:
            raise ValueError(f"unknown document status {status!r}")
        if (status == "error") != (reason is not None):
            raise ValueError("an error reason is given for the status « error », and only then")
        document = self._upload(kb, name, uploaded_by, content, media_type)
        if status == "processing":
            self._worker_moves(
                kb,
                "UPDATE documents SET status = 'processing', updated_at = %s"
                " WHERE organization_id = %s AND id = %s",
                "UPDATE ingestion_jobs SET attempts = attempts + 1, lease_token = %s,"
                " lease_expires_at = %s WHERE organization_id = %s AND document_id = %s",
                document=document,
                lease=(uuid.uuid4(), self.now + LEASE),
            )
        elif status == "error":
            self._worker_moves(
                kb,
                "UPDATE documents SET status = 'error', error_reason = %s, updated_at = %s"
                " WHERE organization_id = %s AND id = %s",
                "DELETE FROM ingestion_jobs WHERE organization_id = %s AND document_id = %s",
                document=document,
                reason=reason,
            )
        elif status == "indexed":
            self._write_index(kb, document, (), self.embedder, page_count=None)
        return document

    def indexed_document(
        self,
        kb: KnowledgeBase,
        blocks: Sequence[str | Block],
        *,
        name: str | None = None,
        embedder: FakeEmbedder | None = None,
        uploaded_by: Person | None = None,
        content: bytes | None = None,
        page_count: int | None = None,
    ) -> IndexedDocument:
        """An indexed document of `kb`: uploaded by `forge_app`, then written by `forge_worker`
        under the organization's context, as the worker's all-or-nothing write does (passages,
        status « indexed », `page_count`, `indexed_at`, job deleted; one commit). One passage per
        block (a plain string is a passage on page 1), embedded by `embedder` (default:
        `world.embedder`, `FakeEmbedder()`), whose `model_id` is stored with every vector.
        `page_count` defaults to the last page of the blocks."""
        passages = [block if isinstance(block, Block) else Block(block) for block in blocks]
        if page_count is None:
            pages = [p.page_end or p.page for p in passages if p.page is not None]
            page_count = max(pages, default=None)
        name = name or f"Document {uuid.uuid4().hex[:8]}.pdf"
        document = self._upload(kb, name, uploaded_by, content, None)
        chunks = self._write_index(
            kb, document, passages, embedder or self.embedder, page_count=page_count
        )
        return IndexedDocument(document, kb, chunks)

    def _upload(
        self,
        kb: KnowledgeBase,
        name: str,
        uploaded_by: Person | None,
        content: bytes | None,
        media_type: str | None,
    ) -> uuid.UUID:
        """The upload's write (plan « Dépôt », step 8): the `pending` row and its job, as
        `forge_app` under the organization's context, in one transaction."""
        if media_type is None:
            extension = PurePath(name).suffix.lower()
            if extension not in MEDIA_TYPES_BY_EXTENSION:
                raise ValueError(f"unsupported extension {extension!r} for a test document")
            media_type = MEDIA_TYPES_BY_EXTENSION[extension]
        document = uuid.uuid4()
        if content is None:
            content = f"Contenu fictif de {name} ({document})".encode()
        now = self.now
        row = {
            "id": document,
            "organization_id": kb.organization_id,
            "knowledge_base_id": kb.id,
            "name": name,
            "name_key": unicodedata.normalize("NFC", name).lower(),
            "media_type": media_type,
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "status": "pending",
            "error_reason": None,
            "page_count": None,
            "uploaded_by": uploaded_by.id if uploaded_by is not None else kb.created_by,
            "created_at": now,
            "updated_at": now,
            "indexed_at": None,
        }
        job = {
            "id": uuid.uuid4(),
            "organization_id": kb.organization_id,
            "document_id": document,
            "attempts": 0,
            "lease_token": None,
            "lease_expires_at": None,
            "created_at": now,
        }
        with _transaction(self.conn):
            set_context(self.conn, org=kb.organization_id)
            insert(self.conn, "documents", row)
            insert(self.conn, "ingestion_jobs", job)
        self._uploads[document] = (kb.organization_id, content)
        return document

    def original(
        self, document: "uuid.UUID | IndexedDocument", content: bytes | None = None
    ) -> Path:
        """Put the original of `document` in `world.store`, as the upload does (a staging file
        renamed into place): by default the content it was uploaded with. Returns its path."""
        if self.store is None:
            raise RuntimeError("this world has no store of originals")
        document_id = document.id if isinstance(document, IndexedDocument) else document
        organization_id, uploaded = self._uploads[document_id]
        staging = self.store.new_staging_path()
        staging.write_bytes(uploaded if content is None else content)
        return self.store.put_from_staging(staging, organization_id, document_id)

    def _worker_moves(
        self,
        kb: KnowledgeBase,
        document_update: str,
        job_statement: str,
        *,
        document: uuid.UUID,
        reason: str | None = None,
        lease: tuple[uuid.UUID, datetime] | None = None,
    ) -> None:
        """A status change by the worker: the document, then its job, in one transaction."""
        org = kb.organization_id
        conn = self.worker_connection()
        document_params = (reason,) if reason is not None else ()
        with _transaction(conn):
            set_context(conn, org=org)
            _expect_one(conn.execute(document_update, (*document_params, self.now, org, document)))
            _expect_one(conn.execute(job_statement, (*(lease or ()), org, document)))

    def _write_index(
        self,
        kb: KnowledgeBase,
        document: uuid.UUID,
        passages: Sequence[Block],
        embedder: FakeEmbedder,
        *,
        page_count: int | None,
    ) -> tuple[uuid.UUID, ...]:
        """The worker's all-or-nothing write (plan « Worker », step 6), as `forge_worker`."""
        org, now = kb.organization_id, self.now
        vectors = embedder.embed_documents([p.text for p in passages]) if passages else []
        rows = []
        for ordinal, (passage, vector) in enumerate(zip(passages, vectors, strict=True)):
            page_end = passage.page_end if passage.page_end is not None else passage.page
            location_kind = passage.location_kind or ("page" if passage.page else "none")
            rows.append(
                {
                    "id": uuid.uuid4(),
                    "organization_id": org,
                    "knowledge_base_id": kb.id,
                    "document_id": document,
                    "ordinal": ordinal,
                    "text": passage.text,
                    "heading_path": list(passage.heading_path),
                    "page_start": passage.page,
                    "page_end": page_end,
                    "location_kind": location_kind,
                    "token_count": embedder.count_tokens(passage.text),
                    "embedding": _vector_literal(vector),
                    "embedding_model": embedder.model_id,
                    "created_at": now,
                }
            )
        conn = self.worker_connection()
        with _transaction(conn):
            set_context(conn, org=org)
            locked = conn.execute(
                "SELECT id FROM documents WHERE organization_id = %s AND id = %s FOR UPDATE",
                (org, document),
            ).fetchall()
            if len(locked) != 1:
                raise LookupError(f"document {document} not visible to the worker")
            conn.execute(
                "DELETE FROM chunks WHERE organization_id = %s AND document_id = %s",
                (org, document),
            )
            for row in rows:
                insert_chunk(conn, row)  # with its search terms (spec 007)
            _expect_one(
                conn.execute(
                    "UPDATE documents SET status = 'indexed', error_reason = NULL,"
                    " page_count = %s, indexed_at = %s, updated_at = %s"
                    " WHERE organization_id = %s AND id = %s",
                    (page_count, now, now, org, document),
                )
            )
            conn.execute(
                "DELETE FROM ingestion_jobs WHERE organization_id = %s AND document_id = %s",
                (org, document),
            )
        return tuple(row["id"] for row in rows)

    # --- raw access as the worker (forge_worker, under the organization's context) ---

    def worker_connection(self) -> psycopg.Connection:
        """The world's `forge_worker` connection (opened on first use, closed with the world)."""
        if self._worker_conn is None:
            from tests.conftest import connect_test_database  # avoid an import cycle

            self._worker_conn = connect_test_database("TEST_DATABASE_WORKER_URL")
        return self._worker_conn

    def worker_query(self, org: uuid.UUID, statement: str, *params: Any) -> list[dict[str, Any]]:
        """A read as `forge_worker` under `org`'s context (its own transaction)."""
        conn = self.worker_connection()
        with _transaction(conn):
            set_context(conn, org=org)
            with conn.cursor(row_factory=dict_row) as cursor:
                return cursor.execute(statement, params).fetchall()  # type: ignore[arg-type]

    def worker_execute(self, org: uuid.UUID, statement: str, *params: Any) -> None:
        """A write as `forge_worker` under `org`'s context (committed at once; rolled back and
        re-raised on error, so the connection stays usable)."""
        conn = self.worker_connection()
        with _transaction(conn):
            set_context(conn, org=org)
            conn.execute(statement, params)  # type: ignore[arg-type]

    # --- reading (as forge_app, under the organization's context) ---

    @property
    def now(self) -> datetime:
        return self.clock.now()

    def query(self, org: uuid.UUID, statement: str, *params: Any) -> list[dict[str, Any]]:
        set_context(self.conn, org=org)
        with self.conn.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(statement, params).fetchall()  # type: ignore[arg-type]
        self.conn.commit()
        return rows

    def execute(self, org: uuid.UUID, statement: str, *params: Any) -> None:
        """A write as `forge_app` under `org`'s context (committed at once)."""
        set_context(self.conn, org=org)
        self.conn.execute(statement, params)  # type: ignore[arg-type]
        self.conn.commit()

    def role_of(self, org: uuid.UUID, person: Person) -> str | None:
        rows = self.query(
            org,
            "SELECT role FROM memberships WHERE organization_id = %s AND user_id = %s",
            org,
            person.id,
        )
        return rows[0]["role"] if rows else None

    # --- spending limits (spec 013), in millionths of a dollar ---

    def set_spending_limits(self, org: uuid.UUID, **limits: int) -> None:
        """The limits of `org` to change among `organization`, `member` and `guest`: by default,
        none is ever reached."""
        for name, micros in limits.items():
            if name not in ("organization", "member", "guest"):
                raise ValueError(f"unknown limit {name!r}")
            statement = f"UPDATE organizations SET {name}_limit_micros = %s WHERE id = %s"
            self.execute(org, statement, micros, org)

    def set_spending_limit(self, org: uuid.UUID, person: Person, micros: int | None) -> None:
        """The particular limit of `person` in `org` (None: the one of her role)."""
        self.execute(
            org,
            "UPDATE memberships SET spending_limit_micros = %s"
            " WHERE organization_id = %s AND user_id = %s",
            micros,
            org,
            person.id,
        )

    def spending(self, org: uuid.UUID, month: date | None = None) -> dict[uuid.UUID, int]:
        """{person: what she used in `org`}, reservations included, in `month` or in all."""
        rows = self.query(
            org,
            "SELECT user_id, sum(used_micros)::bigint AS used FROM person_spending"
            " WHERE organization_id = %s AND month = coalesce(%s::date, month) GROUP BY user_id",
            org,
            month,
        )
        return {row["user_id"]: row["used"] for row in rows}

    def roles(self, org: uuid.UUID) -> dict[uuid.UUID, str]:
        rows = self.query(
            org, "SELECT user_id, role FROM memberships WHERE organization_id = %s", org
        )
        return {row["user_id"]: row["role"] for row in rows}

    def audit(self, org: uuid.UUID) -> list[dict[str, Any]]:
        """Audit entries of `org`, oldest first."""
        return self.query(
            org,
            "SELECT id, occurred_at, actor_user_id, action, target_type, target_id, outcome,"
            " details FROM audit_events WHERE organization_id = %s ORDER BY id",
            org,
        )

    def invitation(self, org: uuid.UUID, invitation: uuid.UUID) -> dict[str, Any] | None:
        rows = self.query(
            org,
            "SELECT * FROM invitations WHERE organization_id = %s AND id = %s",
            org,
            invitation,
        )
        return rows[0] if rows else None

    # --- clients ---

    def client_as(
        self,
        person: Person,
        org: uuid.UUID | None = None,
        *,
        replies: Sequence[AIMessage | str] = (),
        models: FakeModels | None = None,
        catalog: Catalog | None = None,
        settings: Mapping[str, Any] | None = None,
        store: OriginalStore | None = None,
        embedder: FakeEmbedder | None = None,
    ) -> TestClient:
        """A browser signed in as `person` (lifespan running), acting in `org` if given. Every fake
        model of the application answers with `replies`, in order (none: calling it fails), unless
        `models` is given (`FakeModels`: per-entry replies, `calls`, `built`). `catalog` defaults to
        `TEST_CATALOG`; `settings` are overrides of `settings_for_tests()` (e.g.
        `{"google_api_key": None}` for a deconfigured provider); `store` defaults to
        `world.store`; `embedder`, the embedder of the questions (spec 004), defaults to
        `world.embedder`, the one of the indexed documents."""
        from tests.conftest import client_for, create_test_app  # avoid an import cycle

        app = create_test_app(
            self.clock,
            self.fake_google,
            *replies,
            models=models,
            catalog=catalog,
            store=store or self.store,
            embedder=embedder if embedder is not None else self.embedder,
            drive=self.fake_drive,
            **dict(settings or {}),
        )
        client = client_for(app)
        client.__enter__()
        self._clients.append(client)
        client.cookies.set(SESSION_COOKIE, person.session_token)
        client.headers[CSRF_HEADER] = person.csrf_token
        if org is not None:
            client.headers[ORG_HEADER] = str(org)
        return client

    def close(self) -> None:
        for client in self._clients:
            client.__exit__(None, None, None)
        self._clients.clear()
        if self._worker_conn is not None:
            self._worker_conn.close()
            self._worker_conn = None


def _build_spec_drive(drive: FakeDrive) -> DriveWorldItems:
    """The fake Drive of the spec's « Critères d'acceptation » (module docstring)."""
    accounts = drive_corpus.ACCOUNTS
    carole, eve, alice = accounts["carole"], accounts["eve"], accounts["alice"]
    read = drive_corpus.read
    drive.add_group(drive_corpus.LEGAL_GROUP, members=[eve])

    shared = drive.add_folder("Contrats partagés", owner=carole)
    contract = drive.add_file(
        "Contrat-cadre.pdf", parent=shared.id, content=read(drive_corpus.CONTRACT_PDF)
    )
    drive.share(contract.id, user=eve)
    drive.share(contract.id, user=alice)
    amendment = drive.add_file(
        "Avenant confidentiel",
        parent=shared.id,
        mime_type=DOCUMENT,
        exports={DOCX: read(drive_corpus.AMENDMENT_DOCX)},
    )
    badges = drive.add_file(
        "Procédure badges",
        parent=shared.id,
        mime_type=DOCUMENT,
        exports={DOCX: read(drive_corpus.BADGES_DOCX)},
    )
    drive.share(badges.id, group=drive_corpus.LEGAL_GROUP)
    tariffs = drive.add_file(
        "Tarifs",
        parent=shared.id,
        mime_type=SPREADSHEET,
        exports={XLSX: read(drive_corpus.TARIFFS_XLSX)},
    )
    drive.share(tariffs.id, user=eve)
    archives = drive.add_folder("Archives", parent=shared.id)
    old_contract = drive.add_file(
        "Ancien-contrat.pdf", parent=archives.id, content=read(drive_corpus.OLD_CONTRACT_PDF)
    )
    drive.share(old_contract.id, user=eve)

    eve_notes = drive.add_folder("Notes Eve", owner=eve)
    private = drive.add_folder("Privé", owner=carole)
    return DriveWorldItems(
        shared, contract, amendment, badges, tariffs, archives, old_contract, eve_notes, private
    )


@contextmanager
def _transaction(conn: psycopg.Connection) -> Iterator[None]:
    """One transaction on a synchronous connection: commit at the end, rollback (and re-raise) on
    error, so that a failed statement never leaves the connection in an aborted transaction."""
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def _expect_one(cursor: psycopg.Cursor[Any]) -> None:
    if cursor.rowcount != 1:
        raise LookupError(f"expected one row, {cursor.rowcount} changed")


def build_world(
    clock: FakeClock,
    fake_google: FakeGoogle,
    conn: psycopg.Connection,
    *,
    store: OriginalStore | None = None,
) -> Iterator[World]:
    world = World(clock, fake_google, conn, store=store).populate()
    try:
        yield world
    finally:
        world.close()
