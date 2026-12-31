"""The base roles of FR-5 through the API (spec 004): T030 (write and manage, AC-7, AC-8) and
T053 (the whole matrix, AC-5).

T030: a Reader (Eve, « Contrats ») may neither write nor manage; an Editor writes (upload,
deletion of a document) but does not manage (members, name, level, deletion of the base). Each
refusal is a 403 `permission_denied` from the gate (`require_kb`), with no effect (no file kept, no
document created or deleted, nothing changed) and audited `permission.denied` in Acme's log, with
the permission and the base.

T053: `test_kb_role_matrix` tries every cell of the table of FR-5, copied AS IS below (not
computed from `app/core/authz.py`, which this module never imports), for each base role and for a
person who is not a member of the base (FR-4: a Member of the organization, for whom the base is
as if it did not exist). ✅ → the action goes through, with its effect; ❌ → refused (403
`permission_denied` audited for a member, 404 `knowledge_base_not_found` and nothing audited for a
non-member; an old citation of a base no longer readable is `access_removed`, FR-49), with no
effect.

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme: Alice owner),
« Ventes » (Globex: Gina owner).
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import IndexedDocument, KnowledgeBase, SeededFile, World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels

PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}


def base_path(world: World) -> str:
    return f"/api/knowledge-bases/{world.contrats.id}"


def upload(client: TestClient, world: World, name: str, data: bytes) -> httpx.Response:
    return client.post(
        f"{base_path(world)}/documents",
        content=data,
        headers={
            "Content-Type": "application/octet-stream",
            "X-File-Name": quote(name, safe=""),
            "X-Upload-Batch-Size": "1",
        },
    )


def stored_files(world: World) -> list[Path]:
    assert world.store is not None
    roots = (world.store.root, world.store.staging)
    return sorted(p for root in roots if root.exists() for p in root.rglob("*") if p.is_file())


def state(world: World) -> dict[str, Any]:
    """Everything a refused action could have changed: the base, its members, its documents and
    their jobs, the files of the store."""
    org, kb = world.acme, world.contrats.id
    return {
        "base": world.query(
            org,
            "SELECT name, level FROM knowledge_bases WHERE organization_id = %s ORDER BY id",
            org,
        ),
        "members": world.query(
            org,
            "SELECT knowledge_base_id, user_id, role, added_as_admin_at"
            " FROM knowledge_base_members WHERE organization_id = %s"
            " ORDER BY knowledge_base_id, user_id",
            org,
        ),
        "documents": world.query(
            org,
            "SELECT id, name, status FROM documents WHERE knowledge_base_id = %s ORDER BY id",
            kb,
        ),
        "jobs": world.worker_query(
            org, "SELECT document_id FROM ingestion_jobs ORDER BY document_id"
        ),
        "files": stored_files(world),
    }


def denials_since(world: World, before: list[dict[str, Any]]) -> list[Any]:
    return [
        (
            e["actor_user_id"],
            e["action"],
            e["outcome"],
            e["target_type"],
            e["target_id"],
            e["details"],
        )
        for e in world.audit(world.acme)[len(before) :]
    ]


def denial(world: World, permission: str) -> tuple[Any, ...]:
    kb = str(world.contrats.id)
    return (
        world.eve.id,
        "permission.denied",
        "denied",
        "knowledge_base",
        kb,
        {"permission": permission, "knowledge_base_id": kb},
    )


def manage_attempts(world: World, client: TestClient) -> dict[str, httpx.Response]:
    """Every management action of FR-5 (`kb:manage`), tried by `client` on « Contrats »."""
    path = base_path(world)
    return {
        "add_member": client.post(
            f"{path}/members", json={"email": world.bob.email, "role": "reader"}
        ),
        "change_own_role": client.put(f"{path}/members/{world.eve.id}", json={"role": "owner"}),
        "change_other_role": client.put(
            f"{path}/members/{world.carole.id}", json={"role": "reader"}
        ),
        "remove_member": client.delete(f"{path}/members/{world.carole.id}"),
        "rename": client.patch(path, json={"name": "Contrats renommés"}),
        "level": client.put(f"{path}/level", json={"level": "confidential"}),
        "delete_base": client.delete(path),
    }


def test_reader_write_attempts_change_nothing_and_are_audited(kb_world: World) -> None:
    """AC-7 (FR-5, FR-66): Eve, Reader of « Contrats », tries to upload a file, to delete a
    document, to rename the base, to change its level, to add a member and to change her own role
    (and the other management actions): each request is refused (403), no file is kept, no
    document is created nor deleted, nothing changes, and each refusal is in Acme's log."""
    world = kb_world
    document = world.document(world.contrats, "contrat.pdf", content=files.pdf(60))
    world.original(document)
    eve = world.client_as(world.eve, world.acme)
    before_state = state(world)
    before_audit = world.audit(world.acme)

    writes = {
        "upload": upload(eve, world, "nouveau.pdf", files.pdf(61)),
        "delete_document": eve.delete(f"{base_path(world)}/documents/{document}"),
    }
    manages = manage_attempts(world, eve)

    for action, response in (writes | manages).items():
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED), action
    assert state(world) == before_state
    assert denials_since(world, before_audit) == [denial(world, "kb:write")] * len(writes) + [
        denial(world, "kb:manage")
    ] * len(manages)
    # Reading stays allowed (FR-5): the list and the original.
    assert eve.get(f"{base_path(world)}/documents").status_code == 200
    assert eve.get(f"{base_path(world)}/documents/{document}/original").status_code == 200


