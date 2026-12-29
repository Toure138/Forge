"""Knowledge bases: create, list, read, rename (spec 004, T022), change the level and delete
(T024). Fixture `kb_world` (`tests/factories.py`): « Contrats » (Acme: Carole owner, Eve reader),
« RH » (Acme, confidential: Alice owner), « Ventes » (Globex: Gina owner).

AC-1 (the creator is the sole base Owner; no level, no base), AC-2 (a Guest cannot create a base,
audited), AC-3 (names are not unique, nothing reveals the other base), AC-4 (my bases only; T054:
for a Member of the organization who is not a member, every action on the base gets the answer of
a base that does not exist), FR-66 (every change is in the organization's audit log, with its
author).
"""

import logging
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from app.auth.dependencies import Principal
from app.core.authz import OrgContext, Role, permissions_for
from app.services import knowledge_bases
from app.services.storage import OriginalStore
from tests.api.test_search import SpyEmbedder
from tests.conftest import RequestDbFactory
from tests.db.conftest import DEFAULT_MODEL_ID, insert, set_context
from tests.factories import Person, World
from tests.fakes.models import FakeModels

KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}
ALL_KB_PERMISSIONS = ["kb:manage", "kb:read", "kb:write"]


def entries_since(world: World, org: uuid.UUID, before: list[dict[str, Any]]) -> list[Any]:
    """(actor, action, outcome, target type, target id, details) of the entries added to `org`'s
    audit log since `before`."""
    return [
        (
            e["actor_user_id"],
            e["action"],
            e["outcome"],
            e["target_type"],
            e["target_id"],
            e["details"],
        )
        for e in world.audit(org)[len(before) :]
    ]


@contextmanager
def held_open(path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`path` in use by another reader: really open under Windows (a sharing violation then
    refuses its deletion); elsewhere, where an open file can be deleted, its deletion is refused
    the same way (`PermissionError`)."""
    if sys.platform == "win32":
        with path.open("rb"):
            yield
        return
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self == path:
            raise PermissionError(13, "in use", str(self))
        real_unlink(self, missing_ok=missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", unlink)
        yield


def bases_named(world: World, org: uuid.UUID, name: str) -> list[dict[str, Any]]:
    return world.query(
        org,
        "SELECT id, name, level, created_by FROM knowledge_bases"
        " WHERE organization_id = %s AND name = %s ORDER BY created_at, id",
        org,
        name,
    )


def members_of(world: World, org: uuid.UUID, kb_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = world.query(
        org,
        "SELECT user_id, role FROM knowledge_base_members"
        " WHERE organization_id = %s AND knowledge_base_id = %s",
        org,
        kb_id,
    )
    return {row["user_id"]: row["role"] for row in rows}


# --- T022: create, list, read, rename ---


def test_member_creates_base_and_becomes_sole_owner(kb_world: World) -> None:
    """AC-1: Carole creates « Juridique » at the standard level: she is its sole base Owner, the
    base is in her list with her role and its level, and Acme's audit log has the creation with
    Carole as author and the level chosen."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)

    response = carole.post(
        "/api/knowledge-bases", json={"name": "  Juridique  ", "level": "standard"}
    )

    assert response.status_code == 201, response.text
    body = response.json()
    kb_id = uuid.UUID(body["id"])
    assert body == {
        "id": str(kb_id),
        "name": "Juridique",  # blanks removed
        "level": "standard",
        "my_role": "owner",
        "document_count": 0,
        "created_at": world.now.isoformat().replace("+00:00", "Z"),
        "permissions": ALL_KB_PERMISSIONS,
    }
    assert members_of(world, world.acme, kb_id) == {world.carole.id: "owner"}
    [row] = bases_named(world, world.acme, "Juridique")
    assert (row["id"], row["level"], row["created_by"]) == (kb_id, "standard", world.carole.id)
    listed = {b["id"]: b for b in carole.get("/api/knowledge-bases").json()}
    assert listed[str(kb_id)] == {
        "id": str(kb_id),
        "name": "Juridique",
        "level": "standard",
        "my_role": "owner",
        "document_count": 0,
    }
    assert entries_since(world, world.acme, before) == [
        (
            world.carole.id,
            "knowledge_base.created",
            "success",
            "knowledge_base",
            str(kb_id),
            {"name": "Juridique", "level": "standard"},
        )
    ]


def test_confidential_base_can_be_created(kb_world: World) -> None:
    """FR-55: the creator chooses the level; « confidential » is kept as chosen."""
    world = kb_world
    response = world.client_as(world.eve, world.acme).post(
        "/api/knowledge-bases", json={"name": "Paie", "level": "confidential"}
    )
    assert response.status_code == 201, response.text
    assert response.json()["level"] == "confidential"
    assert world.audit(world.acme)[-1]["details"] == {"name": "Paie", "level": "confidential"}


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Juridique"},
        {"name": "Juridique", "level": None},
        {"name": "Juridique", "level": ""},
    ],
    ids=["missing", "null", "empty"],
)
def test_create_without_level_is_rejected(kb_world: World, body: dict[str, Any]) -> None:
    """AC-1 (FR-55): no level, no base: 422, nothing written, nothing audited."""
    world = kb_world
    before = world.audit(world.acme)
    response = world.client_as(world.carole, world.acme).post("/api/knowledge-bases", json=body)
    assert response.status_code == 422
    assert bases_named(world, world.acme, "Juridique") == []
    assert world.audit(world.acme) == before


