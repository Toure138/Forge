"""The administrator manages, never reads (spec 004, T025): FR-10 to FR-13, FR-55, FR-66.

AC-14 (administration view: metadata only, no document name, passage or excerpt), AC-15 (base and
members volet: an Owner or Admin of the organization who is not a member gets the explicit refusal,
audited), AC-16 (delete, designate a base Owner, change the level without being a member, still
without reading), AC-17 (adding oneself: audited « admin access », mention seen by the members),
AC-18 (no management of the other members), AC-19 (a Member of the organization gets the answer of
a base that does not exist). T054: AC-15 (the reading volet: documents, statuses, search, RAG,
download) and AC-17 (once added, Bob reads and questions the base). Fixture `kb_world`:
« Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme, confidential: Alice owner),
« Ventes » (Globex: Gina owner). Bob is Admin of Acme and a member of no base.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from app.auth.dependencies import Principal
from app.core.authz import OrgContext, Role, permissions_for
from app.services import knowledge_bases
from tests.api.test_search import SpyEmbedder
from tests.conftest import RequestDbFactory, create_test_app
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import IndexedDocument, Person, SeededFile, World
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels

KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}
NOT_A_MEMBER = {
    "code": "not_a_knowledge_base_member",
    "message": "You are not a member of this knowledge base.",
}
ADMINISTRATION = "/api/knowledge-bases/administration"
CLAUDE = DEFAULT_MODEL_ID
SEARCH = "/api/knowledge-bases/search"
# A recognizable document of « RH » (T054): none of it may reach someone who cannot read « RH ».
RH_DOCUMENT_NAME = "Salaires-Quetzalcoatl.pdf"
RH_PASSAGE = "Grille Zorglub des salaires de direction."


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


def stamp(moment: datetime) -> str:
    """A datetime as the API writes it."""
    return moment.isoformat().replace("+00:00", "Z")


def member_json(person: Person, role: str, added_as_admin_at: datetime | None = None) -> Any:
    return {
        "user_id": str(person.id),
        "name": person.name,
        "email": person.email,
        "role": role,
        "added_as_admin_at": None if added_as_admin_at is None else stamp(added_as_admin_at),
    }


def members_of(world: World, org: uuid.UUID, kb_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = world.query(
        org,
        "SELECT user_id, role FROM knowledge_base_members"
        " WHERE organization_id = %s AND knowledge_base_id = %s",
        org,
        kb_id,
    )
    return {row["user_id"]: row["role"] for row in rows}


def rh_document(world: World) -> IndexedDocument:
    """An indexed document of « RH », with its original, and Claude permitted for confidential
    bases in Acme: a RAG run on « RH » could go through for whoever may read it, so that a refusal
    can only come from the membership (T054)."""
    world.execute(
        world.acme,
        "UPDATE organizations SET confidential_model_ids = %s WHERE id = %s",
        [CLAUDE],
        world.acme,
    )
    document = world.indexed_document(world.rh, [RH_PASSAGE], name=RH_DOCUMENT_NAME)
    world.original(document)
    return document


def citing(document: IndexedDocument) -> str:
    return f"La grille est fixée [{document.chunks[0].hex[:8]}]."


def base_exists(world: World, org: uuid.UUID, kb_id: uuid.UUID) -> bool:
    return bool(
        world.query(
            org,
            "SELECT id FROM knowledge_bases WHERE organization_id = %s AND id = %s",
            org,
            kb_id,
        )
    )


# --- AC-14: the administration view ---

STATUSES = ("up_to_date", "syncing", "delayed", "suspended")
NO_MOUNT = {"count": 0, "statuses": dict.fromkeys(STATUSES, 0)}


def test_admin_list_shows_metadata_without_document_names(kb_world: World) -> None:
    """AC-14 (FR-10): Bob, Admin, member of no base, sees every base of Acme with its name, level,
    members and their roles, number of documents, volume, creation date and the « ownerless »
    flag; nothing of Globex; and no document name, passage or excerpt, checked with
    recognizable names and texts."""
    world = kb_world
    secret_names = ["Licenciement-Zorglub.pdf", "Salaires-Quetzal.xlsx", "Brouillon-Xylo.txt"]
    secret_texts = ["Clause confidentielle Wombat", "Indemnité Ornithorynque"]
    world.indexed_document(
        world.contrats, secret_texts, name=secret_names[0], content=b"%PDF-1.7 Zorglub" * 10
    )
    world.document(world.contrats, secret_names[2], "error", "no_text", content=b"Xylo" * 25)
    world.document(world.rh, secret_names[1], content=b"Quetzal" * 3)
    ownerless = world.kb("Archives", world.acme, members={world.eve: "reader"})
    world.document(world.ventes, "Globex-Prix.pdf", content=b"%PDF-1.7 Globex")

    response = world.client_as(world.bob, world.acme).get(ADMINISTRATION)

    assert response.status_code == 200, response.text
    created = stamp(world.now)
    assert response.json() == [
        {
            "id": str(ownerless.id),
            "name": "Archives",
            "level": "standard",
            "members": [member_json(world.eve, "reader")],
            "document_count": 0,
            "size_bytes": 0,
            "created_at": created,
            "ownerless": True,
            "drive_mounts": NO_MOUNT,
        },
        {
            "id": str(world.contrats.id),
            "name": "Contrats",
            "level": "standard",
            "members": [member_json(world.carole, "owner"), member_json(world.eve, "reader")],
            "document_count": 2,
            "size_bytes": 160 + 100,
            "created_at": created,
            "ownerless": False,
            "drive_mounts": NO_MOUNT,
        },
        {
            "id": str(world.rh.id),
            "name": "RH",
            "level": "confidential",
            "members": [member_json(world.alice, "owner")],
            "document_count": 1,
            "size_bytes": 21,
            "created_at": created,
            "ownerless": False,
            "drive_mounts": NO_MOUNT,
        },
    ]
    for secret in [*secret_names, *secret_texts, "Zorglub", "Quetzal", "Xylo", "Wombat"]:
        assert secret not in response.text, secret
    assert "Ventes" not in response.text
    assert "Globex" not in response.text


def test_admin_view_counts_mounts_without_names(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-17 (spec 006, FR-16): Bob, member of no base, sees how many folders are mounted on each
    base and in which state; no name of a folder nor of a file, no path, checked with
    recognizable names. The volume is that of the stored originals: none for Drive."""
    world = drive_world
    folders = [
        fake_drive.add_folder(f"Dossier Wombat {n}", owner=world.carole.email) for n in range(4)
    ]
    later, quiet = world.now + timedelta(hours=1), {"sync_requested_at": None}
    up_to_date = world.mount(world.contrats, folders[0], world.carole, **quiet)
    world.mount(world.contrats, folders[1], world.carole)  # its first synchronization waits
    world.mount(world.contrats, folders[2], world.carole, **quiet, delayed_until=later)
    world.mount(
        world.contrats,
        folders[3],
        world.carole,
        state="suspended",
        suspension_reason="holder_not_editor",
        suspended_at=world.now,
        purge_at=later,
    )
    world.seed_drive_documents(
        up_to_date,
        SeededFile("Quetzal.pdf"),
        SeededFile("Ornithorynque.zip", status="ignored", reason="unsupported_format"),
    )
    world.mount(world.ventes, folders[0], world.gina)

    response = world.client_as(world.bob, world.acme).get(ADMINISTRATION)

    assert response.status_code == 200, response.text
    bases = {base["name"]: base for base in response.json()}
    assert bases["Contrats"]["drive_mounts"] == {"count": 4, "statuses": dict.fromkeys(STATUSES, 1)}
    assert (bases["Contrats"]["document_count"], bases["Contrats"]["size_bytes"]) == (1, 0)
    assert bases["RH"]["drive_mounts"] == NO_MOUNT
    for secret in ("Wombat", "Dossier", "Quetzal", "Ornithorynque", *(f.id for f in folders)):
        assert secret not in response.text, secret