def test_editor_uploads_but_cannot_manage(kb_world: World) -> None:
    """AC-8 (FR-5): Eve, now Editor of « Contrats », is refused every management action (members,
    name, level, deletion of the base), each refusal audited and without effect; her upload goes
    through, and she deletes a document."""
    world = kb_world
    world.execute(
        world.acme,
        "UPDATE knowledge_base_members SET role = 'editor' WHERE knowledge_base_id = %s"
        " AND user_id = %s",
        world.contrats.id,
        world.eve.id,
    )
    document = world.document(world.contrats, "ancien.pdf", content=files.pdf(62))
    world.original(document)
    eve = world.client_as(world.eve, world.acme)
    before_state = state(world)
    before_audit = world.audit(world.acme)

    manages = manage_attempts(world, eve)

    for action, response in manages.items():
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED), action
    assert state(world) == before_state
    assert denials_since(world, before_audit) == [denial(world, "kb:manage")] * len(manages)

    uploaded = upload(eve, world, "nouveau.pdf", files.pdf(63))
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["status"] == "pending"
    deleted = eve.delete(f"{base_path(world)}/documents/{document}")
    assert deleted.status_code == 204, deleted.text
    names = [row["name"] for row in state(world)["documents"]]
    assert names == ["nouveau.pdf"]
    assert world.store is not None and not world.store.exists(world.acme, document)
    assert world.store.exists(world.acme, uuid.UUID(uploaded.json()["id"]))


# --- T053: every cell of FR-5 (AC-5) ---

# specs/004-bases-de-connaissances/spec.md, FR-5, copied as is.
FR_5 = """
  | Action sur une base | Propriétaire de base | Éditeur | Lecteur |
  |---|:-:|:-:|:-:|
  | Voir la base, son niveau, ses membres, ses documents et leurs statuts | ✅ | ✅ | ✅ |
  | Interroger la base (agent RAG ou recherche directe), ouvrir les passages cités, télécharger les originaux | ✅ | ✅ | ✅ |
  | Déposer des documents, supprimer des documents | ✅ | ✅ | ❌ |
  | Gérer les membres (ajouter, retirer, changer un rôle), renommer, changer le niveau, supprimer la base | ✅ | ❌ | ❌ |
"""  # noqa: E501

BASE_ROLES = ("owner", "editor", "reader")  # the table's columns, in order
NON_MEMBER = "non_member"  # AC-5: « et pour une personne qui n'est pas membre de la base »
SUBJECTS = (*BASE_ROLES, NON_MEMBER)

KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
ACCESS_REMOVED = {"status": "access_removed", "citation": None, "preview": None}
CLAUDE = DEFAULT_MODEL_ID
QUESTION = "Quel est le délai de préavis ?"
PASSAGE = "Le préavis est de trois mois."
DOCUMENT_NAME = "Matrice-contrat.pdf"
ANSWER = "Le préavis est de trois mois [1]."


def parse_kb_matrix(table: str) -> dict[str, dict[str, bool]]:
    """{row label: {subject: allowed}}: the three base roles of the table, and a non-member, for
    whom every cell is ❌ (FR-4, FR-13; FR-65: « Lire le contenu d'une base dont on n'est pas
    membre », ❌ for every role of the organization)."""
    rows = [line.strip() for line in table.strip().splitlines()][2:]  # header, separator
    matrix = {}
    for row in rows:
        label, *cells = (cell.strip() for cell in row.strip("|").split("|"))
        assert len(cells) == len(BASE_ROLES), row
        assert all(cell in ("✅", "❌") for cell in cells), row
        allowed = {role: cell == "✅" for role, cell in zip(BASE_ROLES, cells, strict=True)}
        matrix[label] = allowed | {NON_MEMBER: False}
    return matrix


KB_MATRIX = parse_kb_matrix(FR_5)


@dataclass(frozen=True)
class Cell:
    """The world of one cell: « Matrice » (Acme, standard), whose base Owner is Carole and where
    Eve has the role under test (or is not a member), with one indexed document and its original;
    Eve's browser in Acme, on fake models whose Claude cites that document; and, for the opening
    of a citation, Eve's RAG answer citing it, given while she was still a reader of the base."""

    world: World
    base: KnowledgeBase
    document: IndexedDocument
    eve: TestClient
    models: FakeModels
    citation: tuple[str, str] | None  # (conversation id, answer's message id)

    @property
    def path(self) -> str:
        return f"/api/knowledge-bases/{self.base.id}"


Attempt = Callable[[Cell], list[httpx.Response]]
Check = Callable[[Cell, list[httpx.Response]], None]


@dataclass(frozen=True)
class KbAction:
    """An action of the matrix: its requests, and what proves that it went through."""

    attempt: Attempt
    went_through: Check


def ask_rag(client: TestClient, base: KnowledgeBase) -> httpx.Response:
    body = {"message": QUESTION, "knowledge_base_ids": [str(base.id)]}
    return client.post("/api/agents/rag/invoke", json=body)


def view(cell: Cell) -> list[httpx.Response]:
    return [cell.eve.get(p) for p in (cell.path, f"{cell.path}/members", f"{cell.path}/documents")]


def viewed(cell: Cell, responses: list[httpx.Response]) -> None:
    detail, members, documents = (response.json() for response in responses)
    assert (detail["name"], detail["level"]) == ("Matrice", "standard")
    assert str(cell.world.eve.id) in {member["user_id"] for member in members}
    assert [(d["id"], d["name"], d["status"]) for d in documents["items"]] == [
        (str(cell.document.id), DOCUMENT_NAME, "indexed")
    ]
    assert documents["counts"]["indexed"] == 1


def search(cell: Cell) -> list[httpx.Response]:
    body = {"query": QUESTION, "knowledge_base_ids": [str(cell.base.id)]}
    return [cell.eve.post("/api/knowledge-bases/search", json=body)]


def searched(cell: Cell, responses: list[httpx.Response]) -> None:
    [hit] = responses[0].json()["hits"]
    assert (hit["chunk_id"], hit["text"]) == (str(cell.document.chunks[0]), PASSAGE)


def rag(cell: Cell) -> list[httpx.Response]:
    return [ask_rag(cell.eve, cell.base)]


def answered(cell: Cell, responses: list[httpx.Response]) -> None:
    body = responses[0].json()
    assert body["output"] == ANSWER
    assert [c["chunk_id"] for c in body["rag"]["citations"]] == [str(cell.document.chunks[0])]