def test_guest_cannot_create_base_and_denial_is_audited(kb_world: World) -> None:
    """AC-2 (FR-2): Dave, Guest, is refused (403), nothing is created, the refusal is audited;
    he cannot list bases either."""
    world = kb_world
    before = world.audit(world.acme)
    dave = world.client_as(world.dave, world.acme)

    response = dave.post("/api/knowledge-bases", json={"name": "Dave", "level": "standard"})

    assert response.status_code == 403
    assert response.json() == PERMISSION_DENIED
    assert bases_named(world, world.acme, "Dave") == []
    assert entries_since(world, world.acme, before) == [
        (
            world.dave.id,
            "permission.denied",
            "denied",
            "organization",
            str(world.acme),
            {"permission": "knowledge_bases:use"},
        )
    ]
    listing = dave.get("/api/knowledge-bases")
    assert (listing.status_code, listing.json()) == (403, PERMISSION_DENIED)


def test_same_name_is_allowed_without_revealing_other_base(kb_world: World) -> None:
    """AC-3 (FR-1, FR-4): Alice creates « Contrats » too: accepted, with nothing that reveals
    Carole's base; Carole still sees only hers, Alice only her own."""
    world = kb_world
    alice = world.client_as(world.alice, world.acme)

    response = alice.post("/api/knowledge-bases", json={"name": "Contrats", "level": "standard"})

    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {
        "id",
        "name",
        "level",
        "my_role",
        "document_count",
        "created_at",
        "permissions",
    }
    assert body["id"] != str(world.contrats.id)
    assert (body["my_role"], body["document_count"]) == ("owner", 0)
    assert str(world.contrats.id) not in response.text
    assert len(bases_named(world, world.acme, "Contrats")) == 2
    carole_bases = world.client_as(world.carole, world.acme).get("/api/knowledge-bases").json()
    assert [b["id"] for b in carole_bases] == [str(world.contrats.id)]
    alice_bases = alice.get("/api/knowledge-bases").json()
    assert sorted(b["id"] for b in alice_bases) == sorted([body["id"], str(world.rh.id)])


def test_my_bases_exclude_others(kb_world: World) -> None:
    """AC-4 (FR-4): Eve, not a member of « RH », does not see it; each base comes with her role,
    its level and its number of documents. Bob, Admin and member of no base, sees none here (the
    administration view is T025's)."""
    world = kb_world
    world.document(world.contrats, "Bail.pdf")
    world.document(world.contrats, "Avenant.pdf", "error", "unreadable")
    world.indexed_document(world.contrats, ["Clause de résiliation"])
    world.document(world.rh, "Salaires.xlsx")
    projets = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "editor"})

    eve = world.client_as(world.eve, world.acme).get("/api/knowledge-bases")
    bob = world.client_as(world.bob, world.acme).get("/api/knowledge-bases")
    gina = world.client_as(world.gina, world.globex).get("/api/knowledge-bases")

    assert eve.status_code == 200, eve.text
    assert eve.json() == [  # by name
        {
            "id": str(world.contrats.id),
            "name": "Contrats",
            "level": "standard",
            "my_role": "reader",
            "document_count": 3,
        },
        {
            "id": str(projets.id),
            "name": "Projets",
            "level": "standard",
            "my_role": "editor",
            "document_count": 0,
        },
    ]
    assert (bob.status_code, bob.json()) == (200, [])
    assert [b["id"] for b in gina.json()] == [str(world.ventes.id)]


