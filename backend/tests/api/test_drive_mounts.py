"""Drive folders mounted on a knowledge base, through the API (spec 006, phase 7; plan
« Branchements »; FR-10 to FR-14, FR-17, FR-24, FR-26, FR-56).

Fixture `drive_world`: « Contrats » (Acme: Carole owner, Eve and Frank readers; Bob, Admin of Acme,
is not a member), the fake Drive of the spec, nobody connected. The worker runs in the first test
only: elsewhere, what it writes is put in the database by the helpers of the world.
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.ingestion import ooxml_annotations
from app.ingestion.drive_schedule import next_sync_at
from tests.api.test_drive_connection import connect
from tests.factories import KnowledgeBase, Mount, Person, SeededFile, World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.google import FakeGoogle
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle

NOT_FOUND = {
    "code": "drive_folder_not_found",
    "message": "Folder not found or not accessible.",
}


def mounts_path(kb: KnowledgeBase) -> str:
    return f"/api/knowledge-bases/{kb.id}/drive-mounts"


def mount(client: TestClient, kb: KnowledgeBase, folder_id: str) -> httpx.Response:
    response: httpx.Response = client.post(mounts_path(kb), json={"folder_id": folder_id})
    return response


def listed(client: TestClient, kb: KnowledgeBase) -> list[dict[str, Any]]:
    response = client.get(mounts_path(kb))
    assert response.status_code == 200, response.text
    mounts: list[dict[str, Any]] = response.json()["mounts"]
    return mounts


def set_base_role(world: World, kb: KnowledgeBase, person: Person, role: str) -> None:
    world.execute(
        kb.organization_id,
        "UPDATE knowledge_base_members SET role = %s"
        " WHERE organization_id = %s AND knowledge_base_id = %s AND user_id = %s",
        role,
        kb.organization_id,
        kb.id,
        person.id,
    )


def entries(world: World, since: int = 0) -> list[tuple[Any, ...]]:
    """(actor, action, outcome, target type, target id, details) of Acme's audit log."""
    keys = ("actor_user_id", "action", "outcome", "target_type", "target_id", "details")
    return [tuple(e[key] for key in keys) for e in world.audit(world.acme)[since:]]


def logged(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)