@pytest.mark.parametrize("who", ["carole", "dave"])
def test_administration_view_needs_administer(kb_world: World, who: str) -> None:
    """FR-10, FR-65: a Member (Carole, owner of « Contrats ») or a Guest (Dave) gets 403
    `permission_denied`, audited against the organization."""
    world = kb_world
    before = world.audit(world.acme)
    person = getattr(world, who)

    response = world.client_as(person, world.acme).get(ADMINISTRATION)

    assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
    assert entries_since(world, world.acme, before) == [
        (
            person.id,
            "permission.denied",
            "denied",
            "organization",
            str(world.acme),
            {"permission": "knowledge_bases:administer"},
        )
    ]


def test_administration_path_not_captured_by_kb_id(kb_world: World) -> None:
    """Plan « Contrat API », RP20: `/knowledge-bases/administration` is declared before
    `/knowledge-bases/{kb_id}`, otherwise « administration » would be read as a base id (422)."""
    world = kb_world
    response = world.client_as(world.alice, world.acme).get(ADMINISTRATION)
    assert response.status_code == 200, response.text
    assert [item["name"] for item in response.json()] == ["Contrats", "RH"]

    app = create_test_app(world.clock, world.fake_google, store=world.store)
    paths = [
        route.path
        for route in iter_route_contexts(app.routes)
        if "GET" in (getattr(route, "methods", None) or ())
    ]
    assert paths.index(ADMINISTRATION) < paths.index("/api/knowledge-bases/{kb_id}")


