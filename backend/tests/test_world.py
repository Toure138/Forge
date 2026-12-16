"""The test world of spec 004 (T011): `kb_world` = the world of specs 001 and 003, plus Eve
(Member of Acme) and the reference knowledge bases, with documents written as the API (upload)
and the worker (status, passages) would write them.

`populate()` is not modified (RP7): the default `world` keeps exactly its people and memberships.

Spec 006 (T018): `drive_world` = `kb_world`, plus Frank (Member of Acme, Reader of « Contrats »)
and the fake Drive of the spec's « Critères d'acceptation »; `world.connect_drive(person)`.
"""

import io
import uuid
from typing import Any

import httpx
import openpyxl
import psycopg
import pytest
from psycopg.rows import dict_row

from app.db import tables
from app.drive.tokens import TokenCipher
from tests.conftest import drive_test_settings
from tests.corpus.drive import generate_corpus as corpus
from tests.corpus.drive.generate_corpus import ACCOUNTS, LEGAL_GROUP
from tests.db.conftest import set_context
from tests.factories import Block, Person, World
from tests.fakes.drive import DOCUMENT, DOCX, DRIVE_API, SPREADSHEET, XLSX, DriveItem, FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.google import DRIVE_READONLY, FakeGoogle

# Base roles, as test data (their meaning lives in `app/core/authz.py`; the CHECK constraint of
# `knowledge_base_members` only accepts `tables.KNOWLEDGE_BASE_ROLE_VALUES`).
KB_OWNER, KB_EDITOR, KB_READER = "owner", "editor", "reader"


def base_members(world: World, kb: Any) -> dict[uuid.UUID, str]:
    rows = world.query(
        kb.organization_id,
        "SELECT user_id, role FROM knowledge_base_members"
        " WHERE organization_id = %s AND knowledge_base_id = %s",
        kb.organization_id,
        kb.id,
    )
    return {row["user_id"]: row["role"] for row in rows}


def bases_by_name(world: World, org: uuid.UUID) -> dict[str, dict[str, Any]]:
    rows = world.query(
        org,
        "SELECT id, name, level, created_by FROM knowledge_bases WHERE organization_id = %s",
        org,
    )
    return {row["name"]: row for row in rows}


def document_of(world: World, kb: Any, document: uuid.UUID) -> dict[str, Any]:
    rows = world.query(
        kb.organization_id,
        "SELECT * FROM documents WHERE organization_id = %s AND id = %s",
        kb.organization_id,
        document,
    )
    assert len(rows) == 1
    return rows[0]


def job_of(world: World, kb: Any, document: uuid.UUID) -> dict[str, Any] | None:
    # forge_app may not read the jobs (INSERT only): the worker can.
    rows = world.worker_query(
        kb.organization_id,
        "SELECT * FROM ingestion_jobs WHERE organization_id = %s AND document_id = %s",
        kb.organization_id,
        document,
    )
    return rows[0] if rows else None


def parse_vector(text: str) -> list[float]:
    return [float(x) for x in text.strip("[]").split(",")]


# --- people ---


def test_default_world_is_unchanged(world: World) -> None:
    """RP7: the world of specs 001 and 003 has no Eve and no knowledge base."""
    assert "eve" not in world.people
    assert sorted(world.roles(world.acme).values()) == ["admin", "guest", "member", "owner"]
    assert world.query(world.acme, "SELECT id FROM knowledge_bases") == []


def test_kb_world_adds_eve_as_acme_member(kb_world: World) -> None:
    world = kb_world
    eve = world.eve
    assert world.people["eve"] == eve
    assert world.role_of(world.acme, eve) == "member"
    assert world.role_of(world.globex, eve) is None
    # The people of the world of specs 001 and 003 keep their roles.
    assert world.role_of(world.acme, world.alice) == "owner"
    assert world.role_of(world.acme, world.carole) == "member"
    assert world.role_of(world.acme, world.dave) == "guest"
    assert len(world.roles(world.acme)) == 5
    # Eve is signed in like everyone else (valid session, Acme active).
    response = world.client_as(eve, world.acme).get("/api/organization")
    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(world.acme)


# --- bases ---