def open_citation(cell: Cell) -> list[httpx.Response]:
    assert cell.citation is not None
    conversation, message = cell.citation
    return [cell.eve.get(f"/api/conversations/{conversation}/messages/{message}/citations/1")]


def citation_opened(cell: Cell, responses: list[httpx.Response]) -> None:
    body = responses[0].json()
    assert body["status"] == "available"
    assert (body["citation"]["document_name"], body["citation"]["text"]) == (DOCUMENT_NAME, PASSAGE)


def download(cell: Cell) -> list[httpx.Response]:
    return [cell.eve.get(f"{cell.path}/documents/{cell.document.id}/original")]


def downloaded(cell: Cell, responses: list[httpx.Response]) -> None:
    assert responses[0].content == files.pdf(70)


def upload_document(cell: Cell) -> list[httpx.Response]:
    headers = {
        "Content-Type": "application/octet-stream",
        "X-File-Name": "Nouveau.pdf",
        "X-Upload-Batch-Size": "1",
    }
    return [cell.eve.post(f"{cell.path}/documents", content=files.pdf(71), headers=headers)]


def uploaded(cell: Cell, responses: list[httpx.Response]) -> None:
    assert (responses[0].status_code, responses[0].json()["status"]) == (201, "pending")
    assert len(documents_of(cell)) == 2


def delete_document(cell: Cell) -> list[httpx.Response]:
    return [cell.eve.delete(f"{cell.path}/documents/{cell.document.id}")]


def document_deleted(cell: Cell, responses: list[httpx.Response]) -> None:
    assert documents_of(cell) == []
    store = cell.world.store
    assert store is not None and not store.exists(cell.world.acme, cell.document.id)


def manage_members(cell: Cell) -> list[httpx.Response]:
    """Add Alice, change her role, remove her (« ajouter, retirer, changer un rôle »)."""
    alice, members = cell.world.alice, f"{cell.path}/members"
    return [
        cell.eve.post(members, json={"email": alice.email, "role": "reader"}),
        cell.eve.put(f"{members}/{alice.id}", json={"role": "editor"}),
        cell.eve.delete(f"{members}/{alice.id}"),
    ]


def members_managed(cell: Cell, responses: list[httpx.Response]) -> None:
    assert [r.status_code for r in responses] == [201, 200, 204]
    assert responses[1].json()["role"] == "editor"
    assert set(base_state(cell)["members"]) == {
        (cell.world.carole.id, "owner"),
        (cell.world.eve.id, "owner"),
    }


def rename(cell: Cell) -> list[httpx.Response]:
    return [cell.eve.patch(cell.path, json={"name": "Matrice renommée"})]


def renamed(cell: Cell, responses: list[httpx.Response]) -> None:
    assert base_state(cell)["base"] == [("Matrice renommée", "standard")]


def change_level(cell: Cell) -> list[httpx.Response]:
    return [cell.eve.put(f"{cell.path}/level", json={"level": "confidential"})]


def level_changed(cell: Cell, responses: list[httpx.Response]) -> None:
    assert base_state(cell)["base"] == [("Matrice", "confidential")]


def delete_base(cell: Cell) -> list[httpx.Response]:
    return [cell.eve.delete(cell.path)]


def base_deleted(cell: Cell, responses: list[httpx.Response]) -> None:
    assert base_state(cell)["base"] == []
    store = cell.world.store
    assert store is not None and not store.exists(cell.world.acme, cell.document.id)