def code_of(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


# --- T027: mount and list ---


def test_mount_creates_holder_first_sync_and_audit(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-10 (API part): Carole becomes the holder, the first synchronization is requested and the
    next one scheduled; the log of Acme names the folder by identifiers only."""
    world = drive_world
    folder = world.drive.shared_folder
    fake_drive.rename(folder.id, "ZEBULON-7731 Licenciements")
    world.connect_drive(world.carole)
    carole = world.client_as(world.carole, world.acme)
    caplog.set_level(logging.DEBUG)

    created = mount(carole, world.contrats, folder.id)

    assert created.status_code == 201, created.text
    body = created.json()
    assert body == {
        "id": body["id"],
        "folder_name": "ZEBULON-7731 Licenciements",
        "holder": {"user_id": str(world.carole.id), "name": world.carole.name},
        "status": "syncing",
        "suspension_reason": None,
        "purge_on": None,
        "last_success_at": None,
        "retry_at": None,
        "limit_reached": None,
        "counts": {"indexed": 0, "pending": 0, "error": 0, "ignored": {}},
        "created_at": body["created_at"],
    }
    mount_id = uuid.UUID(body["id"])
    (row,) = world.mounts(world.acme).values()
    settings = Settings.model_fields
    assert row["next_sync_at"] == next_sync_at(
        world.now,
        mount_id,
        hour=settings["drive_sync_hour"].default,
        timezone=settings["drive_sync_timezone"].default,
        spread_minutes=settings["drive_sync_spread_minutes"].default,
    )
    expected = {
        "id": mount_id,
        "knowledge_base_id": world.contrats.id,
        "folder_id": folder.id,
        "drive_id": None,
        "ancestor_ids": [fake_drive.my_drive(world.carole.email).id],
        "holder_user_id": world.carole.id,
        "created_by": world.carole.id,
        "created_at": world.now,
        "state": "active",
        "reconcile_pending": True,
        "sync_requested_at": world.now,
        "last_manual_request_at": None,
    }
    assert {key: row[key] for key in expected} == expected

    assert entries(world) == [
        (
            world.carole.id,
            "drive_mount.created",
            "success",
            "drive_mount",
            str(mount_id),
            {
                "knowledge_base_id": str(world.contrats.id),
                "folder_id": folder.id,
                "holder_id": str(world.carole.id),
            },
        )
    ]
    assert "ZEBULON" not in json.dumps([e["details"] for e in world.audit(world.acme)])
    assert "ZEBULON" not in logged(caplog)
    # Read with Carole's own token, nothing but the folder and its place.
    assert {r.account for r in fake_drive.requests} == {world.carole.email}
    assert {r.operation for r in fake_drive.requests} == {"files.get"}
    assert fake_drive.writes == []

    # The worker: the five files are « pending », then « indexed » (FR-12, sub-folder included).
    world.sync()
    (shown,) = listed(carole, world.contrats)
    assert (shown["status"], shown["counts"]["pending"]) == ("syncing", 5)
    drive = world.drive
    originals = [f.content for f in (drive.framework_contract, drive.old_contract)]
    exports = [
        e for f in (drive.amendment, drive.badges, drive.tariffs) for e in f.exports.values()
    ]
    contents = [*filter(None, originals), *map(ooxml_annotations.strip, exports)]
    answers = {hashlib.sha256(c).hexdigest(): simple_document() for c in contents}
    run_worker_until_idle(world, reader=FakeReader(answers))
    (shown,) = listed(carole, world.contrats)
    assert shown["status"] == "up_to_date"
    assert shown["counts"] == {"indexed": 5, "pending": 0, "error": 0, "ignored": {}}


def test_reader_cannot_mount(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-11: Eve, Reader, connected, is refused and it is logged; Google is asked nothing."""
    world = drive_world
    world.connect_drive(world.eve)
    eve = world.client_as(world.eve, world.acme)

    refused = mount(eve, world.contrats, world.drive.eve_notes.id)

    assert code_of(refused) == (403, "permission_denied")
    assert world.mounts(world.acme) == {}
    assert fake_drive.requests == []
    kb = str(world.contrats.id)
    assert entries(world) == [
        (
            world.eve.id,
            "permission.denied",
            "denied",
            "knowledge_base",
            kb,
            {"permission": "kb:write", "knowledge_base_id": kb},
        )
    ]


def test_editor_without_drive_is_asked_to_connect(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-11: Eve, now an Editor, without a Drive connection, then with one to be renewed."""
    world = drive_world
    set_base_role(world, world.contrats, world.eve, "editor")
    eve = world.client_as(world.eve, world.acme)
    folder_id = world.drive.eve_notes.id

    assert code_of(mount(eve, world.contrats, folder_id)) == (409, "drive_not_connected")
    world.connect_drive(world.eve, status="reconnect_required")
    assert code_of(mount(eve, world.contrats, folder_id)) == (409, "drive_reconnect_required")
    assert fake_drive.requests == []
    assert world.mounts(world.acme) == {}


@pytest.mark.parametrize("case", ["prive", "inexistant", "pas_un_dossier", "corbeille"])
def test_unreachable_folders_get_the_same_answer(
    drive_world: World, fake_drive: FakeDrive, case: str
) -> None:
    """AC-11 (FR-11): exactly one answer, and nothing is created."""
    world = drive_world
    set_base_role(world, world.contrats, world.eve, "editor")
    world.connect_drive(world.eve)
    trashed = fake_drive.add_folder("Vieux", owner=world.eve.email)
    fake_drive.trash(trashed.id)
    folder_id = {
        "prive": world.drive.private_folder.id,
        "inexistant": "1doesNotExist0001",
        "pas_un_dossier": world.drive.framework_contract.id,
        "corbeille": trashed.id,
    }[case]
    eve = world.client_as(world.eve, world.acme)

    refused = mount(eve, world.contrats, folder_id)

    assert (refused.status_code, refused.json()) == (404, NOT_FOUND)
    assert world.mounts(world.acme) == {}
    assert world.audit(world.acme) == []


def test_admin_non_member_and_other_org_cannot_mount(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-12: Bob, Admin, not a member, gets the logged refusal of FR-13 of spec 004; Gina
    (Globex) the answer of a base that does not exist."""
    world = drive_world
    folder_id = world.drive.shared_folder.id
    for person in (world.bob, world.gina):
        world.connect_drive(person)
    bob = world.client_as(world.bob, world.acme)
    assert code_of(mount(bob, world.contrats, folder_id)) == (403, "not_a_knowledge_base_member")
    assert [(e[0], e[1], e[2], e[4]) for e in entries(world)] == [
        (world.bob.id, "knowledge_base.access_denied", "denied", str(world.contrats.id))
    ]

    gina = world.client_as(world.gina, world.globex)
    foreign = mount(gina, world.contrats, folder_id)
    missing = gina.post(
        f"/api/knowledge-bases/{uuid.uuid4()}/drive-mounts", json={"folder_id": folder_id}
    )
    assert code_of(foreign) == (404, "knowledge_base_not_found")
    assert (foreign.status_code, foreign.content) == (missing.status_code, missing.content)
    assert fake_drive.requests == []
    assert world.mounts(world.acme) == {} and world.mounts(world.globex) == {}


def test_mounts_are_listed_to_base_members(drive_world: World) -> None:
    """FR-12, FR-24: every member of the base sees its mounts, the name of the folder and of the
    holder, never the holder's address; nobody else sees any."""
    world = drive_world
    projets = world.kb("Projets", world.acme, members={world.alice: "owner"})
    first = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    world.clock.advance(minutes=1)
    second = world.mount(world.contrats, world.drive.private_folder, world.carole)
    world.mount(projets, world.drive.shared_folder, world.alice)

    for person in (world.carole, world.eve, world.frank):
        answer = world.client_as(person, world.acme).get(mounts_path(world.contrats))
        assert answer.status_code == 200
        body = answer.json()
        assert body["max_mounts"] == 10
        assert [(m["id"], m["folder_name"]) for m in body["mounts"]] == [
            (str(first.id), "Contrats partagés"),
            (str(second.id), "Privé"),
        ]
        assert {m["holder"]["name"] for m in body["mounts"]} == {world.carole.name}
        assert world.carole.email not in answer.text

    bob = world.client_as(world.bob, world.acme)
    assert code_of(bob.get(mounts_path(world.contrats))) == (403, "not_a_knowledge_base_member")
    gina = world.client_as(world.gina, world.globex)
    assert code_of(gina.get(mounts_path(world.contrats))) == (404, "knowledge_base_not_found")


@pytest.mark.parametrize(
    ("failing", "fault"),
    [("folder", "quota_429"), ("folder", "incomplete"), ("ancestor", "server_error")],
)
def test_google_failure_creates_nothing(
    drive_world: World, fake_drive: FakeDrive, failing: str, fault: Any
) -> None:
    """Google gives no usable answer, on the folder or on one of its ancestors: 503, nothing
    created (an overlap that cannot be checked is never assumed absent)."""
    world = drive_world
    world.connect_drive(world.carole)
    target = world.drive.archives if failing == "folder" else world.drive.shared_folder
    fake_drive.fail(fault, file_id=target.id)
    carole = world.client_as(world.carole, world.acme)

    refused = mount(carole, world.contrats, world.drive.archives.id)
    assert code_of(refused) == (503, "drive_unreachable")
    assert world.mounts(world.acme) == {}


def test_mount_needs_drive_to_be_configured(drive_world: World) -> None:
    world = drive_world
    world.connect_drive(world.carole)
    unconfigured = {"drive_token_encryption_key": None}
    carole = world.client_as(world.carole, world.acme, settings=unconfigured)
    refused = mount(carole, world.contrats, world.drive.shared_folder.id)
    assert code_of(refused) == (503, "drive_unavailable")


def test_unusable_folder_names_are_stored_safely(drive_world: World, fake_drive: FakeDrive) -> None:
    """A name is data of Drive: a NUL character, which PostgreSQL refuses, and a length beyond
    the column's never make an internal error."""
    world = drive_world
    world.connect_drive(world.carole)
    folder = fake_drive.add_folder("A\x00B" + "c" * 300, owner=world.carole.email)
    carole = world.client_as(world.carole, world.acme)
    created = mount(carole, world.contrats, folder.id)
    assert created.status_code == 201, created.text
    assert created.json()["folder_name"] == "AB" + "c" * 253


def while_google_answers(
    monkeypatch: pytest.MonkeyPatch, fake_drive: FakeDrive, act: Callable[[], None]
) -> None:
    """Run `act` once, while Google answers the first request on Drive (call it BEFORE the
    applications of the test are built: they read the handler then)."""
    answer = fake_drive.handler
    pending = [act]

    def handler(request: httpx.Request) -> httpx.Response:
        if pending and "/drive/v3/" in request.url.path:
            pending.pop()()
        return answer(request)

    monkeypatch.setattr(fake_drive, "handler", handler)


@pytest.mark.parametrize("case", ["droit", "base", "connexion", "a_renouveler", "recouvrement"])
def test_everything_is_checked_again_after_google(
    drive_world: World, fake_drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Nothing is locked while Google answers: what allowed the mount is checked again before it
    is written (permission, base, connection, overlap)."""
    world = drive_world
    folder = world.drive.shared_folder
    world.connect_drive(world.carole)

    def change() -> None:
        if case == "droit":
            set_base_role(world, world.contrats, world.carole, "reader")
        elif case == "base":
            world.execute(
                world.acme, "DELETE FROM knowledge_bases WHERE id = %s", world.contrats.id
            )
        elif case == "connexion":
            world.forget_drive(world.carole)
        elif case == "a_renouveler":
            world.connect_drive(world.carole, status="reconnect_required")
        else:
            world.mount(world.contrats, folder, world.carole)

    while_google_answers(monkeypatch, fake_drive, change)
    carole = world.client_as(world.carole, world.acme)

    expected = {
        "droit": (403, "permission_denied"),
        "base": (404, "knowledge_base_not_found"),
        "connexion": (409, "drive_not_connected"),
        "a_renouveler": (409, "drive_reconnect_required"),
        "recouvrement": (409, "drive_mount_overlap"),
    }[case]
    assert code_of(mount(carole, world.contrats, folder.id)) == expected
    assert len(world.mounts(world.acme)) == (1 if case == "recouvrement" else 0)


def test_no_connection_is_held_while_drive_answers(
    drive_world: World, fake_drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = drive_world
    world.connect_drive(world.carole)
    clients: list[TestClient] = []
    held: list[int] = []
    answer = fake_drive.handler

    def probe(request: httpx.Request) -> httpx.Response:
        held.append(clients[0].app.state.engine.pool.checkedout())  # type: ignore[attr-defined]
        return answer(request)

    monkeypatch.setattr(fake_drive, "handler", probe)
    clients.append(world.client_as(world.carole, world.acme))
    assert mount(clients[0], world.contrats, world.drive.archives.id).status_code == 201
    assert len(held) > 2 and set(held) == {0}


# --- T028: overlap, roots, limit, shared drives, « Computers » ---


@pytest.mark.parametrize(
    "case",
    ["meme_dossier", "sous_dossier", "dossier_parent", "racine_mon_drive", "racine_drive_partage"],
)
def test_overlap_and_roots_are_refused(
    drive_world: World, fake_drive: FakeDrive, case: str
) -> None:
    """AC-13 (FR-13, FR-33), before the first synchronization: nothing is known yet of the content
    of the folder already mounted."""
    world = drive_world
    world.connect_drive(world.carole)
    shared = world.drive.shared_folder
    team = fake_drive.add_shared_drive("Équipe", members={world.carole.email: "organizer"})
    already, asked = {
        "meme_dossier": (shared.id, shared.id),
        "sous_dossier": (shared.id, world.drive.archives.id),
        "dossier_parent": (world.drive.archives.id, shared.id),
        "racine_mon_drive": (None, fake_drive.my_drive(world.carole.email).id),
        "racine_drive_partage": (None, team.id),
    }[case]
    carole = world.client_as(world.carole, world.acme)
    if already is not None:
        assert mount(carole, world.contrats, already).status_code == 201
    before = world.mounts(world.acme)

    root = case.startswith("racine")
    expected = (422, "drive_root_not_allowed") if root else (409, "drive_mount_overlap")
    assert code_of(mount(carole, world.contrats, asked)) == expected
    assert world.mounts(world.acme) == before


@pytest.mark.parametrize("where", ["dossier", "cree_depuis"])
def test_followed_folder_is_an_overlap_for_someone_who_cannot_see_above_it(
    drive_world: World, fake_drive: FakeDrive, where: str
) -> None:
    """Eve can open « Archives » (shared with her) but none of its parents: the mirror of the
    folder already mounted by Carole tells the overlap, for « Archives » and for a folder created
    in it since the last synchronization."""
    world = drive_world
    set_base_role(world, world.contrats, world.eve, "editor")
    archives = world.drive.archives
    fake_drive.share(archives.id, user=world.eve.email)
    recent = fake_drive.add_folder("2026", parent=archives.id)
    unrelated = fake_drive.add_folder("Autre", owner=world.carole.email)
    mounted = world.mount(world.contrats, unrelated, world.carole)
    world.follow_folder(mounted, archives)
    world.connect_drive(world.eve)
    eve = world.client_as(world.eve, world.acme)

    asked = archives.id if where == "dossier" else recent.id
    assert code_of(mount(eve, world.contrats, asked)) == (409, "drive_mount_overlap")
    assert set(world.mounts(world.acme)) == {mounted.id}


def test_eleventh_mount_is_refused(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-29 (FR-13, FR-30): ten mounts by default, counted in the base."""
    world = drive_world
    world.connect_drive(world.carole)
    projets = world.kb("Projets", world.acme, members={world.carole: "owner"})
    folders = [fake_drive.add_folder(f"Dossier {n}", owner=world.carole.email) for n in range(11)]
    for folder in folders[:10]:
        world.mount(world.contrats, folder, world.carole)
    carole = world.client_as(world.carole, world.acme)

    assert code_of(mount(carole, world.contrats, folders[10].id)) == (409, "drive_mount_limit")
    assert len(world.mounts(world.acme)) == 10
    assert mount(carole, projets, folders[10].id).status_code == 201

    # A value changed by the operator is the one that applies.
    raised = world.client_as(world.carole, world.acme, settings={"drive_max_mounts_per_base": 11})
    assert mount(raised, world.contrats, folders[10].id).status_code == 201


def test_shared_drive_and_computers_folders_can_be_mounted(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-34 (FR-33, precision 11): a folder of a shared drive, and one of « Computers » by its
    pasted identifier."""
    world = drive_world
    world.connect_drive(world.carole)
    team = fake_drive.add_shared_drive("Équipe", members={world.carole.email: "organizer"})
    in_team = fake_drive.add_folder("Procédures", parent=team.id)
    computer = fake_drive.add_computer(world.carole.email, "Portable de Carole")
    carole = world.client_as(world.carole, world.acme)

    for folder in (in_team, computer):
        created = mount(carole, world.contrats, folder.id)
        assert created.status_code == 201, created.text

    rows = {row["folder_id"]: row for row in world.mounts(world.acme).values()}
    assert (rows[in_team.id]["drive_id"], rows[in_team.id]["ancestor_ids"]) == (team.id, [team.id])
    assert (rows[computer.id]["drive_id"], rows[computer.id]["ancestor_ids"]) == (None, [])


def test_same_folder_on_two_bases_is_independent(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-13: each mount of the same folder has its own documents and follows Drive by itself;
    unmounting one leaves those of the other."""
    world, drive = drive_world, drive_world.drive
    projets = world.kb("Projets", world.acme, members={world.carole: "owner"})
    world.connect_drive(world.carole)
    mounted = [
        world.mount(kb, drive.shared_folder, world.carole) for kb in (world.contrats, projets)
    ]
    world.sync()
    world.clock.advance(days=1)
    world.renew_sessions()
    fake_drive.trash(drive.tariffs.id)
    world.sync()

    rows = world.query(world.acme, "SELECT id, knowledge_base_id FROM documents")
    per_base = [
        {r["id"] for r in rows if r["knowledge_base_id"] == m.knowledge_base.id} for m in mounted
    ]
    assert [len(ids) for ids in per_base] == [4, 4]
    assert not per_base[0] & per_base[1]

    carole = world.client_as(world.carole, world.acme)
    assert carole.delete(mount_path(mounted[0])).status_code == 204
    left = {r["id"] for r in world.query(world.acme, "SELECT id FROM documents")}
    assert left == per_base[1]


def test_base_deletion_removes_mounts_and_stops_syncs(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-15 (FR-14): the base is deleted, its mounts and their documents with it; the next day, the
    worker asks Google for nothing."""
    world = drive_world
    world.connect_drive(world.carole)
    mounted = world.mount(world.contrats, world.drive.private_folder, world.carole)
    fake_drive.add_file("a.pdf", parent=world.drive.private_folder.id, content=files.pdf(1))
    world.sync()
    assert len(world.query(world.acme, "SELECT id FROM documents")) == 1
    carole = world.client_as(world.carole, world.acme)

    deleted = carole.delete(f"/api/knowledge-bases/{world.contrats.id}")

    assert deleted.status_code == 204, deleted.text
    assert mounted.id not in world.mounts(world.acme)
    for table in ("drive_items", "documents", "ingestion_jobs"):
        assert world.worker_query(world.acme, f"SELECT 1 FROM {table}") == [], table
    fake_drive.clear_requests()
    world.clock.advance(days=1)
    assert world.sync() == 0
    assert fake_drive.requests == []


def test_same_folder_can_be_mounted_on_another_base(drive_world: World) -> None:
    """AC-13 (FR-13): one base's mounts never limit another's."""
    world = drive_world
    world.connect_drive(world.carole)
    projets = world.kb("Projets", world.acme, members={world.carole: "owner"})
    carole = world.client_as(world.carole, world.acme)
    for kb in (world.contrats, projets):
        assert mount(carole, kb, world.drive.shared_folder.id).status_code == 201
    assert mount(carole, projets, world.drive.archives.id).status_code == 409
    assert len(listed(carole, world.contrats)) == len(listed(carole, projets)) == 1


def test_ancestors_are_read_up_to_the_depth_limit(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """Plan « Brancher »: at most `DRIVE_MAX_FOLDER_DEPTH` + 1 ancestors asked of Google."""
    world = drive_world
    world.connect_drive(world.carole)
    chain = [fake_drive.add_folder("0", owner=world.carole.email)]
    for n in range(1, 6):
        chain.append(fake_drive.add_folder(str(n), parent=chain[-1].id))
    carole = world.client_as(world.carole, world.acme, settings={"drive_max_folder_depth": 2})

    assert mount(carole, world.contrats, chain[5].id).status_code == 201
    (row,) = world.mounts(world.acme).values()
    assert row["ancestor_ids"] == [chain[4].id, chain[3].id, chain[2].id]
    assert [fake_drive.requests_for(c.id) for c in chain[:2]] == [[], []]


# --- T029: status, counters, unmounting ---

SYNCED: dict[str, Any] = {"sync_requested_at": None, "reconcile_pending": False}


def suspended(world: World, reason: str, purge_at: datetime | None = None) -> dict[str, Any]:
    """The columns of a suspended mount."""
    return SYNCED | {
        "state": "suspended",
        "suspension_reason": reason,
        "suspended_at": world.now,
        "purge_at": purge_at or world.now + timedelta(days=30),
    }


def seed_every_kind(world: World, mounted: Mount, *, waiting: bool) -> None:
    """Two indexed files, one in error, three ignored; with `waiting`, one pending and one being
    processed."""
    files = [
        SeededFile("a.pdf"),
        SeededFile("b.pdf"),
        SeededFile("c.pdf", "error", "no_text"),
        SeededFile("d.zip", "ignored", "unsupported_format"),
        SeededFile("e.zip", "ignored", "unsupported_format"),
        SeededFile("f.pdf", "ignored", "file_too_large"),
    ]
    if waiting:
        files += [SeededFile("g.pdf", "pending"), SeededFile("h.pdf", "processing")]
    world.seed_drive_documents(mounted, *files)


@pytest.mark.parametrize("case", ["en_cours", "a_jour", "retarde", "suspendu"])
def test_mount_status_and_counters(drive_world: World, case: str) -> None:
    """AC-25 (FR-24): Eve, Reader, sees the status, the last success and the counters."""
    world = drive_world
    last_success = world.now - timedelta(hours=3)
    retry_at = world.now + timedelta(minutes=5)
    columns: dict[str, Any] = {
        "en_cours": {"sync_requested_at": world.now},
        "a_jour": SYNCED | {"limit_reached": "files"},
        "retarde": SYNCED | {"delayed_until": retry_at, "delay_count": 1},
        # 23:30 UTC on January 15th is already the 16th in Paris.
        "suspendu": suspended(
            world, "holder_lost_folder_access", datetime(2027, 1, 15, 23, 30, tzinfo=UTC)
        ),
    }[case]
    mounted = world.mount(
        world.contrats,
        world.drive.shared_folder,
        world.carole,
        last_success_at=last_success,
        **columns,
    )
    waiting = case in ("en_cours", "suspendu")
    seed_every_kind(world, mounted, waiting=waiting)
    # Another mount of the base, whose files are not counted here.
    other = world.mount(world.contrats, world.drive.private_folder, world.carole)
    world.seed_drive_documents(other, SeededFile("z.pdf", "pending"))

    mounts = listed(world.client_as(world.eve, world.acme), world.contrats)
    (shown,) = (m for m in mounts if m["id"] == str(mounted.id))

    assert shown["counts"] == {
        "indexed": 2,
        "pending": 2 if waiting else 0,
        "error": 1,
        "ignored": {"unsupported_format": 2, "file_too_large": 1},
    }
    assert datetime.fromisoformat(shown["last_success_at"]) == last_success
    assert shown["limit_reached"] == ("files" if case == "a_jour" else None)
    expected = {
        "en_cours": ("syncing", None, None),
        "a_jour": ("up_to_date", None, None),
        "retarde": ("delayed", None, None),
        "suspendu": ("suspended", "holder_lost_folder_access", "2027-01-16"),
    }[case]
    assert (shown["status"], shown["suspension_reason"], shown["purge_on"]) == expected
    if case == "retarde":
        assert datetime.fromisoformat(shown["retry_at"]) == retry_at
    else:
        assert shown["retry_at"] is None


@pytest.mark.parametrize(
    "case",
    ["bail_tenu", "bail_expire", "contenu_en_attente", "nouvelle_version", "retard_passe"],
)
def test_syncing_tells_any_work_under_way(drive_world: World, case: str) -> None:
    """Plan « Statut »: a lease held, or a content still to be read, is « syncing »; an expired
    lease or a delay that is over is not."""
    world = drive_world
    lease = {"sync_lease_token": uuid.uuid4()}
    columns = {
        "bail_tenu": lease | {"sync_lease_expires_at": world.now + timedelta(seconds=1)},
        "bail_expire": lease | {"sync_lease_expires_at": world.now},
        "retard_passe": {"delayed_until": world.now, "delay_count": 1},
    }.get(case, {})
    mounted = world.mount(
        world.contrats, world.drive.shared_folder, world.carole, **(SYNCED | columns)
    )
    if case == "contenu_en_attente":
        world.seed_drive_documents(mounted, SeededFile("a.pdf", "pending"))
    elif case == "nouvelle_version":
        world.seed_drive_documents(mounted, SeededFile("a.pdf", stale=True))
    syncing = case in ("bail_tenu", "contenu_en_attente", "nouvelle_version")

    (shown,) = listed(world.client_as(world.frank, world.acme), world.contrats)
    assert shown["status"] == ("syncing" if syncing else "up_to_date")


@pytest.mark.parametrize("case", ["demande", "contenu_en_attente", "nouvelle_version", "bail_tenu"])
def test_delayed_shows_before_requested_or_pending(drive_world: World, case: str) -> None:
    """FR-28, AC-26 (decision of 2026-12-17): while Google is out of reach, a synchronization still
    requested or a content still to be read shows « delayed » and when it is tried again; only a
    synchronization under way comes first."""
    world = drive_world
    retry_at = world.now + timedelta(minutes=5)
    columns: dict[str, Any] = SYNCED | {"delayed_until": retry_at, "delay_count": 1}
    if case == "demande":
        columns |= {"sync_requested_at": world.now}
    elif case == "bail_tenu":
        columns |= {
            "sync_lease_token": uuid.uuid4(),
            "sync_lease_expires_at": world.now + timedelta(seconds=1),
        }
    mounted = world.mount(world.contrats, world.drive.shared_folder, world.carole, **columns)
    if case == "contenu_en_attente":
        world.seed_drive_documents(mounted, SeededFile("a.pdf", "pending"))
    elif case == "nouvelle_version":
        world.seed_drive_documents(mounted, SeededFile("a.pdf", stale=True))

    (shown,) = listed(world.client_as(world.eve, world.acme), world.contrats)

    if case == "bail_tenu":
        assert (shown["status"], shown["retry_at"]) == ("syncing", None)
    else:
        assert shown["status"] == "delayed"
        assert datetime.fromisoformat(shown["retry_at"]) == retry_at


def mount_path(mounted: Mount) -> str:
    return f"{mounts_path(mounted.knowledge_base)}/{mounted.id}"


def test_reader_cannot_unmount(drive_world: World) -> None:
    """AC-14: Eve, Reader, is refused and it is logged; nothing is deleted."""
    world = drive_world
    mounted = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    eve = world.client_as(world.eve, world.acme)

    assert code_of(eve.delete(mount_path(mounted))) == (403, "permission_denied")
    assert set(world.mounts(world.acme)) == {mounted.id}
    assert [(e[0], e[1], e[2]) for e in entries(world)] == [
        (world.eve.id, "permission.denied", "denied")
    ]


def test_unmount_deletes_documents_really_and_writes_nothing_to_drive(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-14 (FR-14, FR-56): an Editor who is not the holder unmounts: no document, passage,
    vector, job nor item is left, the search finds nothing, Drive is asked nothing, and the log
    names nothing. The uploaded document and the other mount stay."""
    world = drive_world
    world.kb("Projets", world.acme, members={world.carole: "owner"})
    set_base_role(world, world.contrats, world.eve, "editor")
    mounted = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    seeded = world.seed_drive_documents(
        mounted,
        SeededFile("ZEBULON-7731.pdf", blocks=("Le zébulon est résilié en mars.",)),
        SeededFile("ZEBULON-7732.pdf", "pending"),
        SeededFile("ZEBULON-7733.zip", "ignored", "unsupported_format"),
    )
    other = world.mount(world.contrats, world.drive.private_folder, world.carole)
    (kept,) = world.seed_drive_documents(other, SeededFile("gardé.pdf", blocks=("Texte gardé.",)))
    uploaded = world.indexed_document(world.contrats, ["Document déposé."])
    caplog.set_level(logging.DEBUG)

    def found_by_carole() -> set[str]:
        answer = world.client_as(world.carole, world.acme).post(
            "/api/knowledge-bases/search",
            json={
                "query": "Le zébulon est résilié en mars.",
                "knowledge_base_ids": [str(world.contrats.id)],
            },
        )
        assert answer.status_code == 200, answer.text
        return {hit["document_id"] for hit in answer.json()["hits"]}

    # Indexed before (the direct search gives Drive passages from T050 on, after a live check).
    chunks = world.worker_query(world.acme, "SELECT DISTINCT document_id FROM chunks")
    assert seeded[0].document_id in {row["document_id"] for row in chunks}
    before = len(world.audit(world.acme))
    eve = world.client_as(world.eve, world.acme)

    assert eve.delete(mount_path(mounted)).status_code == 204

    assert set(world.mounts(world.acme)) == {other.id}
    documents = {row["id"] for row in world.worker_query(world.acme, "SELECT id FROM documents")}
    assert documents == {kept.document_id, uploaded.id}
    for table, column, expected in (
        ("chunks", "document_id", documents),
        ("ingestion_jobs", "document_id", set()),
        ("drive_items", "id", {kept.item_id}),
    ):
        rows = world.worker_query(world.acme, f"SELECT {column} FROM {table}")
        assert {row[column] for row in rows} == expected, table
    assert str(seeded[0].document_id) not in found_by_carole()
    assert fake_drive.requests == []

    kb = str(world.contrats.id)
    written = [e for e in entries(world, before) if e[1] != "knowledge_base.search"]
    assert written[0] == (
        world.eve.id,
        "drive_mount.deleted",
        "success",
        "drive_mount",
        str(mounted.id),
        {"knowledge_base_id": kb, "document_count": 2},
    )
    assert sorted(written[1:], key=lambda e: e[5]["document_id"]) == [
        (
            world.eve.id,
            "drive_document.deleted",
            "success",
            "drive_mount",
            str(mounted.id),
            {"document_id": document, "mount_id": str(mounted.id), "reason": "unmounted"},
        )
        for document in sorted(str(s.document_id) for s in seeded[:2])
    ]
    assert "ZEBULON" not in json.dumps([e["details"] for e in world.audit(world.acme)])
    assert "ZEBULON" not in logged(caplog)


def test_unknown_mounts_get_the_same_answer(drive_world: World) -> None:
    """A mount that does not exist, of another base, or of another organization."""
    world = drive_world
    projets = world.kb("Projets", world.acme, members={world.alice: "owner"})
    elsewhere = world.mount(projets, world.drive.shared_folder, world.alice)
    abroad = world.mount(world.ventes, world.drive.shared_folder, world.gina)
    carole = world.client_as(world.carole, world.acme)
    answers = [
        carole.delete(f"{mounts_path(world.contrats)}/{mount_id}")
        for mount_id in (uuid.uuid4(), elsewhere.id, abroad.id)
    ]
    assert {(a.status_code, a.content) for a in answers} == {
        (answers[0].status_code, answers[0].content)
    }
    assert code_of(answers[0]) == (404, "drive_mount_not_found")
    assert set(world.mounts(world.acme)) == {elsewhere.id}
    assert set(world.mounts(world.globex)) == {abroad.id}


# --- T030: « synchronize now », taking over a suspended mount ---


def test_manual_resync_rules(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-24 (FR-26): at most one synchronization waiting, 15 minutes between two requests; a
    Reader never, a suspended mount never."""
    world = drive_world
    start = world.now
    mounted = world.mount(world.contrats, world.drive.shared_folder, world.carole, **SYNCED)
    path = f"{mount_path(mounted)}/sync"
    carole = world.client_as(world.carole, world.acme)

    def ask() -> tuple[int, dict[str, Any]]:
        response = carole.post(path)
        return response.status_code, response.json()

    def row() -> dict[str, Any]:
        return world.mounts(world.acme)[mounted.id]

    assert code_of(world.client_as(world.eve, world.acme).post(path)) == (
        403,
        "permission_denied",
    )
    assert row()["sync_requested_at"] is None

    before = len(world.audit(world.acme))
    assert ask() == (202, {"status": "requested"})
    assert (row()["sync_requested_at"], row()["last_manual_request_at"]) == (start, start)
    requested = (
        world.carole.id,
        "drive_mount.sync_requested",
        "success",
        "drive_mount",
        str(mounted.id),
        {"knowledge_base_id": str(world.contrats.id)},
    )
    assert entries(world, before) == [requested]

    # One waits already: said before the delay, and nothing is created.
    world.clock.advance(minutes=20)
    assert ask() == (202, {"status": "already_pending"})
    assert row()["sync_requested_at"] == start
    assert entries(world, before) == [requested]

    def synchronized(**columns: Any) -> None:
        values = SYNCED | {"last_manual_request_at": start} | columns
        world.execute(
            world.acme,
            f"UPDATE drive_mounts SET {', '.join(f'{c} = %s' for c in values)} WHERE id = %s",
            *values.values(),
            mounted.id,
        )

    world.clock.advance(minutes=-20)
    synchronized()
    world.clock.advance(minutes=14, seconds=59)
    status, body = ask()
    assert (status, body["code"], body["retry_after_seconds"]) == (429, "drive_sync_too_soon", 1)
    assert row()["sync_requested_at"] is None
    assert entries(world, before) == [requested]
    world.clock.advance(seconds=1)
    assert ask() == (202, {"status": "requested"})
    assert row()["last_manual_request_at"] == start + timedelta(minutes=15)
    assert entries(world, before) == [requested, requested]

    # Under way (its lease is held), or due at its daily hour: nothing more to ask for.
    lease = {"sync_lease_token": uuid.uuid4()}
    for columns in (
        lease | {"sync_lease_expires_at": world.now + timedelta(minutes=1)},
        {"next_sync_at": world.now},
    ):
        synchronized(**columns)
        assert ask() == (202, {"status": "already_pending"})
        assert row()["sync_requested_at"] is None
        world.execute(
            world.acme,
            "UPDATE drive_mounts SET sync_lease_token = NULL, sync_lease_expires_at = NULL"
            " WHERE id = %s",
            mounted.id,
        )

    # Suspended: told first, whatever waits.
    synchronized(**suspended(world, "holder_not_editor") | {"sync_requested_at": world.now})
    status, body = ask()
    assert (status, body["code"], body["reason"]) == (
        409,
        "drive_mount_suspended",
        "holder_not_editor",
    )
    assert entries(world, before) == [requested, requested]
    assert fake_drive.requests == []


TAKEOVER_REFUSALS = {
    "non_suspendu": (409, "drive_mount_not_suspended"),
    "non_connecte": (409, "drive_not_connected"),
    "a_renouveler": (409, "drive_reconnect_required"),
    "dossier_inaccessible": (404, "drive_folder_not_found"),
    "lectrice": (403, "permission_denied"),
}


@pytest.mark.parametrize("case", [*TAKEOVER_REFUSALS, "accepte"])
def test_takeover_rules(drive_world: World, fake_drive: FakeDrive, case: str) -> None:
    """AC-18 (FR-17, API part): an Editor who can open the folder with their own Drive becomes
    the holder of a suspended mount; the mount is reconciled with their token, its documents
    are kept."""
    world = drive_world
    set_base_role(world, world.contrats, world.eve, "reader" if case == "lectrice" else "editor")
    if case != "non_connecte":
        status = "reconnect_required" if case == "a_renouveler" else "connected"
        world.connect_drive(world.eve, status=status)
    folder = (
        world.drive.private_folder if case == "dossier_inaccessible" else world.drive.shared_folder
    )
    fake_drive.share(world.drive.shared_folder.id, user=world.eve.email)
    state = SYNCED if case == "non_suspendu" else suspended(world, "holder_connection_unusable")
    columns = state | {
        "page_token": "carole-page",
        "delayed_until": world.now + timedelta(hours=1),
        "delay_count": 3,
        "last_success_at": world.now,
    }
    mounted = world.mount(world.contrats, folder, world.carole, **columns)
    world.seed_drive_documents(mounted, SeededFile("a.pdf"))
    before = world.mounts(world.acme)[mounted.id]
    eve = world.client_as(world.eve, world.acme)

    answer = eve.post(f"{mount_path(mounted)}/takeover")

    after = world.mounts(world.acme)[mounted.id]
    if case != "accepte":
        assert code_of(answer) == TAKEOVER_REFUSALS[case]
        assert after == before
        assert [e[1] for e in entries(world)] == (
            ["permission.denied"] if case == "lectrice" else []
        )
        return
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["holder"] == {"user_id": str(world.eve.id), "name": world.eve.name}
    assert (body["status"], body["suspension_reason"], body["purge_on"]) == ("syncing", None, None)
    assert body["counts"]["indexed"] == 1
    assert after == before | {
        "holder_user_id": world.eve.id,
        "state": "active",
        "suspension_reason": None,
        "suspended_at": None,
        "purge_at": None,
        "page_token": None,
        "reconcile_pending": True,
        "sync_requested_at": world.now,
        "delayed_until": None,
        "delay_count": 0,
    }
    assert entries(world) == [
        (
            world.eve.id,
            "drive_mount.taken_over",
            "success",
            "drive_mount",
            str(mounted.id),
            {
                "knowledge_base_id": str(world.contrats.id),
                "previous_holder_id": str(world.carole.id),
                "holder_id": str(world.eve.id),
            },
        )
    ]
    assert {r.account for r in fake_drive.requests} == {world.eve.email}


@pytest.mark.parametrize("case", ["droit", "connexion", "deja_repris", "debranche"])
def test_takeover_is_checked_again_after_google(
    drive_world: World, fake_drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """What changed while Google answered is seen before the mount changes hands."""
    world = drive_world
    set_base_role(world, world.contrats, world.eve, "editor")
    world.connect_drive(world.eve)
    fake_drive.share(world.drive.shared_folder.id, user=world.eve.email)
    mounted = world.mount(
        world.contrats,
        world.drive.shared_folder,
        world.carole,
        **suspended(world, "holder_connection_unusable"),
    )

    def act() -> None:
        if case == "droit":
            set_base_role(world, world.contrats, world.eve, "reader")
        elif case == "connexion":
            world.forget_drive(world.eve)
        elif case == "debranche":
            world.execute(world.acme, "DELETE FROM drive_mounts WHERE id = %s", mounted.id)
        else:
            world.execute(
                world.acme,
                "UPDATE drive_mounts SET state = 'active', suspension_reason = NULL,"
                " suspended_at = NULL, purge_at = NULL WHERE id = %s",
                mounted.id,
            )

    while_google_answers(monkeypatch, fake_drive, act)
    eve = world.client_as(world.eve, world.acme)
    answer = eve.post(f"{mount_path(mounted)}/takeover")

    assert (
        code_of(answer)
        == {
            "droit": (403, "permission_denied"),
            "connexion": (409, "drive_not_connected"),
            "deja_repris": (409, "drive_mount_not_suspended"),
            "debranche": (404, "drive_mount_not_found"),
        }[case]
    )
    holders = {row["holder_user_id"] for row in world.mounts(world.acme).values()}
    assert holders == (set() if case == "debranche" else {world.carole.id})


def test_sync_and_takeover_of_unknown_mounts(drive_world: World) -> None:
    """The mount of another organization answers like one that does not exist."""
    world = drive_world
    world.connect_drive(world.carole)
    abroad = world.mount(world.ventes, world.drive.shared_folder, world.gina)
    carole = world.client_as(world.carole, world.acme)
    for action in ("sync", "takeover"):
        for mount_id in (uuid.uuid4(), abroad.id):
            answer = carole.post(f"{mounts_path(world.contrats)}/{mount_id}/{action}")
            assert code_of(answer) == (404, "drive_mount_not_found")


# --- T031: what the API does to the holder suspends their mounts at once ---


API_EVENTS = {
    "deconnexion": "holder_connection_unusable",
    "retrogradee_lectrice": "holder_not_editor",
    "retiree_de_la_base": "holder_not_editor",
    "retiree_de_l_organisation": "holder_left_organization",
    "devenue_invitee": "holder_left_organization",
    "depart": "holder_left_organization",
}


@pytest.mark.parametrize("event", API_EVENTS)
def test_api_events_suspend_mounts_immediately(drive_world: World, event: str) -> None:
    """AC-18 (FR-17, causes due to the API): in the same request, the mounts Eve holds are
    suspended with the closed reason and their deletion is planned in 30 days; the members see
    the reason, never Eve's address nor the state of her connection."""
    world = drive_world
    eve, contrats = world.eve, world.contrats
    projets = world.kb("Projets", world.acme, members={eve: "owner", world.alice: "owner"})
    set_base_role(world, contrats, eve, "editor")
    world.connect_drive(eve)
    lease = {
        "sync_lease_token": uuid.uuid4(),
        "sync_lease_expires_at": world.now + timedelta(minutes=5),
    }
    mounted = world.mount(contrats, world.drive.eve_notes, eve, **(SYNCED | lease))
    elsewhere = world.mount(projets, world.drive.eve_notes, eve, **SYNCED)
    # Already suspended: the first reason and the first date stay.
    earlier = suspended(world, "holder_lost_folder_access", world.now + timedelta(days=2))
    already = world.mount(contrats, world.drive.archives, eve, **earlier)
    carole_s = world.mount(contrats, world.drive.shared_folder, world.carole, **SYNCED)
    before = world.mounts(world.acme)
    member, base_member = (
        f"/api/organization/members/{eve.id}",
        f"/api/knowledge-bases/{contrats.id}/members/{eve.id}",
    )
    actor, method, path, body = {
        "deconnexion": (eve, "DELETE", "/api/drive/connection", None),
        "retrogradee_lectrice": (world.carole, "PUT", base_member, {"role": "reader"}),
        "retiree_de_la_base": (world.carole, "DELETE", base_member, None),
        "retiree_de_l_organisation": (world.alice, "DELETE", member, None),
        "devenue_invitee": (world.alice, "PATCH", member, {"role": "guest"}),
        "depart": (eve, "POST", "/api/organization/leave", None),
    }[event]

    done = world.client_as(actor, world.acme).request(method, path, json=body)
    assert done.status_code in (200, 204), done.text

    reason = API_EVENTS[event]
    suspension = {
        "state": "suspended",
        "suspension_reason": reason,
        "suspended_at": world.now,
        "purge_at": world.now + timedelta(days=30),
        "sync_lease_token": None,
        "sync_lease_expires_at": None,
    }
    on_this_base_only = reason == "holder_not_editor"
    after = world.mounts(world.acme)
    assert after[mounted.id] == before[mounted.id] | suspension
    assert after[elsewhere.id] == before[elsewhere.id] | ({} if on_this_base_only else suspension)
    assert after[already.id] == before[already.id]
    assert after[carole_s.id] == before[carole_s.id]

    touched = [mounted] if on_this_base_only else sorted([mounted, elsewhere], key=lambda m: m.id)
    written = [e for e in entries(world) if e[1] == "drive_mount.suspended"]
    assert written == [
        (
            actor.id,
            "drive_mount.suspended",
            "success",
            "drive_mount",
            str(m.id),
            {
                "knowledge_base_id": str(m.knowledge_base.id),
                "holder_id": str(eve.id),
                "reason": reason,
            },
        )
        for m in touched
    ]

    answer = world.client_as(world.frank, world.acme).get(mounts_path(contrats))
    (shown,) = (m for m in answer.json()["mounts"] if m["id"] == str(mounted.id))
    purge_on = (world.now + timedelta(days=30)).date().isoformat()
    assert (shown["status"], shown["suspension_reason"], shown["purge_on"]) == (
        "suspended",
        reason,
        purge_on,
    )
    assert shown["holder"] == {"user_id": str(eve.id), "name": eve.name}
    assert eve.email not in answer.text
    assert "connected" not in answer.text and "reconnect" not in answer.text


def test_a_role_that_still_writes_suspends_nothing(drive_world: World) -> None:
    """Eve, Editor, becomes an Owner of the base; Frank, a Reader, is removed: nothing stops."""
    world = drive_world
    set_base_role(world, world.contrats, world.eve, "editor")
    mounted = world.mount(world.contrats, world.drive.eve_notes, world.eve, **SYNCED)
    carole = world.client_as(world.carole, world.acme)
    members = f"/api/knowledge-bases/{world.contrats.id}/members"
    assert carole.put(f"{members}/{world.eve.id}", json={"role": "owner"}).status_code == 200
    assert carole.delete(f"{members}/{world.frank.id}").status_code == 204
    assert world.mounts(world.acme)[mounted.id]["state"] == "active"


def test_leaving_without_any_base_suspends_the_mounts(drive_world: World) -> None:
    """A mount outlives its holder's membership of the base: leaving the organization still gives
    the right reason to the one left active by a mistake of the past."""
    world = drive_world
    projets = world.kb("Projets", world.acme, members={world.alice: "owner"})
    mounted = world.mount(projets, world.drive.eve_notes, world.dave, **SYNCED)
    assert (
        world.client_as(world.dave, world.acme).post("/api/organization/leave").status_code == 204
    )
    row = world.mounts(world.acme)[mounted.id]
    assert (row["state"], row["suspension_reason"]) == ("suspended", "holder_left_organization")


def test_renewal_requests_a_sync_of_suspended_mounts(
    drive_world: World, fake_google: FakeGoogle
) -> None:
    """AC-18 (FR-17): Eve renews her connection: her mounts suspended for it, in each of her
    organizations, are to be synchronized at once (the worker resumes them); the others do not
    move."""
    world = drive_world
    world.add_member(world.globex, world.eve, "member")
    world.add_kb_member(world.ventes, world.eve, "editor")
    unusable = suspended(world, "holder_connection_unusable")
    waiting = [
        world.mount(world.contrats, world.drive.eve_notes, world.eve, **unusable),
        world.mount(world.ventes, world.drive.eve_notes, world.eve, **unusable),
    ]
    untouched = [
        world.mount(
            world.contrats,
            world.drive.archives,
            world.eve,
            **suspended(world, "holder_lost_folder_access"),
        ),
        world.mount(world.contrats, world.drive.private_folder, world.eve, **SYNCED),
        world.mount(world.contrats, world.drive.shared_folder, world.carole, **unusable),
    ]
    world.connect_drive(world.eve, status="reconnect_required")
    before = world.mounts(world.acme) | world.mounts(world.globex)
    world.clock.advance(minutes=1)
    eve = world.client_as(world.eve, world.acme)

    assert connect(eve, fake_google, world.google_account(world.eve)) == "connected"

    after = world.mounts(world.acme) | world.mounts(world.globex)
    for mounted in waiting:
        assert after[mounted.id] == before[mounted.id] | {"sync_requested_at": world.now}
    for mounted in untouched:
        assert after[mounted.id] == before[mounted.id]
    assert [e[1] for e in entries(world)] == []