NONEXISTENT_ACTIONS = ["list", "documents", "search", "start_rag", "download"]


@pytest.mark.parametrize("action", NONEXISTENT_ACTIONS)
def test_non_member_sees_base_as_nonexistent(kb_world: World, action: str) -> None:
    """AC-4 (FR-4), T054: Eve, Member of Acme, is not a member of « RH », which holds an indexed
    document (recognizable name and text) and its original. Listing her bases, « RH » is not
    there. With the id of « RH », listing its documents, searching it, starting a RAG
    conversation on it, downloading its original: each request gets exactly the answer (status,
    body, headers) of a base that does not exist; nothing of « RH » is in it, no model is built or
    called, no question is embedded, and nothing goes to Acme's audit log (platform log only,
    R19)."""
    world = kb_world
    secret_name, secret_text = "Licenciements-Zorglub.pdf", "Plan social Ornithorynque"
    document = world.indexed_document(world.rh, [secret_text], name=secret_name)
    world.original(document)
    models, embedder = FakeModels(default=["Jamais"]), SpyEmbedder()
    eve = world.client_as(world.eve, world.acme, models=models, embedder=embedder)
    before = world.audit(world.acme)

    def attempt(kb_id: uuid.UUID) -> Any:
        base = f"/api/knowledge-bases/{kb_id}"
        if action == "documents":
            return eve.get(f"{base}/documents")
        if action == "search":
            body = {"query": secret_text, "knowledge_base_ids": [str(kb_id)]}
            return eve.post("/api/knowledge-bases/search", json=body)
        if action == "start_rag":
            body = {"message": secret_text, "knowledge_base_ids": [str(kb_id)]}
            return eve.post("/api/agents/rag/invoke", json=body)
        return eve.get(f"{base}/documents/{document.id}/original")

    if action == "list":
        response = eve.get("/api/knowledge-bases")
        assert response.status_code == 200, response.text
        assert [base["id"] for base in response.json()] == [str(world.contrats.id)]
        assert str(world.rh.id) not in response.text and '"RH"' not in response.text
    else:
        response, unknown = attempt(world.rh.id), attempt(uuid.uuid4())
        assert (response.status_code, response.json()) == (404, KB_NOT_FOUND)
        assert response.content == unknown.content
        assert response.headers.multi_items() == unknown.headers.multi_items()
    for secret in (secret_name, "Zorglub", "Ornithorynque", str(document.id)):
        assert secret not in response.text
    assert (models.calls, models.built, embedder.queries) == ([], [], [])
    assert world.audit(world.acme) == before


def test_get_base_returns_my_permissions(kb_world: World) -> None:
    """FR-5: the detail of a base carries my role and my permissions in it (sorted)."""
    world = kb_world
    world.document(world.contrats, "Bail.pdf")
    world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "editor"})
    projets = world.kbs["Projets"]
    eve = world.client_as(world.eve, world.acme)
    carole = world.client_as(world.carole, world.acme)

    expected = {
        (eve, world.contrats.id): ("reader", ["kb:read"], 1),
        (eve, projets.id): ("editor", ["kb:read", "kb:write"], 0),
        (carole, world.contrats.id): ("owner", ALL_KB_PERMISSIONS, 1),
    }
    for (client, kb_id), (role, permissions, count) in expected.items():
        response = client.get(f"/api/knowledge-bases/{kb_id}")
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["id"], body["my_role"], body["permissions"], body["document_count"]) == (
            str(kb_id),
            role,
            permissions,
            count,
        )
        assert body["created_at"] == world.now.isoformat().replace("+00:00", "Z")


