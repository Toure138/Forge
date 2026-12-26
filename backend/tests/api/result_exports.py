"""What the tests of the sending of a result to Google share (spec 022, T012 to T017).

A run over with a result is written as the stream leaves it (`forge_app` under the person's
context), and its result is sealed with the test key, as `workflow_streams` seals the `final` it
sends: the page sends it back as received. The authorization to send is written as the callback
writes it (`drive.file` grant of the fake Google, refresh token encrypted with its purpose). Google
is the fake Drive of `drive_world` (`world.fake_drive`), which records every creation.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from psycopg.types.json import Jsonb

from app.core.seal import SealKey, seal
from app.drive.tokens import TokenCipher
from app.schemas.search import CitedSource, PassageAddress
from app.schemas.workflows import WorkflowFinal
from tests.conftest import drive_test_settings
from tests.db.conftest import insert, org_row, set_context
from tests.factories import (
    IndexedDocument,
    KnowledgeBase,
    Mount,
    Person,
    SeededFile,
    Workflow,
    World,
    _transaction,
)
from tests.fakes.drive import CreatedFile, DriveItem, FakeDrive
from tests.fakes.google import DRIVE_FILE, USERINFO_EMAIL

RUNS = "/api/workflow-runs"
TABLE = "| Pays | Ventes |\n|---|---|\n| France | 1 200 |\n| Italie | 800 |"
TEXT = f"# Bilan\n\nLe préavis est de trois mois [1].\n\n- Premier point\n- Second point\n\n{TABLE}"
PAGE = PassageAddress(location_kind="page", page_start=1, page_end=1, heading_path=[])


@dataclass(frozen=True)
class Done:
    """A run of `person` over with a result."""

    id: uuid.UUID
    workflow: Workflow
    person: Person
    org: uuid.UUID


def cited(n: int, document: IndexedDocument, name: str = "") -> CitedSource:
    """The source `[n]` of a result: the first passage of `document`. `name`: what the page shows,
    never read back by the sending."""
    return CitedSource(
        n=n,
        chunk_id=document.chunks[0],
        document_id=document.id,
        document_name=name or "nom-venu-de-la-page",
        knowledge_base_id=document.knowledge_base.id,
        address=PAGE,
        drive_path=None,
    )


def drive_document(
    world: World, mount: Mount, name: str, text: str
) -> tuple[IndexedDocument, DriveItem]:
    """A file of the fake Drive in `mount`'s folder, indexed in its base as the worker leaves it:
    its readers are those of the folder; its rights are checked live at each reading (FR-12)."""
    drive = world.fake_drive
    assert isinstance(drive, FakeDrive)
    file = drive.add_file(name, parent=mount.folder_id)
    (seeded,) = world.seed_drive_documents(mount, SeededFile(name, blocks=(text,), file=file))
    assert seeded.document_id is not None
    rows = world.query(
        mount.knowledge_base.organization_id,
        "SELECT id FROM chunks WHERE document_id = %s ORDER BY ordinal",
        seeded.document_id,
    )
    chunks = tuple(row["id"] for row in rows)
    return IndexedDocument(seeded.document_id, mount.knowledge_base, chunks), file


def finished_run(
    world: World,
    person: Person,
    bases: Sequence[KnowledgeBase],
    *,
    status: str = "completed",
    org: uuid.UUID | None = None,
) -> Done:
    """A run of `person` over with `status`, launched on `bases`, its workflow included."""
    org = org or bases[0].organization_id
    workflow = world.workflow(person, list(bases), org=org)
    written = world.workflow_row(workflow)
    assert written is not None
    steps = written["steps"]
    row = org_row(
        "workflow_runs",
        org,
        person.id,
        workflow_id=workflow.id,
        steps=Jsonb(steps),
        blocks=[step["block"] for step in steps],
        step_index=len(steps) - 1,
        knowledge_base_ids=[kb.id for kb in bases],
        status=status,
        answers=None,
        pending=None,
        deadline=None,
        citations=Jsonb([]),
        created_at=world.now,
        finished_at=world.now,
    )
    with _transaction(world.conn):
        set_context(world.conn, org=org, user=person.id)
        insert(world.conn, "workflow_runs", row)
    return Done(row["id"], workflow, person, org)


def final(
    run: Done,
    text: str = TEXT,
    citations: Sequence[CitedSource] = (),
    *,
    incomplete: bool = False,
    sealed: bool = True,
    key: SealKey | None = None,
) -> dict[str, Any]:
    """The `final` the page received for `run`, sealed as the stream seals it (with the test
    key, or `key`)."""
    result = WorkflowFinal(
        text=text,
        outcome="answered",
        citations=list(citations),
        readings=[],
        limits=[],
        incomplete=incomplete,
        truncated=False,
        failed_step=2 if incomplete else None,
        cost_usd=0.012,
    )
    if sealed:
        key = key or SealKey.from_settings(drive_test_settings())
        assert key is not None
        stamp = seal(result, key=key, run_id=run.id, user_id=run.person.id, organization_id=run.org)
        result = result.model_copy(update={"seal": stamp})
    return result.model_dump(mode="json")


def sending(
    result: dict[str, Any],
    kind: str = "document",
    *,
    title: str = "Bilan des contrats — 26/12/2026",
    with_sources: bool = True,
    confirmation_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """What the confirmation sends (FR-2)."""
    return {
        "kind": kind,
        "title": title,
        "with_sources": with_sources,
        "confirmation_id": str(confirmation_id or uuid.uuid4()),
        "result": result,
    }


def authorize_export(world: World, person: Person, *, status: str = "connected") -> str:
    """The authorization to send of `person`, as the callback writes it; returns its refresh
    token (of the fake Google)."""
    cipher = TokenCipher.from_settings(drive_test_settings())
    assert cipher is not None
    grant = world.fake_google.grant(
        world.google_account(person), ("openid", USERINFO_EMAIL, DRIVE_FILE)
    )
    row = {
        "user_id": person.id,
        "connection_id": uuid.uuid4(),
        "google_sub": person.google_sub,
        "google_email": person.email,
        "refresh_token_ciphertext": cipher.encrypt(person.id, grant.refresh_token, "export"),
        "status": status,
        "granted_at": world.now - timedelta(days=1),
        "updated_at": world.now - timedelta(days=1),
    }
    with _transaction(world.conn):
        set_context(world.conn, user=person.id)
        world.conn.execute("DELETE FROM drive_export_connections WHERE user_id = %s", (person.id,))
        insert(world.conn, "drive_export_connections", row)
    return grant.refresh_token


def created(world: World) -> list[CreatedFile]:
    drive = world.fake_drive
    assert isinstance(drive, FakeDrive)
    return drive.created


def creation_requests(world: World) -> list[Any]:
    """Every request of a creation that reached the fake Google, created or not."""
    drive = world.fake_drive
    assert isinstance(drive, FakeDrive)
    return [r for r in drive.requests if r.operation in ("files.create", "spreadsheets.create")]


def journal(world: World, org: uuid.UUID | None = None) -> list[dict[str, Any]]:
    """The entries `workflow_run.result_exported` of `org` (Acme), oldest first."""
    return [
        {"outcome": e["outcome"], "actor": e["actor_user_id"], "target_id": e["target_id"]}
        | e["details"]
        for e in world.audit(org or world.acme)
        if e["action"] == "workflow_run.result_exported"
    ]


def sendings(world: World, org: uuid.UUID | None = None) -> list[dict[str, Any]]:
    org = org or world.acme
    return world.query(org, "SELECT * FROM result_exports ORDER BY started_at, id")


def code_of(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["code"]