# The API actions that try each row of FR-5 (labels exactly as in FR_5).
KB_ACTIONS: dict[str, dict[str, KbAction]] = {
    "Voir la base, son niveau, ses membres, ses documents et leurs statuts": {
        "view": KbAction(view, viewed),
    },
    "Interroger la base (agent RAG ou recherche directe), ouvrir les passages cités, télécharger "
    "les originaux": {
        "search": KbAction(search, searched),
        "rag": KbAction(rag, answered),
        "open_citation": KbAction(open_citation, citation_opened),
        "download": KbAction(download, downloaded),
    },
    "Déposer des documents, supprimer des documents": {
        "upload": KbAction(upload_document, uploaded),
        "delete_document": KbAction(delete_document, document_deleted),
    },
    "Gérer les membres (ajouter, retirer, changer un rôle), renommer, changer le niveau, "
    "supprimer la base": {
        "manage_members": KbAction(manage_members, members_managed),
        "rename": KbAction(rename, renamed),
        "change_level": KbAction(change_level, level_changed),
        "delete_base": KbAction(delete_base, base_deleted),
    },
}

KB_CASES = [
    (subject, label, name)
    for label, actions in KB_ACTIONS.items()
    for name in actions
    for subject in SUBJECTS
]


def test_every_cell_is_tried() -> None:
    """AC-5: each row of FR-5 is tried by its actions (the eleven of the task), each action by
    the three base roles and by a non-member: no cell is left out."""
    assert list(KB_ACTIONS) == list(KB_MATRIX)
    assert len(KB_MATRIX) == 4
    names = [name for actions in KB_ACTIONS.values() for name in actions]
    assert names == [
        "view",
        "search",
        "rag",
        "open_citation",
        "download",
        "upload",
        "delete_document",
        "manage_members",
        "rename",
        "change_level",
        "delete_base",
    ]
    tried = [(subject, name) for subject, _, name in KB_CASES]
    assert sorted(tried) == sorted((s, n) for s in SUBJECTS for n in names)
    assert len(tried) == len(set(tried)) == 44


def documents_of(cell: Cell) -> list[dict[str, Any]]:
    return cell.world.query(
        cell.world.acme,
        "SELECT id, name, status FROM documents WHERE knowledge_base_id = %s ORDER BY id",
        cell.base.id,
    )


def base_state(cell: Cell) -> dict[str, Any]:
    """Everything an action on « Matrice » could change: the base, its members, its documents
    and their jobs, the files of the store."""
    world, org = cell.world, cell.world.acme
    base = world.query(org, "SELECT name, level FROM knowledge_bases WHERE id = %s", cell.base.id)
    members = world.query(
        org,
        "SELECT user_id, role FROM knowledge_base_members WHERE knowledge_base_id = %s",
        cell.base.id,
    )
    return {
        "base": [(row["name"], row["level"]) for row in base],
        "members": sorted((row["user_id"], row["role"]) for row in members),
        "documents": documents_of(cell),
        "jobs": world.worker_query(
            org, "SELECT document_id FROM ingestion_jobs ORDER BY document_id"
        ),
        "files": stored_files(world),
    }


def prepare(world: World, subject: str, action: str) -> Cell:
    """The world of a cell, built the same way whatever the expected answer: Eve is first a reader
    of « Matrice »; for the opening of a citation she gets her RAG answer then; then her role
    becomes the one under test, or she is taken out of the base (read at each request, FR-8)."""
    base = world.kb("Matrice", world.acme, members={world.carole: "owner", world.eve: "reader"})
    document = world.indexed_document(base, [PASSAGE], name=DOCUMENT_NAME, content=files.pdf(70))
    world.original(document)
    chunk = document.chunks[0]
    models = FakeModels(by_model={CLAUDE: [f"Le préavis est de trois mois [{chunk.hex[:8]}]."] * 2})
    eve = world.client_as(world.eve, world.acme, models=models)
    citation = None
    if action == "open_citation":
        answer = ask_rag(eve, base)
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert [c["chunk_id"] for c in body["rag"]["citations"]] == [str(chunk)]
        citation = (body["thread_id"], body["rag"]["message_id"])
    if subject == NON_MEMBER:
        world.execute(
            world.acme,
            "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
            base.id,
            world.eve.id,
        )
    else:
        world.execute(
            world.acme,
            "UPDATE knowledge_base_members SET role = %s"
            " WHERE knowledge_base_id = %s AND user_id = %s",
            subject,
            base.id,
            world.eve.id,
        )
    return Cell(world, base, document, eve, models, citation)