def test_owner_renames_base_audited(kb_world: World) -> None:
    """FR-3, FR-66: Carole renames « Contrats »; the new name is returned and listed, and the
    rename is audited with both names. Eve (reader) is refused (403, audited with the base)."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)
    path = f"/api/knowledge-bases/{world.contrats.id}"

    response = carole.patch(path, json={"name": " Contrats 2027 "})

    assert response.status_code == 200, response.text
    assert (response.json()["name"], response.json()["my_role"]) == ("Contrats 2027", "owner")
    assert carole.get(path).json()["name"] == "Contrats 2027"
    assert entries_since(world, world.acme, before) == [
        (
            world.carole.id,
            "knowledge_base.renamed",
            "success",
            "knowledge_base",
            str(world.contrats.id),
            {"from_name": "Contrats", "to_name": "Contrats 2027"},
        )
    ]

    before = world.audit(world.acme)
    refused = world.client_as(world.eve, world.acme).patch(path, json={"name": "Eve"})
    assert (refused.status_code, refused.json()) == (403, PERMISSION_DENIED)
    assert carole.get(path).json()["name"] == "Contrats 2027"
    assert entries_since(world, world.acme, before) == [
        (
            world.eve.id,
            "permission.denied",
            "denied",
            "knowledge_base",
            str(world.contrats.id),
            {"permission": "kb:manage", "knowledge_base_id": str(world.contrats.id)},
        )
    ]


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_rename_validates_the_name(kb_world: World, name: str) -> None:
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    response = carole.patch(f"/api/knowledge-bases/{world.contrats.id}", json={"name": name})
    assert response.status_code == 422
    assert bases_named(world, world.acme, "Contrats") != []


@pytest.mark.parametrize("action", ["get", "rename"])
def test_other_org_base_is_not_found(kb_world: World, action: str) -> None:
    """FR-4 (constitution X): a base of another organization answers exactly as a base that does
    not exist, and nothing changes."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)

    def attempt(kb_id: uuid.UUID) -> Any:
        path = f"/api/knowledge-bases/{kb_id}"
        if action == "get":
            return carole.get(path)
        return carole.patch(path, json={"name": "Piratée"})

    other_org, unknown = attempt(world.ventes.id), attempt(uuid.uuid4())

    assert (other_org.status_code, other_org.json()) == (404, KB_NOT_FOUND)
    assert other_org.content == unknown.content
    assert other_org.headers.multi_items() == unknown.headers.multi_items()
    assert [b["name"] for b in bases_named(world, world.globex, "Ventes")] == ["Ventes"]


def org_context(person: Person, org: uuid.UUID, role: Role) -> OrgContext:
    """The context `require` would give `person` in `org` (for service-level tests)."""
    principal = Principal(
        user_id=person.id,
        email=person.email,
        email_normalized=person.email,
        name=person.name,
        picture_url=None,
        csrf_token=person.csrf_token,
        session_token_hash=b"",
    )
    return OrgContext(principal, org, "?", role, permissions_for(role))


async def test_my_bases_filter_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: « my bases » filter the organization explicitly, in addition to RLS. Under
    Acme's context, listing Carole's bases as if Globex were active finds nothing (RLS alone would
    let « Contrats » through)."""
    world = kb_world
    async with request_db_factory() as db:
        await db.set_user(world.carole.id, world.carole.email)
        await db.set_organization(world.acme)
        mine = await knowledge_bases.list_mine(
            db, org_context(world.carole, world.acme, Role.MEMBER)
        )
        crossed = await knowledge_bases.list_mine(
            db, org_context(world.carole, world.globex, Role.MEMBER)
        )
    assert [b.name for b in mine] == ["Contrats"]
    assert crossed == []


# --- T024: level and real deletion ---


def test_owner_changes_level_both_ways_audited(kb_world: World) -> None:
    """FR-55, FR-66, AC-66 (level change by the base Owner): Carole moves « Contrats » to
    confidential, then back to standard; each change is audited with both levels, and an
    unchanged level is not. Eve (reader) is refused (403, audited) and the level stays."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)
    level = f"/api/knowledge-bases/{world.contrats.id}/level"

    up = carole.put(level, json={"level": "confidential"})
    assert up.status_code == 200, up.text
    assert (up.json()["level"], up.json()["my_role"]) == ("confidential", "owner")
    same = carole.put(level, json={"level": "confidential"})
    assert (same.status_code, same.json()["level"]) == (200, "confidential")
    down = carole.put(level, json={"level": "standard"})
    assert (down.status_code, down.json()["level"]) == (200, "standard")

    target = str(world.contrats.id)
    assert entries_since(world, world.acme, before) == [
        (
            world.carole.id,
            "knowledge_base.level_changed",
            "success",
            "knowledge_base",
            target,
            {"from_level": "standard", "to_level": "confidential"},
        ),
        (
            world.carole.id,
            "knowledge_base.level_changed",
            "success",
            "knowledge_base",
            target,
            {"from_level": "confidential", "to_level": "standard"},
        ),
    ]

    before = world.audit(world.acme)
    refused = world.client_as(world.eve, world.acme).put(level, json={"level": "confidential"})
    assert (refused.status_code, refused.json()) == (403, PERMISSION_DENIED)
    assert carole.get(f"/api/knowledge-bases/{world.contrats.id}").json()["level"] == "standard"
    assert [e[1:3] for e in entries_since(world, world.acme, before)] == [
        ("permission.denied", "denied")
    ]