async def test_admin_list_filters_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: the administration view filters the organization explicitly, in addition
    to RLS. Under Acme's context, asking for Globex's bases gives nothing (RLS alone would give
    Acme's), and asking for Acme's gives them."""
    world = kb_world
    principal = Principal(
        user_id=world.bob.id,
        email=world.bob.email,
        email_normalized=world.bob.email,
        name=world.bob.name,
        picture_url=None,
        csrf_token=world.bob.csrf_token,
        session_token_hash=b"",
    )
    admin = permissions_for(Role.ADMIN)
    async with request_db_factory() as db:
        await db.set_user(world.bob.id, world.bob.email)
        await db.set_organization(world.acme)
        own = await knowledge_bases.admin_list(
            db, OrgContext(principal, world.acme, "Acme", Role.ADMIN, admin)
        )
        crossed = await knowledge_bases.admin_list(
            db, OrgContext(principal, world.globex, "Globex", Role.ADMIN, admin)
        )
    assert [info.name for info in own] == ["Contrats", "RH"]
    assert crossed == []


# --- AC-16: manage without reading ---


def test_admin_manages_without_reading(kb_world: World) -> None:
    """AC-16 (FR-11, FR-13, FR-55, FR-66): Bob, member of no base, designates Eve base Owner of
    « Contrats », moves « Contrats » to confidential then back to standard, and deletes « RH »:
    the four actions go through, each one audited with Bob as author (the levels before and
    after); the deletion of « RH » is real; Bob still cannot read « Contrats »."""
    world = kb_world
    document = world.indexed_document(world.rh, ["Grille des salaires"]).id
    original = world.original(document)
    before = world.audit(world.acme)
    bob = world.client_as(world.bob, world.acme)
    contrats = f"/api/knowledge-bases/{world.contrats.id}"

    designated = bob.put(f"{contrats}/members/{world.eve.id}", json={"role": "owner"})
    assert designated.status_code == 200, designated.text
    assert designated.json() == member_json(world.eve, "owner")  # no admin mention: not himself

    up = bob.put(f"{contrats}/level", json={"level": "confidential"})
    assert up.status_code == 200, up.text
    # Bob is not a member: the administration view of the base, never « my role ».
    assert up.json() == {
        "id": str(world.contrats.id),
        "name": "Contrats",
        "level": "confidential",
        "members": [member_json(world.carole, "owner"), member_json(world.eve, "owner")],
        "document_count": 0,
        "size_bytes": 0,
        "created_at": stamp(world.now),
        "ownerless": False,
        "drive_mounts": NO_MOUNT,
    }
    down = bob.put(f"{contrats}/level", json={"level": "standard"})
    assert (down.status_code, down.json()["level"]) == (200, "standard")

    deleted = bob.delete(f"/api/knowledge-bases/{world.rh.id}")
    assert deleted.status_code == 204, deleted.text
    assert not base_exists(world, world.acme, world.rh.id)
    assert not original.exists()

    contrats_id, eve_id = str(world.contrats.id), str(world.eve.id)
    assert entries_since(world, world.acme, before) == [
        (
            world.bob.id,
            "knowledge_base.owner_designated",
            "success",
            "knowledge_base",
            contrats_id,
            {"user_id": eve_id, "from_role": "reader", "to_role": "owner"},
        ),
        (
            world.bob.id,
            "knowledge_base.level_changed",
            "success",
            "knowledge_base",
            contrats_id,
            {"from_level": "standard", "to_level": "confidential"},
        ),
        (
            world.bob.id,
            "knowledge_base.level_changed",
            "success",
            "knowledge_base",
            contrats_id,
            {"from_level": "confidential", "to_level": "standard"},
        ),
        (
            world.bob.id,
            "knowledge_base.deleted",
            "success",
            "knowledge_base",
            str(world.rh.id),
            {"name": "RH", "level": "confidential", "document_count": 1},
        ),
    ]
    assert members_of(world, world.acme, world.contrats.id) == {
        world.carole.id: "owner",
        world.eve.id: "owner",
    }

    before = world.audit(world.acme)
    for path in (contrats, f"{contrats}/members"):
        refused = bob.get(path)
        assert (refused.status_code, refused.json()) == (403, NOT_A_MEMBER), path
    assert [e[1:3] for e in entries_since(world, world.acme, before)] == [
        ("knowledge_base.access_denied", "denied")
    ] * 2


def test_admin_designates_a_new_owner_by_adding_them(kb_world: World) -> None:
    """FR-11: Bob designates Carole (not a member of « RH ») base Owner: she is added as Owner,
    without the admin mention (it is not Bob himself); `knowledge_base.owner_designated`."""
    world = kb_world
    before = world.audit(world.acme)
    bob = world.client_as(world.bob, world.acme)

    response = bob.post(
        f"/api/knowledge-bases/{world.rh.id}/members",
        json={"email": world.carole.email, "role": "owner"},
    )

    assert response.status_code == 201, response.text
    assert response.json() == member_json(world.carole, "owner")
    assert members_of(world, world.acme, world.rh.id) == {
        world.alice.id: "owner",
        world.carole.id: "owner",
    }
    assert entries_since(world, world.acme, before) == [
        (
            world.bob.id,
            "knowledge_base.owner_designated",
            "success",
            "knowledge_base",
            str(world.rh.id),
            {"user_id": str(world.carole.id), "role": "owner"},
        )
    ]


def test_base_owner_changing_a_role_is_not_a_designation(kb_world: World) -> None:
    """FR-11 vs FR-7: Alice, Owner of the organization AND base Owner of « RH », names Bob base
    Owner through her base role: an ordinary `kb_member.added`, not a designation."""
    world = kb_world
    before = world.audit(world.acme)
    alice = world.client_as(world.alice, world.acme)

    response = alice.post(
        f"/api/knowledge-bases/{world.rh.id}/members",
        json={"email": world.bob.email, "role": "owner"},
    )

    assert response.status_code == 201, response.text
    assert [e[1] for e in entries_since(world, world.acme, before)] == ["kb_member.added"]


# --- AC-17: adding oneself ---


def test_admin_self_add_is_audited_and_visible(kb_world: World) -> None:
    """AC-17 (FR-12, FR-66): Bob adds himself as reader of « RH »: he can read it; Acme's audit
    log has a distinct « admin access » event (Bob, « RH », date); Alice sees « Bob — reader —
    added as administrator » with the date. The mention stays when his role changes (R12)."""
    world = kb_world
    document = rh_document(world)
    world.clock.advance(minutes=5)
    added_at = world.now
    before = world.audit(world.acme)
    models = FakeModels(by_model={CLAUDE: [citing(document)]})
    bob = world.client_as(world.bob, world.acme, models=models)
    rh = f"/api/knowledge-bases/{world.rh.id}"

    response = bob.post(f"{rh}/members", json={"email": world.bob.email, "role": "reader"})

    assert response.status_code == 201, response.text
    assert response.json() == member_json(world.bob, "reader", added_at)
    [entry] = world.audit(world.acme)[len(before) :]
    assert (
        entry["actor_user_id"],
        entry["action"],
        entry["outcome"],
        entry["target_type"],
        entry["target_id"],
        entry["details"],
        entry["occurred_at"],
    ) == (
        world.bob.id,
        "knowledge_base.admin_access",
        "success",
        "knowledge_base",
        str(world.rh.id),
        {"user_id": str(world.bob.id), "role": "reader"},
        added_at,
    )
    readable = bob.get(rh)
    assert readable.status_code == 200, readable.text
    assert (readable.json()["my_role"], readable.json()["permissions"]) == ("reader", ["kb:read"])
    # T054 (AC-17): now a member, Bob reads « RH » (documents, original) and questions it (direct
    # search, RAG agent, opening of the citation).
    listed = bob.get(f"{rh}/documents")
    assert listed.status_code == 200, listed.text
    assert [d["name"] for d in listed.json()["items"]] == [RH_DOCUMENT_NAME]
    original = bob.get(f"{rh}/documents/{document.id}/original")
    assert original.status_code == 200, original.text
    searched = bob.post(
        SEARCH, json={"query": RH_PASSAGE, "knowledge_base_ids": [str(world.rh.id)]}
    )
    assert searched.status_code == 200, searched.text
    assert [hit["text"] for hit in searched.json()["hits"]] == [RH_PASSAGE]
    asked = bob.post(
        "/api/agents/rag/invoke",
        json={"message": "Quelle grille ?", "knowledge_base_ids": [str(world.rh.id)]},
    )
    assert asked.status_code == 200, asked.text
    assert asked.json()["output"] == "La grille est fixée [1]."
    assert models.calls == [CLAUDE]
    rag = asked.json()["rag"]
    opened = bob.get(
        f"/api/conversations/{asked.json()['thread_id']}/messages/{rag['message_id']}/citations/1"
    )
    assert opened.json() == {
        "status": "available",
        "citation": rag["citations"][0] | {"text": RH_PASSAGE},
        # A PDF read before the previews (spec 028).
        "preview": {"status": "unavailable", "page": 1, "label": "page", "image": None},
    }

    alice = world.client_as(world.alice, world.acme)
    assert alice.get(f"{rh}/members").json() == [
        member_json(world.alice, "owner"),
        member_json(world.bob, "reader", added_at),
    ]
    world.clock.advance(minutes=5)
    changed = alice.put(f"{rh}/members/{world.bob.id}", json={"role": "editor"})
    assert changed.json() == member_json(world.bob, "editor", added_at)  # R12: the mention stays
    admin_view = {i["name"]: i for i in bob.get(ADMINISTRATION).json()}["RH"]
    assert member_json(world.bob, "editor", added_at) in admin_view["members"]


def test_admin_designates_himself_owner(kb_world: World) -> None:
    """FR-12: Alice, Owner of the organization, not a member of « Contrats », designates herself
    base Owner: admin access (audited as such, with the mention), not a plain designation."""
    world = kb_world
    before = world.audit(world.acme)
    alice = world.client_as(world.alice, world.acme)

    response = alice.post(
        f"/api/knowledge-bases/{world.contrats.id}/members",
        json={"email": world.alice.email, "role": "owner"},
    )

    assert response.status_code == 201, response.text
    assert response.json() == member_json(world.alice, "owner", world.now)
    assert entries_since(world, world.acme, before) == [
        (
            world.alice.id,
            "knowledge_base.admin_access",
            "success",
            "knowledge_base",
            str(world.contrats.id),
            {"user_id": str(world.alice.id), "role": "owner"},
        )
    ]


def test_admin_member_promoting_himself_owner_is_admin_access(kb_world: World) -> None:
    """FR-8, FR-12: Bob, reader of « Projets » (Carole owner), makes himself base Owner through
    `knowledge_bases:administer`: allowed, audited as admin access, with the mention; nobody else
    can raise their own role (FR-8, `test_member_cannot_raise_own_role`)."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "owner", world.bob: "reader"})
    world.clock.advance(minutes=1)
    before = world.audit(world.acme)
    bob = world.client_as(world.bob, world.acme)

    response = bob.put(
        f"/api/knowledge-bases/{projets.id}/members/{world.bob.id}", json={"role": "owner"}
    )

    assert response.status_code == 200, response.text
    assert response.json() == member_json(world.bob, "owner", world.now)
    assert entries_since(world, world.acme, before) == [
        (
            world.bob.id,
            "knowledge_base.admin_access",
            "success",
            "knowledge_base",
            str(projets.id),
            {"user_id": str(world.bob.id), "from_role": "reader", "to_role": "owner"},
        )
    ]


def test_admin_access_mention_keeps_its_first_date(kb_world: World) -> None:
    """R12: Bob adds himself as reader of « RH » (mention at t1), later makes himself base Owner
    through `knowledge_bases:administer` (admin access again, audited): the mention keeps t1."""
    world = kb_world
    bob = world.client_as(world.bob, world.acme)
    members = f"/api/knowledge-bases/{world.rh.id}/members"
    first = world.now
    assert bob.post(members, json={"email": world.bob.email, "role": "reader"}).status_code == 201
    world.clock.advance(minutes=10)
    before = world.audit(world.acme)

    response = bob.put(f"{members}/{world.bob.id}", json={"role": "owner"})

    assert response.status_code == 200, response.text
    assert response.json() == member_json(world.bob, "owner", first)
    assert [e[1] for e in entries_since(world, world.acme, before)] == [
        "knowledge_base.admin_access"
    ]


# --- AC-18: no management of the other members ---


def test_admin_cannot_manage_other_members(kb_world: World) -> None:
    """AC-18 (FR-11): Bob, not a base Owner of « RH », tries to add Carole as editor, to make
    Alice a reader and to remove Alice: each request gets the explicit refusal of a non-member
    (403, audited `knowledge_base.access_denied`); nothing changes. An unknown address gets the
    same refusal: nothing is looked up for him."""
    world = kb_world
    before = world.audit(world.acme)
    bob = world.client_as(world.bob, world.acme)
    members = f"/api/knowledge-bases/{world.rh.id}/members"

    answers = [
        bob.post(members, json={"email": world.carole.email, "role": "editor"}),
        bob.post(members, json={"email": "nobody@acme.example", "role": "reader"}),
        bob.put(f"{members}/{world.alice.id}", json={"role": "reader"}),
        bob.delete(f"{members}/{world.alice.id}"),
    ]

    for answer in answers:
        assert (answer.status_code, answer.json()) == (403, NOT_A_MEMBER)
    assert members_of(world, world.acme, world.rh.id) == {world.alice.id: "owner"}
    target = str(world.rh.id)
    assert (
        entries_since(world, world.acme, before)
        == [
            (
                world.bob.id,
                "knowledge_base.access_denied",
                "denied",
                "knowledge_base",
                target,
                {"permission": "kb:manage"},
            )
        ]
        * 4
    )


def test_admin_member_without_manage_cannot_manage_other_members(kb_world: World) -> None:
    """AC-18, plan « Réponses de refus »: Bob, reader of « Projets », tries to add Eve as editor,
    to make Carole a reader and to remove her: a member without the permission, 403
    `permission_denied`, audited with the base."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "owner", world.bob: "reader"})
    before = world.audit(world.acme)
    bob = world.client_as(world.bob, world.acme)
    members = f"/api/knowledge-bases/{projets.id}/members"

    answers = [
        bob.post(members, json={"email": world.eve.email, "role": "editor"}),
        bob.put(f"{members}/{world.carole.id}", json={"role": "reader"}),
        bob.delete(f"{members}/{world.carole.id}"),
    ]

    for answer in answers:
        assert (answer.status_code, answer.json()) == (403, PERMISSION_DENIED)
    assert members_of(world, world.acme, projets.id) == {
        world.carole.id: "owner",
        world.bob.id: "reader",
    }
    details = {"permission": "kb:manage", "knowledge_base_id": str(projets.id)}
    assert (
        entries_since(world, world.acme, before)
        == [
            (
                world.bob.id,
                "permission.denied",
                "denied",
                "knowledge_base",
                str(projets.id),
                details,
            )
        ]
        * 3
    )


# --- AC-19: a Member of the organization ---


@pytest.mark.parametrize("action", ["delete", "designate", "self_add"])
def test_member_gets_not_found_for_admin_actions(kb_world: World, action: str) -> None:
    """AC-19 (FR-4, FR-65): Carole, Member of Acme, not a member of « RH », tries to delete it, to
    designate a base Owner of it, or to add herself: the answer of a base that does not exist,
    identical to an unknown base; nothing changes; nothing in Acme's audit log."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)

    def attempt(kb_id: uuid.UUID) -> Any:
        base = f"/api/knowledge-bases/{kb_id}"
        if action == "delete":
            return carole.delete(base)
        email = world.eve.email if action == "designate" else world.carole.email
        role = "owner" if action == "designate" else "reader"
        return carole.post(f"{base}/members", json={"email": email, "role": role})

    answer, unknown = attempt(world.rh.id), attempt(uuid.uuid4())

    assert (answer.status_code, answer.json()) == (404, KB_NOT_FOUND)
    assert (answer.content, answer.headers.get("content-length")) == (
        unknown.content,
        unknown.headers.get("content-length"),
    )
    assert base_exists(world, world.acme, world.rh.id)
    assert members_of(world, world.acme, world.rh.id) == {world.alice.id: "owner"}
    assert world.audit(world.acme) == before


# --- AC-15, volet of this phase: reading ---


@pytest.mark.parametrize("what", ["detail", "members"])
def test_admin_non_member_read_is_explicit_403_and_audited(kb_world: World, what: str) -> None:
    """AC-15 (FR-13): Bob, not a member of « RH », asks for its detail or its members: the
    explicit refusal « you are not a member of this base », audited; nothing of « RH » in the
    answer."""
    world = kb_world
    before = world.audit(world.acme)
    path = f"/api/knowledge-bases/{world.rh.id}" + ("/members" if what == "members" else "")

    response = world.client_as(world.bob, world.acme).get(path)

    assert (response.status_code, response.json()) == (403, NOT_A_MEMBER)
    assert "RH" not in response.text
    assert entries_since(world, world.acme, before) == [
        (
            world.bob.id,
            "knowledge_base.access_denied",
            "denied",
            "knowledge_base",
            str(world.rh.id),
            {"permission": "kb:read"},
        )
    ]


# --- AC-15 (T054): reading the content of a base without being a member of it ---

ADMIN_READS = ["documents", "statuses", "search", "rag", "citation", "download"]


def old_citation_of_rh(world: World, bob: TestClient) -> str:
    """The path of a citation of « RH » in one of Bob's answers, given while he was a reader of
    « RH » (he added himself); then Alice takes him out: an Admin who is no longer a member."""
    rh = f"/api/knowledge-bases/{world.rh.id}"
    added = bob.post(f"{rh}/members", json={"email": world.bob.email, "role": "reader"})
    assert added.status_code == 201, added.text
    body = {"message": "Quelle grille ?", "knowledge_base_ids": [str(world.rh.id)]}
    asked = bob.post("/api/agents/rag/invoke", json=body)
    assert asked.status_code == 200, asked.text
    thread_id, message_id = asked.json()["thread_id"], asked.json()["rag"]["message_id"]
    path = f"/api/conversations/{thread_id}/messages/{message_id}/citations/1"
    assert bob.get(path).json()["status"] == "available"
    removed = world.client_as(world.alice, world.acme).delete(f"{rh}/members/{world.bob.id}")
    assert removed.status_code == 204, removed.text
    return path


@pytest.mark.parametrize("what", ADMIN_READS)
def test_admin_non_member_cannot_read(kb_world: World, what: str) -> None:
    """AC-15 (FR-13): Bob, Admin of Acme, not a member of « RH » (which holds an indexed document
    with a recognizable name and text, and its original; a RAG run on it could go through), tries
    to list its documents, to see their statuses (the counts the view polls), to search it, to
    start a RAG conversation on it, to open again the citation of « RH » in one of his answers
    (given while he was a reader, before Alice took him out: decision (a) of 2026-12-09), to
    download the original: the explicit refusal « you are not a member of this base », audited
    `knowledge_base.access_denied` (Bob, « RH », `kb:read`); no model is built or called, no
    question embedded (beyond the old answer's), nothing of « RH » in the answer."""
    world = kb_world
    document = rh_document(world)
    models, embedder = FakeModels(by_model={CLAUDE: [citing(document)]}), SpyEmbedder()
    bob = world.client_as(world.bob, world.acme, models=models, embedder=embedder)
    citation = old_citation_of_rh(world, bob) if what == "citation" else None
    calls, built, queries = list(models.calls), list(models.built), list(embedder.queries)
    before = world.audit(world.acme)
    rh, ids = f"/api/knowledge-bases/{world.rh.id}", [str(world.rh.id)]

    if what == "documents":
        response = bob.get(f"{rh}/documents")
    elif what == "statuses":
        response = bob.get(f"{rh}/documents", params={"limit": 1})
    elif what == "search":
        response = bob.post(SEARCH, json={"query": RH_PASSAGE, "knowledge_base_ids": ids})
    elif what == "rag":
        body = {"message": RH_PASSAGE, "knowledge_base_ids": ids, "model_id": CLAUDE}
        response = bob.post("/api/agents/rag/invoke", json=body)
    elif citation is not None:
        response = bob.get(citation)
    else:
        response = bob.get(f"{rh}/documents/{document.id}/original")

    assert (response.status_code, response.json()) == (403, NOT_A_MEMBER)
    for secret in (RH_DOCUMENT_NAME, "Quetzalcoatl", "Zorglub", '"RH"', str(document.id)):
        assert secret not in response.text
    assert (models.calls, models.built, embedder.queries) == (calls, built, queries)
    assert calls == ([CLAUDE] if what == "citation" else [])
    assert entries_since(world, world.acme, before) == [
        (
            world.bob.id,
            "knowledge_base.access_denied",
            "denied",
            "knowledge_base",
            str(world.rh.id),
            {"permission": "kb:read"},
        )
    ]


def test_admin_citation_of_deleted_base_is_access_removed(kb_world: World) -> None:
    """Decision (a) of 2026-12-09, its limit: the audited refusal of FR-13 is for a base the
    Admin knows and is not a member of. Once « RH » is deleted, Bob's old citation of it is
    `access_removed` (FR-49), with nothing of the passage, and nothing more is audited."""
    world = kb_world
    document = rh_document(world)
    bob = world.client_as(
        world.bob, world.acme, models=FakeModels(by_model={CLAUDE: [citing(document)]})
    )
    citation = old_citation_of_rh(world, bob)
    deleted = world.client_as(world.alice, world.acme).delete(f"/api/knowledge-bases/{world.rh.id}")
    assert deleted.status_code == 204, deleted.text
    before = world.audit(world.acme)

    response = bob.get(citation)

    assert (response.status_code, response.json()) == (
        200,
        {"status": "access_removed", "citation": None, "preview": None},
    )
    assert world.audit(world.acme) == before