def test_reference_bases_and_members(kb_world: World) -> None:
    world = kb_world
    acme_bases = bases_by_name(world, world.acme)
    assert set(acme_bases) == {"Contrats", "RH"}  # « Ventes » is Globex's: invisible from Acme
    assert world.contrats.id == acme_bases["Contrats"]["id"]
    assert acme_bases["Contrats"]["level"] == "standard"
    assert world.rh.id == acme_bases["RH"]["id"]
    assert acme_bases["RH"]["level"] == "confidential"
    assert base_members(world, world.contrats) == {
        world.carole.id: KB_OWNER,
        world.eve.id: KB_READER,
    }
    assert acme_bases["Contrats"]["created_by"] == world.carole.id
    assert base_members(world, world.rh) == {world.alice.id: KB_OWNER}
    assert acme_bases["RH"]["created_by"] == world.alice.id

    globex_bases = bases_by_name(world, world.globex)
    assert set(globex_bases) == {"Ventes"}
    assert world.ventes.id == globex_bases["Ventes"]["id"]
    assert world.ventes.organization_id == world.globex
    assert base_members(world, world.ventes) == {world.gina.id: KB_OWNER}
    assert world.kbs == {"Contrats": world.contrats, "RH": world.rh, "Ventes": world.ventes}

    # No document, no audit entry: the reference bases are a starting point, not API actions.
    assert world.query(world.acme, "SELECT id FROM documents") == []
    assert world.audit(world.acme) == []

    # « Projets », on demand.
    projets = world.kb("Projets", world.acme, members={world.eve: KB_OWNER, world.bob: KB_EDITOR})
    assert projets.level == "standard"
    assert world.kbs["Projets"] == projets
    assert bases_by_name(world, world.acme)["Projets"]["created_by"] == world.eve.id
    assert base_members(world, projets) == {world.bob.id: KB_EDITOR, world.eve.id: KB_OWNER}


def test_kb_member_must_belong_to_the_organization(kb_world: World) -> None:
    """The world does not bypass the schema: Gina (Globex) cannot be a member of an Acme base."""
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        kb_world.kb("Projets", kb_world.acme, members={kb_world.gina: KB_OWNER})
    assert "Projets" not in bases_by_name(kb_world, kb_world.acme)


# --- documents ---


def test_document_rows_with_status(kb_world: World) -> None:
    world = kb_world
    kb = world.contrats
    now = world.now

    pending = world.document(kb, "Bail.pdf")
    row = document_of(world, kb, pending)
    assert row["status"] == "pending"
    assert row["error_reason"] is None
    assert row["name"] == "Bail.pdf"
    assert row["name_key"] == "bail.pdf"
    assert row["media_type"] == "pdf"
    assert row["knowledge_base_id"] == kb.id
    assert row["uploaded_by"] == world.carole.id  # the base's first owner, by default
    assert row["created_at"] == row["updated_at"] == now
    assert row["indexed_at"] is None
    assert len(row["sha256"]) == 64
    job = job_of(world, kb, pending)
    assert job is not None and job["attempts"] == 0 and job["lease_token"] is None

    processing = world.document(kb, "Avenant.docx", status="processing", uploaded_by=world.eve)
    row = document_of(world, kb, processing)
    assert row["status"] == "processing"
    assert row["media_type"] == "docx"
    assert row["uploaded_by"] == world.eve.id
    job = job_of(world, kb, processing)
    assert job is not None and job["attempts"] == 1 and job["lease_token"] is not None
    assert job["lease_expires_at"] > now

    failed = world.document(kb, "Scan.png", status="error", reason="no_text")
    row = document_of(world, kb, failed)
    assert (row["status"], row["error_reason"], row["media_type"]) == ("error", "no_text", "png")
    assert job_of(world, kb, failed) is None

    indexed = world.document(kb, "Vide.txt", status="indexed")
    row = document_of(world, kb, indexed)
    assert (row["status"], row["indexed_at"]) == ("indexed", now)
    assert job_of(world, kb, indexed) is None

    # Same content in another base: accepted (FR-21: duplicates are refused within a base only).
    world.document(world.rh, "Bail.pdf", content=b"same bytes")
    world.document(kb, "Copie.pdf", content=b"same bytes")
    with pytest.raises(psycopg.errors.UniqueViolation):
        world.document(kb, "Autre copie.pdf", content=b"same bytes")

    with pytest.raises(ValueError, match="reason"):
        world.document(kb, "Sans raison.pdf", status="error")
    with pytest.raises(ValueError, match="reason"):
        world.document(kb, "Raison de trop.pdf", reason="no_text")
    with pytest.raises(ValueError, match="extension"):
        world.document(kb, "Archive.zip")
    statuses = {r["status"] for r in world.query(world.acme, "SELECT status FROM documents")}
    assert statuses == set(tables.DOCUMENT_STATUS_VALUES)