def test_level_must_be_known(kb_world: World) -> None:
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    for body in ({}, {"level": "secret"}, {"level": None}):
        response = carole.put(f"/api/knowledge-bases/{world.contrats.id}/level", json=body)
        assert response.status_code == 422, body


def org_rows(world: World, org: uuid.UUID) -> dict[str, list[dict[str, Any]]]:
    """Every row of the organization's base tables, read as `forge_app` without any filter
    other than the organization's context (RLS)."""
    return {
        table: world.query(org, f"SELECT * FROM {table}")
        for table in ("knowledge_bases", "knowledge_base_members", "documents")
    }


def worker_rows(world: World, org: uuid.UUID) -> dict[str, list[dict[str, Any]]]:
    """Every row the worker can read in the organization: documents, passages, jobs."""
    return {
        table: world.worker_query(org, f"SELECT * FROM {table}")
        for table in ("documents", "chunks", "ingestion_jobs")
    }


def mentions(rows: dict[str, list[dict[str, Any]]], ids: set[uuid.UUID]) -> list[str]:
    """The tables whose rows carry one of `ids` in any column."""
    return sorted(
        table
        for table, table_rows in rows.items()
        for row in table_rows
        if any(isinstance(value, uuid.UUID) and value in ids for value in row.values())
    )


def start_rag_conversation(world: World, person: Person, kb_ids: list[uuid.UUID]) -> uuid.UUID:
    """A RAG conversation of `person` on `kb_ids` (FR-46), written as `forge_app` under the
    person's context, as the RAG route will do (T047)."""
    conversation = uuid.uuid4()
    conn = world.conn
    set_context(conn, org=world.acme, user=person.id)
    insert(
        conn,
        "conversations",
        {
            "id": conversation,
            "organization_id": world.acme,
            "user_id": person.id,
            "agent_name": "rag",
            "created_at": world.now,
            "last_message_at": world.now,
            "model_id": DEFAULT_MODEL_ID,
        },
    )
    for kb_id in kb_ids:
        insert(
            conn,
            "conversation_knowledge_bases",
            {
                "organization_id": world.acme,
                "conversation_id": conversation,
                "user_id": person.id,
                "knowledge_base_id": kb_id,
            },
        )
    conn.commit()
    return conversation


def conversation_bases(world: World, person: Person, conversation: uuid.UUID) -> list[uuid.UUID]:
    set_context(world.conn, org=world.acme, user=person.id)
    rows = world.conn.execute(
        "SELECT knowledge_base_id FROM conversation_knowledge_bases"
        " WHERE organization_id = %s AND conversation_id = %s ORDER BY knowledge_base_id",
        (world.acme, conversation),
    ).fetchall()
    world.conn.commit()
    return [row[0] for row in rows]