def refusal(subject: str, action: str) -> tuple[int, dict[str, Any]]:
    """The refusal of the plan's table « Réponses de refus »: a member without the permission
    gets 403 `permission_denied`; for a non-member, the base does not exist (FR-4), and an old
    citation of it says `access_removed`, without anything of the passage (FR-49)."""
    if subject != NON_MEMBER:
        return 403, PERMISSION_DENIED
    if action == "open_citation":
        return 200, ACCESS_REMOVED
    return 404, KB_NOT_FOUND


@pytest.mark.parametrize(
    ("subject", "label", "action"),
    KB_CASES,
    ids=[f"{subject}-{action}" for subject, _, action in KB_CASES],
)
def test_kb_role_matrix(kb_world: World, subject: str, label: str, action: str) -> None:
    """AC-5 (FR-5): Eve, with the base role under test on « Matrice » (or not a member of it),
    tries the action. ✅: it goes through, with its effect (a RAG answer calls the model once).
    ❌: every request is refused with the answer of the plan, nothing changes, no model is called;
    a member's refusal is audited `permission.denied` with the base, a non-member's is not in
    Acme's log (the base does not exist for her)."""
    world = kb_world
    cell = prepare(world, subject, action)
    state_before, audit_before = base_state(cell), world.audit(world.acme)
    calls_before = list(cell.models.calls)
    kb_action = KB_ACTIONS[label][action]

    responses = kb_action.attempt(cell)

    if KB_MATRIX[label][subject]:
        for response in responses:
            assert 200 <= response.status_code < 300, (response.status_code, response.text)
        kb_action.went_through(cell, responses)
        assert cell.models.calls == calls_before + ([CLAUDE] if action == "rag" else [])
        return
    expected = refusal(subject, action)
    for response in responses:
        assert (response.status_code, response.json()) == expected
        assert PASSAGE not in response.text and DOCUMENT_NAME not in response.text
    assert base_state(cell) == state_before
    assert cell.models.calls == calls_before
    added = [
        (e["actor_user_id"], e["action"], e["outcome"], e["target_id"])
        for e in world.audit(world.acme)[len(audit_before) :]
    ]
    if subject == NON_MEMBER:
        assert added == []
    else:
        denial_entry = (world.eve.id, "permission.denied", "denied", str(cell.base.id))
        assert added == [denial_entry] * len(responses)


# --- spec 006: the rows of the Drive folders ---

# specs/006-connecteur-drive/spec.md, FR-10, copied as is (rows added to the matrix of the bases).
# « et droits Drive »: the person tried below can open the file in Drive.
FR_10_DRIVE = """
  | Action sur une base | Propriétaire de base | Éditeur | Lecteur |
  |---|:-:|:-:|:-:|
  | Brancher un dossier Drive, le débrancher, demander une resynchronisation, reprendre un branchement suspendu (FR-17) | ✅ | ✅ | ❌ |
  | Voir les dossiers branchés, leur titulaire, leur statut et leurs compteurs | ✅ | ✅ | ✅ |
  | Lire un document Drive | ✅ **et** droits Drive (section E) | ✅ **et** droits Drive | ✅ **et** droits Drive |
"""  # noqa: E501
DRIVE_MATRIX = [
    {role: cell.strip().startswith("✅") for role, cell in zip(BASE_ROLES, cells, strict=True)}
    for cells in (row.strip(" |").split("|")[1:] for row in FR_10_DRIVE.strip().splitlines()[2:])
]
# action → (row of the table, method, path after the base, state of the mount before)
DRIVE_ACTIONS: dict[str, tuple[int, str, str, str | None]] = {
    "brancher": (0, "POST", "/drive-mounts", None),
    "debrancher": (0, "DELETE", "/drive-mounts/{mount}", "active"),
    "resynchroniser": (0, "POST", "/drive-mounts/{mount}/sync", "active"),
    "reprendre": (0, "POST", "/drive-mounts/{mount}/takeover", "suspended"),
    "voir": (1, "GET", "/drive-mounts", "active"),
    "lire": (2, "GET", "/documents/{document}/drive-link", "active"),
    "lister": (2, "GET", "/drive-mounts/{mount}/files", "active"),
}


