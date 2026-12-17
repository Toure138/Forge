"""The whole story of a mounted folder, and what the audit log of the organization keeps of it
(spec 006, T056; FR-56, AC-58). `tests/api/test_drive_logs.py` reads every log of the same story.

`drive_story` goes through the API and the real worker, with recognizable names, paths, shares,
texts and questions: none of them may be in a log, only identifiers, numbers and closed reasons.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from app.ingestion.reader import ReadError
from tests.api.test_drive_connection import connect
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.google import FakeGoogle
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle

FOLDER = "Dossier Zorglub"
QUESTION = "Quel est le montant Ornitho ?"
TEXT = "Clause Xylophone du contrat."
SHARED_WITH = "wombat@partenaire.example"
# Compared without case: what comes from Drive, and the question.
SECRETS = ("zorglub", "quetzal", "wombat", "partenaire.example", "ornitho", "xylophone")


@dataclass
class Story:
    mount: str
    documents: dict[str, str]  # name of the file → identifier of its document
    refusals: list[httpx.Response] = field(default_factory=list)
    moments: list[tuple[datetime, int]] = field(default_factory=list)  # (instant, entries before)


def secrets_in(text: str) -> list[str]:
    return [secret for secret in SECRETS if secret in text.lower()]


def drive_story(world: World, fake_drive: FakeDrive, fake_google: FakeGoogle) -> Story:
    """Carole mounts her folder; the worker synchronizes it; files change; people read, and are
    refused; Google fails; the connection is lost; Eve takes the folder over and unmounts it.
    Gina, meanwhile, mounts one in Globex."""
    base = f"/api/knowledge-bases/{world.contrats.id}"
    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'editor' WHERE user_id = %s",
        world.eve.id,
    )
    folder = fake_drive.add_folder(FOLDER, owner=world.carole.email)
    sub = fake_drive.add_folder("Sous-dossier Quetzal", parent=folder.id)
    reader: dict[str, Any] = {}

    def add(name: str, seed: int, answer: Any = None, parent: str = folder.id) -> Any:
        content = files.pdf(seed)
        reader[hashlib.sha256(content).hexdigest()] = answer or simple_document(TEXT)
        return fake_drive.add_file(name, parent=parent, content=content)

    contract = add("Contrat Quetzal.pdf", 1, parent=sub.id)
    doomed = add("Licenciements Quetzal.pdf", 2)
    broken = add("Salaires Quetzal.pdf", 3, ReadError("password_protected"))
    fake_drive.add_file("Archive Quetzal.zip", parent=folder.id, content=b"PK")
    fake_drive.share(contract.id, user=SHARED_WITH)
    story = Story("", {})

    def step(minutes: int = 1) -> None:
        world.clock.advance(minutes=minutes)
        story.moments.append((world.now, len(world.audit(world.acme))))

    def work() -> None:
        run_worker_until_idle(world, reader=FakeReader(reader))

    # Connections, the mount, the first synchronization.
    step()
    carole = world.client_as(world.carole, world.acme)
    eve = world.client_as(world.eve, world.acme, replies=["[NOT_FOUND]"], embedder=world.embedder)
    gina = world.client_as(world.gina, world.globex)
    for client, person in ((carole, world.carole), (eve, world.eve), (gina, world.gina)):
        assert connect(client, fake_google, world.google_account(person)) == "connected"
    created = carole.post(f"{base}/drive-mounts", json={"folder_id": folder.id})
    assert created.status_code == 201, created.text
    story.mount = created.json()["id"]
    theirs = fake_drive.add_folder(f"{FOLDER} Globex", owner=world.gina.email)
    ventes = f"/api/knowledge-bases/{world.ventes.id}/drive-mounts"
    assert gina.post(ventes, json={"folder_id": theirs.id}).status_code == 201
    step()
    work()
    rows = world.query(world.acme, "SELECT id, name FROM documents WHERE drive_item_id IS NOT NULL")
    story.documents = {row["name"]: str(row["id"]) for row in rows}

    # The folder changes: one file more, one modified, one renamed, one in the trash, one shared.
    step(minutes=20)
    add("Avenant Quetzal.pdf", 4)
    changed = files.pdf(5)
    reader[hashlib.sha256(changed).hexdigest()] = simple_document(TEXT)
    fake_drive.set_content(contract.id, changed)
    fake_drive.rename(broken.id, "Paie Quetzal.pdf")
    fake_drive.trash(doomed.id)
    fake_drive.share(folder.id, user=world.eve.email)
    sync = f"{base}/drive-mounts/{story.mount}/sync"
    assert carole.post(sync).status_code == 202
    work()

    # Reading: Eve may, Frank and Bob may not; the refusals.
    step()
    body = {"knowledge_base_ids": [str(world.contrats.id)]}
    asked = eve.post("/api/agents/rag/invoke", json=body | {"message": QUESTION})
    assert asked.status_code == 200, asked.text
    found = eve.post("/api/knowledge-bases/search", json=body | {"query": QUESTION})
    assert found.json()["hits"], found.text
    document = f"{base}/documents/{story.documents[contract.name]}"
    frank = world.client_as(world.frank, world.acme)
    bob = world.client_as(world.bob, world.acme)
    story.refusals += [
        carole.delete(document),  # 409: a Drive document is not deleted from Forge
        carole.post(f"{base}/drive-mounts", json={"folder_id": sub.id}),  # 409: overlap
        carole.post(sync),  # 429: too soon
        frank.get(f"{document}/drive-link"),
        frank.delete(f"{base}/drive-mounts/{story.mount}"),
        bob.post(f"{base}/drive-mounts", json={"folder_id": folder.id}),
        frank.post("/api/agents/rag/invoke", json=body | {"message": QUESTION}),
    ]

    # Google fails, then Carole disconnects: suspended; Eve takes over, then unmounts.
    step(minutes=20)
    assert eve.post(sync).status_code == 202
    fault = fake_drive.fail("quota_429")
    work()
    story.refusals.append(eve.get("/api/drive/folders", params={"location": "my_drive"}))
    fake_drive.faults.remove(fault)
    step()
    assert carole.delete("/api/drive/connection").status_code == 204
    story.refusals.append(eve.post(sync))  # 409: suspended
    step()
    taken = eve.post(f"{base}/drive-mounts/{story.mount}/takeover")
    assert taken.status_code == 200, taken.text
    step()
    work()
    step()
    assert eve.delete(f"{base}/drive-mounts/{story.mount}").status_code == 204
    return story


def test_drive_sequence_is_audited_without_names(
    drive_world: World, fake_drive: FakeDrive, fake_google: FakeGoogle
) -> None:
    """AC-58 (FR-56): Bob reads the log of Acme: every step of the story, in order, with its author
    (none for the worker), its target by identifiers, its date and its result; no name, path,
    address of a share, text, question nor token; nothing of Globex. The connections are not in it:
    they are nobody else's business (FR-54)."""
    world = drive_world
    story = drive_story(world, fake_drive, fake_google)

    response = world.client_as(world.bob, world.acme).get("/api/organization/audit")

    events = list(reversed(response.json()["items"]))
    carole, eve, frank, bob = (str(p.id) for p in (world.carole, world.eve, world.frank, world.bob))
    kb, done = str(world.contrats.id), "success"
    drive = [e for e in events if e["target_type"] == "drive_mount"]
    assert [(e["actor"]["user_id"], e["action"], e["outcome"]) for e in events] == [
        (carole, "drive_mount.created", done),
        (None, "drive_mount.sync_completed", done),
        (carole, "drive_mount.sync_requested", done),
        (None, "drive_document.deleted", done),
        (None, "drive_mount.sync_completed", done),
        (eve, "agent.run", done),
        (eve, "knowledge_base.search", done),
        (frank, "permission.denied", "denied"),
        (bob, "knowledge_base.access_denied", "denied"),
        (frank, "agent.run", done),
        (eve, "drive_mount.sync_requested", done),
        (None, "drive_mount.sync_delayed", "error"),
        (carole, "drive_mount.suspended", done),
        (eve, "drive_mount.taken_over", done),
        (None, "drive_mount.sync_completed", done),
        (eve, "drive_mount.deleted", done),
        *[(eve, "drive_document.deleted", done)] * 3,
    ]
    assert {e["target_id"] for e in drive} == {story.mount}
    assert {e["target_id"] for e in events if e["target_type"] == "knowledge_base"} == {kb}

    def details(action: str, n: int = 0) -> dict[str, Any]:
        found: dict[str, Any] = [e for e in events if e["action"] == action][n]["details"]
        return found

    counters = ("added", "modified", "moved", "deleted", "in_error", "ignored_unsupported_format")
    synchronized = [details("drive_mount.sync_completed", n) for n in (0, 1)]
    assert [[d[c] for c in counters] for d in synchronized] == [[3, 0, 0, 0, 0, 1], [1] * 6]
    doomed = story.documents["Licenciements Quetzal.pdf"]
    gone = {"document_id": doomed, "mount_id": story.mount, "reason": "removed_in_drive"}
    assert details("drive_document.deleted") == gone
    assert details("drive_mount.suspended") == {
        "knowledge_base_id": kb,
        "holder_id": carole,
        "reason": "holder_connection_unusable",
    }
    assert details("drive_mount.taken_over") == {
        "knowledge_base_id": kb,
        "previous_holder_id": carole,
        "holder_id": eve,
    }
    unmounted = [details("drive_document.deleted", n) for n in (1, 2, 3)]
    assert {d["reason"] for d in unmounted} == {"unmounted"}
    # Each entry is dated from the step it comes from.
    instants = [datetime.fromisoformat(e["occurred_at"]) for e in events]
    for (moment, start), following in zip(
        story.moments, [*story.moments[1:], (None, len(events))], strict=True
    ):
        assert set(instants[start : following[1]]) <= {moment}

    assert secrets_in(response.text) == []
    assert [s for s in fake_google.issued_secrets() if s in response.text] == []
    assert str(world.ventes.id) not in response.text
    theirs = [e["action"] for e in world.audit(world.globex)]
    assert theirs == ["drive_mount.created", "drive_mount.sync_completed"]