def test_owner_deletes_base_really(kb_world: World) -> None:
    """FR-3, FR-35, AC-40 and AC-43 (base deletion): Carole deletes « Projets » (an indexed
    document with passages, a pending one with its job, one in error). Nothing of it remains in
    the organization's data, read without filter as `forge_app` and as `forge_worker`; its
    originals are gone; `knowledge_base.deleted` gives the number of documents; Eve's
    conversation still counts « Projets » among its bases. « Contrats » is untouched."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "editor"})
    indexed = world.indexed_document(projets, ["Jalon 1 : livraison", "Jalon 2 : recette"])
    pending = world.document(projets, "Planning.xlsx")
    failed = world.document(projets, "Scan.png", "error", "no_text")
    kept = world.indexed_document(world.contrats, ["Clause de résiliation"])
    originals = {doc: world.original(doc) for doc in (indexed.id, pending, failed, kept.id)}
    conversation = start_rag_conversation(world, world.eve, [world.contrats.id, projets.id])
    gone = {projets.id, indexed.id, pending, failed, *indexed.chunks}
    assert mentions(org_rows(world, world.acme), gone) != []
    before = world.audit(world.acme)

    response = world.client_as(world.carole, world.acme).delete(
        f"/api/knowledge-bases/{projets.id}"
    )

    assert response.status_code == 204, response.text
    assert response.content == b""
    assert mentions(org_rows(world, world.acme), gone) == []
    assert mentions(worker_rows(world, world.acme), gone) == []
    for doc in (indexed.id, pending, failed):
        assert not originals[doc].exists()
    assert originals[kept.id].exists()
    assert world.worker_query(
        world.acme, "SELECT count(*) AS n FROM chunks WHERE document_id = %s", kept.id
    ) == [{"n": 1}]
    assert entries_since(world, world.acme, before) == [
        (
            world.carole.id,
            "knowledge_base.deleted",
            "success",
            "knowledge_base",
            str(projets.id),
            {"name": "Projets", "level": "standard", "document_count": 3},
        )
    ]
    assert conversation_bases(world, world.eve, conversation) == sorted(
        [world.contrats.id, projets.id]
    )
    eve = world.client_as(world.eve, world.acme)
    assert eve.get(f"/api/knowledge-bases/{projets.id}").json() == KB_NOT_FOUND
    assert [b["name"] for b in eve.get("/api/knowledge-bases").json()] == ["Contrats"]


@pytest.mark.parametrize("who", ["eve", "dave"])
def test_only_a_base_owner_deletes_the_base(kb_world: World, who: str) -> None:
    """FR-3: Eve (reader) and Dave (Guest) get 403 `permission_denied`; nothing is deleted. The
    administrators' path (Bob, not a member: FR-11) is tested in `test_kb_admin.py` (T025)."""
    world = kb_world
    document = world.indexed_document(world.contrats, ["Clause"]).id
    original = world.original(document)
    client = world.client_as(getattr(world, who), world.acme)

    response = client.delete(f"/api/knowledge-bases/{world.contrats.id}")

    assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
    assert [b["name"] for b in bases_named(world, world.acme, "Contrats")] == ["Contrats"]
    assert original.exists()


def test_delete_with_locked_file_is_logged_and_left_for_sweep(
    kb_world: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-35 (plan « Suppression réelle »): an original still open (a reading under Windows)
    cannot be deleted. The base is deleted anyway (204, nothing left in the database), the other
    originals are deleted, and the locked one is logged by identifiers only, then left to the
    worker's sweep of orphans."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "owner"})
    locked = world.indexed_document(projets, ["Texte"], name="Secret-Fusion.pdf").id
    free = world.document(projets, "Planning.xlsx")
    locked_path, free_path = world.original(locked), world.original(free)
    client = world.client_as(world.carole, world.acme)

    with caplog.at_level(logging.INFO, logger="forge.storage"), held_open(locked_path, monkeypatch):
        response = client.delete(f"/api/knowledge-bases/{projets.id}")

    assert response.status_code == 204, response.text
    assert locked_path.exists()  # left for the sweep
    assert not free_path.exists()
    assert mentions(org_rows(world, world.acme), {projets.id, locked, free}) == []
    [record] = [r for r in caplog.records if r.name == "forge.storage"]
    assert record.levelno == logging.WARNING
    message = record.getMessage()
    assert str(locked) in message and str(world.acme) in message
    assert "Secret-Fusion" not in message and "Projets" not in message


def test_files_are_deleted_only_after_the_commit(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Suppression réelle »: the database deletion is committed BEFORE any original is
    touched. When the store deletes a file, another connection already sees the base gone."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "owner"})
    document = world.document(projets, "Planning.xlsx")
    world.original(document)
    seen: list[int] = []
    real_delete = OriginalStore.delete

    def delete(store: OriginalStore, organization_id: uuid.UUID, document_id: uuid.UUID) -> Any:
        rows = world.query(
            world.acme, "SELECT count(*) AS n FROM knowledge_bases WHERE id = %s", projets.id
        )
        seen.append(rows[0]["n"])
        return real_delete(store, organization_id, document_id)

    monkeypatch.setattr(OriginalStore, "delete", delete)
    response = world.client_as(world.carole, world.acme).delete(
        f"/api/knowledge-bases/{projets.id}"
    )
    assert response.status_code == 204, response.text
    assert seen == [0]