def drive_rows(world: World) -> list[list[dict[str, Any]]]:
    return [
        world.query(world.acme, f"SELECT * FROM {table} ORDER BY id")
        for table in ("drive_mounts", "drive_items", "documents")
    ]


@pytest.mark.parametrize("subject", SUBJECTS)
@pytest.mark.parametrize("action", list(DRIVE_ACTIONS))
def test_drive_rows(drive_world: World, fake_drive: FakeDrive, action: str, subject: str) -> None:
    """AC-56 (FR-10, FR-55): Eve, connected, with the base role under test on « Contrats » (or not
    a member of it), on a folder of her own Drive, held by Carole. ✅: it goes through. ❌: refused
    as the other actions of the base, audited for a member, nothing changes, and nothing is asked
    of Google."""
    world, folder = drive_world, drive_world.drive.eve_notes
    row, method, suffix, state = DRIVE_ACTIONS[action]
    for person in (world.carole, world.eve):
        world.connect_drive(person)
    mount = document = None
    if state is not None:
        suspension = {
            "state": "suspended",
            "suspension_reason": "holder_not_editor",
            "suspended_at": world.now,
            "purge_at": world.now + timedelta(days=30),
        }
        overrides = suspension if state == "suspended" else {}
        mounted = world.mount(
            world.contrats, folder, world.carole, sync_requested_at=None, **overrides
        )
        note = fake_drive.add_file("Note.pdf", parent=folder.id)
        (seeded,) = world.seed_drive_documents(mounted, SeededFile(note.name, file=note))
        mount, document = mounted.id, seeded.document_id
    who = (world.contrats.id, world.eve.id)
    where = " WHERE knowledge_base_id = %s AND user_id = %s"
    if subject == NON_MEMBER:
        world.execute(world.acme, "DELETE FROM knowledge_base_members" + where, *who)
    else:
        update = "UPDATE knowledge_base_members SET role = %s" + where
        world.execute(world.acme, update, subject, *who)
    before, audit_before = drive_rows(world), world.audit(world.acme)
    fake_drive.clear_requests()
    path = base_path(world) + suffix.format(mount=mount, document=document)
    body = {"json": {"folder_id": folder.id}} if action == "brancher" else {}

    response = world.client_as(world.eve, world.acme).request(method, path, **body)

    added = [
        (e["actor_user_id"], e["action"], e["outcome"])
        for e in world.audit(world.acme)[len(audit_before) :]
    ]
    if subject != NON_MEMBER and DRIVE_MATRIX[row][subject]:
        assert 200 <= response.status_code < 300, (response.status_code, response.text)
        assert (drive_rows(world) != before) == (method != "GET")
        assert all(outcome == "success" for _, _, outcome in added)
        if action in ("lire", "lister"):
            expected_file = note.id if action == "lire" else note.name
            assert folder_file(response.json(), action) == expected_file
        return
    member = subject != NON_MEMBER
    expected = (403, PERMISSION_DENIED) if member else (404, KB_NOT_FOUND)
    assert (response.status_code, response.json()) == expected
    assert drive_rows(world) == before
    assert added == ([(world.eve.id, "permission.denied", "denied")] if member else [])
    assert fake_drive.requests == []


def folder_file(body: dict[str, Any], action: str) -> str:
    """What the answer gives of the file: its identifier (link) or its name (list)."""
    value: str = body["file_id"] if action == "lire" else body["files"][0]["name"]
    return value


def test_every_drive_row_is_tried() -> None:
    assert {row for row, *_ in DRIVE_ACTIONS.values()} == set(range(len(DRIVE_MATRIX)))
    assert [sum(row.values()) for row in DRIVE_MATRIX] == [2, 3, 3]