def test_indexed_document_written_by_worker_role(kb_world: World) -> None:
    world = kb_world
    kb = world.contrats
    now = world.now
    blocks = [
        "Le préavis de résiliation est de trois mois.",
        Block("Le loyer est révisé chaque année.", heading_path=("Bail", "Loyer"), page=2),
        Block("Tableau des pénalités.", page=3, page_end=4),
        Block("Sans adresse.", page=None),
    ]
    indexed = world.indexed_document(kb, blocks, name="Bail commercial.pdf")

    # Only forge_worker can mark a document indexed and write passages: forge_app has neither
    # UPDATE on `documents` nor INSERT on `chunks`, and forge_owner sees nothing (forced RLS).
    privileges = world.query(
        world.acme,
        "SELECT has_table_privilege('forge_app', 'documents', 'UPDATE') AS update_documents,"
        " has_table_privilege('forge_app', 'chunks', 'INSERT') AS insert_chunks,"
        " has_table_privilege('forge_worker', 'chunks', 'INSERT') AS worker_inserts",
    )[0]
    assert privileges == {
        "update_documents": False,
        "insert_chunks": False,
        "worker_inserts": True,
    }

    row = document_of(world, kb, indexed.id)
    assert (row["status"], row["error_reason"]) == ("indexed", None)
    assert row["indexed_at"] == row["updated_at"] == now
    assert row["page_count"] == 4
    assert row["name"] == "Bail commercial.pdf"
    assert job_of(world, kb, indexed.id) is None  # the worker deletes the job with its write

    chunks = world.query(
        world.acme,
        "SELECT id, organization_id, knowledge_base_id, ordinal, text, heading_path, page_start,"
        " page_end, location_kind, token_count, embedding::text AS embedding, embedding_model,"
        " created_at FROM chunks WHERE document_id = %s ORDER BY ordinal",
        indexed.id,
    )
    assert [c["id"] for c in chunks] == list(indexed.chunks)
    assert [c["ordinal"] for c in chunks] == [0, 1, 2, 3]
    assert [c["text"] for c in chunks] == [
        "Le préavis de résiliation est de trois mois.",
        "Le loyer est révisé chaque année.",
        "Tableau des pénalités.",
        "Sans adresse.",
    ]
    assert [c["heading_path"] for c in chunks] == [[], ["Bail", "Loyer"], [], []]
    assert [(c["location_kind"], c["page_start"], c["page_end"]) for c in chunks] == [
        ("page", 1, 1),
        ("page", 2, 2),
        ("page", 3, 4),
        ("none", None, None),
    ]
    embedder = FakeEmbedder()
    for chunk in chunks:
        assert chunk["organization_id"] == world.acme
        assert chunk["knowledge_base_id"] == kb.id
        assert chunk["embedding_model"] == "fake-embedder@1"
        assert chunk["token_count"] == embedder.count_tokens(chunk["text"])
        assert chunk["created_at"] == now
        expected = embedder.embed_documents([chunk["text"]])[0]
        assert parse_vector(chunk["embedding"]) == pytest.approx(expected, abs=1e-6)

    # Another embedder (another model version, forced vectors), in a Globex base.
    forced = [0.0] * 1024
    forced[7] = 1.0
    other = FakeEmbedder("fake-embedder@2", overrides={"Offre de printemps.": forced})
    sales = world.indexed_document(world.ventes, ["Offre de printemps."], embedder=other)
    globex_chunks = world.query(
        world.globex,
        "SELECT embedding::text AS embedding, embedding_model FROM chunks WHERE document_id = %s",
        sales.id,
    )
    assert len(globex_chunks) == 1
    assert globex_chunks[0]["embedding_model"] == "fake-embedder@2"
    assert parse_vector(globex_chunks[0]["embedding"]) == forced
    assert document_of(world, world.ventes, sales.id)["page_count"] == 1
    # Each organization only sees its own passages.
    acme_docs = {
        r["document_id"] for r in world.query(world.acme, "SELECT document_id FROM chunks")
    }
    assert acme_docs == {indexed.id}


def test_indexed_document_names_are_unique_by_default(kb_world: World) -> None:
    first = kb_world.indexed_document(kb_world.contrats, ["Un."])
    second = kb_world.indexed_document(kb_world.contrats, ["Deux."])
    assert first.id != second.id
    names = kb_world.query(kb_world.acme, "SELECT name FROM documents")
    assert len({row["name"] for row in names}) == 2


# --- raw access as the worker ---


def test_worker_execute_runs_as_forge_worker(kb_world: World) -> None:
    world = kb_world
    acme_doc = world.document(world.contrats, "Bail.pdf")
    globex_doc = world.document(world.ventes, "Tarifs.pdf")

    who = world.worker_query(
        world.acme,
        "SELECT current_user AS role, current_setting('app.organization_id', true) AS org",
    )
    assert who == [{"role": "forge_worker", "org": str(world.acme)}]

    # Under Acme's context, without any filter: Acme's documents only (RLS).
    visible = world.worker_query(world.acme, "SELECT id FROM documents")
    assert [row["id"] for row in visible] == [acme_doc]

    # A write is committed at once, and cannot reach the other organization.
    world.worker_execute(world.acme, "UPDATE documents SET page_count = 7")
    assert document_of(world, world.contrats, acme_doc)["page_count"] == 7
    assert document_of(world, world.ventes, globex_doc)["page_count"] is None

    # The context dies with the transaction (`set_config(…, true)`): nothing outside it.
    with world.worker_connection().cursor() as cursor:
        cursor.execute(
            "SELECT current_setting('app.organization_id', true), count(*) FROM documents"
        )
        assert cursor.fetchone() in (("", 0), (None, 0))
    world.worker_connection().rollback()

    # forge_worker has no right on the bases; a failed statement leaves the connection usable.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        world.worker_execute(world.acme, "DELETE FROM knowledge_bases")
    assert len(world.worker_query(world.acme, "SELECT id FROM documents")) == 1


# --- spec 006 (T018): the Drive world ---


def readers_among(world: World, item: DriveItem) -> set[str]:
    """The people of the world who can open `item` in the fake Drive."""
    drive = world.fake_drive
    assert drive is not None
    return {key for key, person in world.people.items() if drive.can_read(person.email, item)}


def drive_connection_rows(world: World, person: Person) -> list[dict[str, Any]]:
    """`drive_connections` as `forge_app` under `person`'s context (personal RLS)."""
    with world.conn.cursor(row_factory=dict_row) as cursor:
        set_context(world.conn, user=person.id)
        rows = cursor.execute("SELECT * FROM drive_connections").fetchall()
    world.conn.commit()
    return rows


def test_kb_world_has_no_frank_and_no_drive(kb_world: World) -> None:
    """RP7: `kb_world` keeps its people; the fake Drive is `drive_world`'s."""
    assert "frank" not in kb_world.people
    assert kb_world.fake_drive is None


def test_drive_world_matches_the_spec(drive_world: World, fake_drive: FakeDrive) -> None:
    """The world of the spec's « Critères d'acceptation »: Frank, Member of Acme and Reader of
    « Contrats », nothing shared with him; Carole's « Contrats partagés » and « Privé », Eve's
    « Notes Eve », with the shares of the spec, the bytes of the Drive corpus."""
    world = drive_world
    assert world.fake_drive is fake_drive
    frank = world.frank
    assert frank.email == ACCOUNTS["frank"]
    assert world.role_of(world.acme, frank) == "member"
    assert world.role_of(world.globex, frank) is None
    assert base_members(world, world.contrats) == {
        world.carole.id: KB_OWNER,
        world.eve.id: KB_READER,
        frank.id: KB_READER,
    }
    assert world.client_as(frank, world.acme).get("/api/organization").status_code == 200

    # Every person has a Google account: their Forge sub and email.
    for person in world.people.values():
        account = world.google_account(person)
        assert (account.sub, account.email) == (person.google_sub, person.email)
    assert len({p.google_sub for p in world.people.values()}) == len(world.people)

    d = world.drive
    shared = d.shared_folder
    assert (shared.name, shared.owner, shared.is_folder) == (
        "Contrats partagés",
        ACCOUNTS["carole"],
        True,
    )
    children = {i.name: i for i in fake_drive.items.values() if i.parents == [shared.id]}
    assert set(children) == {
        "Contrat-cadre.pdf",
        "Avenant confidentiel",
        "Procédure badges",
        "Tarifs",
        "Archives",
    }
    assert children["Archives"] is d.archives and d.archives.is_folder
    assert d.old_contract.parents == [d.archives.id]
    assert d.old_contract.name == "Ancien-contrat.pdf"

    # Contents: the versioned Drive corpus (PDF as such, native files by their exports).
    assert d.framework_contract.content == corpus.read(corpus.CONTRACT_PDF)
    assert d.old_contract.content == corpus.read(corpus.OLD_CONTRACT_PDF)
    assert d.amendment.mime_type == DOCUMENT
    assert d.amendment.exports == {DOCX: corpus.read(corpus.AMENDMENT_DOCX)}
    assert d.badges.mime_type == DOCUMENT
    assert d.badges.exports == {DOCX: corpus.read(corpus.BADGES_DOCX)}
    assert d.tariffs.mime_type == SPREADSHEET
    assert d.tariffs.exports == {XLSX: corpus.read(corpus.TARIFFS_XLSX)}
    workbook = openpyxl.load_workbook(io.BytesIO(d.tariffs.exports[XLSX]))
    assert len(workbook.sheetnames) == 2

    # Shares (Frank and Dave are never readers; Bob is not in the legal group).
    assert fake_drive.groups == {LEGAL_GROUP: {ACCOUNTS["eve"]}}
    assert readers_among(world, shared) == {"carole"}
    assert readers_among(world, d.framework_contract) == {"carole", "eve", "alice"}
    assert readers_among(world, d.amendment) == {"carole"}
    assert readers_among(world, d.badges) == {"carole", "eve"}
    assert readers_among(world, d.tariffs) == {"carole", "eve"}
    assert readers_among(world, d.archives) == {"carole"}
    assert readers_among(world, d.old_contract) == {"carole", "eve"}
    assert (d.eve_notes.name, d.eve_notes.owner) == ("Notes Eve", ACCOUNTS["eve"])
    assert readers_among(world, d.eve_notes) == {"eve"}
    assert (d.private_folder.name, d.private_folder.owner) == ("Privé", ACCOUNTS["carole"])
    assert readers_among(world, d.private_folder) == {"carole"}
    assert not any(fake_drive.can_read(frank.email, item) for item in fake_drive.items.values())

    # Nobody is connected yet, and the world asked nothing of Drive.
    assert all(drive_connection_rows(world, p) == [] for p in world.people.values())
    assert fake_drive.requests == []


@pytest.mark.parametrize("status", ["connected", "reconnect_required"])
def test_connect_drive_helper_stores_an_encrypted_connection(
    drive_world: World, fake_google: FakeGoogle, status: str
) -> None:
    """`world.connect_drive(person, status=…)`: the row the Drive callback would write (personal,
    under the user's RLS), with a refresh token of the fake Google, encrypted with the test key;
    the world's applications have Drive available with the same key."""
    world = drive_world
    eve = world.eve
    connection = world.connect_drive(eve, status=status)

    rows = drive_connection_rows(world, eve)
    assert len(rows) == 1
    row = rows[0]
    assert row["user_id"] == eve.id
    assert row["connection_id"] == connection.connection_id
    assert (row["google_sub"], row["google_email"]) == (eve.google_sub, eve.email)
    assert row["status"] == status
    assert row["granted_at"] == row["updated_at"] == world.now

    # The refresh token is the fake Google's (an offline grant of Eve, Drive read-only) and is
    # stored encrypted only.
    grant = connection.grant
    assert grant.account == world.google_account(eve)
    assert DRIVE_READONLY in grant.scopes
    assert grant.refresh_token in fake_google.issued_refresh_tokens
    ciphertext = bytes(row["refresh_token_ciphertext"])
    assert grant.refresh_token.encode() not in ciphertext
    cipher = TokenCipher.from_settings(drive_test_settings())
    assert cipher is not None
    assert cipher.decrypt(eve.id, ciphertext) == grant.refresh_token

    # Personal: nobody else sees it, and a second connection replaces the first one.
    assert drive_connection_rows(world, world.carole) == []
    again = world.connect_drive(eve)
    rows = drive_connection_rows(world, eve)
    assert [(r["connection_id"], r["status"]) for r in rows] == [(again.connection_id, "connected")]
    assert again.connection_id != connection.connection_id

    # The applications of the world talk to the fake Drive, with Drive available.
    client = world.client_as(eve, world.acme)
    assert client.app.state.settings.drive_available() is True  # type: ignore[attr-defined]
    token = fake_google.issue_access_token(again.grant)
    transport = client.app.state.http_transport  # type: ignore[attr-defined]
    with httpx.Client(transport=transport) as http:
        response = http.get(
            f"{DRIVE_API}/files/{world.drive.framework_contract.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 200, response.text
    assert response.json()["id"] == world.drive.framework_contract.id
