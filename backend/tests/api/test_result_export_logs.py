"""What the sending of a result to Google leaves behind it (spec 022, T017; plan P7; FR-25,
FR-26; AC-14).

Carole sends a result whose title, content and cited documents are recognizable words, in every
way it can end: created (a Doc, a Sheet), refused by Forge (before or after the live check of
Drive), refused by Google, Google unreachable, Google silent. Each sending has its entry
`workflow_run.result_exported`, with its closed details only. Neither the title, the content, the
names of the documents, the identifier or the link of a created file, a token nor the seal is in
any log (DEBUG included), any error sent back, nor any row of any table: the names of the
documents stay where they were indexed. Acme's entries are not visible from Globex.
"""

import json
import logging
from typing import Any

import pytest

from app.db import tables
from tests.api.result_exports import (
    RUNS,
    authorize_export,
    cited,
    code_of,
    created,
    drive_document,
    final,
    finished_run,
    journal,
    sending,
)
from tests.api.test_analyst_logs import assert_no_content, words_in
from tests.conftest import MIGRATION_TOOL_TABLES, live_row_counts, read_every_context, unseen_rows
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.google import FakeGoogle

# One invented word per text: ASCII, and never what a hexadecimal identifier could hold.
WORDS = {
    "title": "Zanzibar",
    "content": "Quokka",
    "cell": "Bandonion",
    "uploaded": "Pangolin",
    "in drive": "Numbat",
}
TITLE = f"Bilan {WORDS['title']}"
TEXT = (
    f"# Bilan {WORDS['content']}\n\nLe préavis [1], l'indemnité [2].\n\n"
    f"| Pays | Note |\n|---|---|\n| France | {WORDS['cell']} |"
)
UPLOADED = f"Contrat-{WORDS['uploaded']}.pdf"
IN_DRIVE = f"Avenant-{WORDS['in drive']}.pdf"
CONFIDENTIAL = "UPDATE knowledge_bases SET level = %s WHERE id = %s"


def entry(outcome: str, kind: str, reason: str | None, **counts: Any) -> dict[str, Any]:
    sources = 2 if kind == "document" else 0
    return {
        "outcome": outcome,
        "kind": kind,
        "reason": reason,
        "sections": 1,
        "tables": 1,
        "sources": sources,
        "with_sources": True,
    } | counts


def test_every_outcome_is_logged_without_content(
    drive_world: World,
    fake_drive: FakeDrive,
    fake_google: FakeGoogle,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-14 (FR-25, FR-26): one entry per sending, with its outcome and closed details; nothing
    recognizable of the result, of its documents, of the created files, of a token nor of the seal
    anywhere: logs at DEBUG, errors, audit log, tables. Globex sees none of Acme's entries."""
    world = drive_world
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    world.connect_drive(world.carole)
    uploaded = world.indexed_document(world.contrats, ["Le préavis"], name=UPLOADED)
    document, file = drive_document(world, mount, IN_DRIVE, "L'indemnité")
    authorize_export(world, world.carole)
    run = finished_run(world, world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    seals: list[str] = []
    errors: list[str] = []

    def send(kind: str) -> Any:
        result = final(run, TEXT, [cited(1, uploaded, UPLOADED), cited(2, document, IN_DRIVE)])
        seals.append(result["seal"])
        response = carole.post(f"{RUNS}/{run.id}/exports", json=sending(result, kind, title=TITLE))
        if response.status_code != 201:
            errors.append(f"{response.text} {response.headers!r}")
        return response

    assert send("document").status_code == 201
    assert send("spreadsheet").status_code == 201
    for fault in ({"kind": "refused", "reason": "storageQuotaExceeded"}, {"kind": "network"}):
        fake_drive.fail(operation="files.create", times=1, **fault)  # type: ignore[arg-type]
        send("document")
    fake_drive.fail("timeout", operation="spreadsheets.create", times=1, seconds=21)
    assert code_of(send("spreadsheet")) == (503, "export_uncertain")
    world.execute(world.acme, CONFIDENTIAL, "confidential", world.contrats.id)
    assert code_of(send("document")) == (409, "result_confidential")
    world.execute(world.acme, CONFIDENTIAL, "standard", world.contrats.id)
    fake_drive.item(file.id).lost_by.add(world.carole.email)
    world.clock.advance(minutes=6)  # the frank answers of Google are kept five minutes
    assert code_of(send("spreadsheet")) == (409, "result_access_lost")

    assert journal(world) == [
        {"actor": world.carole.id, "target_id": str(run.workflow.id)} | e
        for e in (
            entry("success", "document", None),
            entry("success", "spreadsheet", None),
            entry("error", "document", "export_refused"),
            entry("error", "document", "export_unreachable"),
            entry("error", "spreadsheet", "export_uncertain"),
            entry("denied", "document", "result_confidential"),
            entry("denied", "spreadsheet", "result_access_lost"),
        )
    ]
    shown = world.client_as(world.alice, world.acme).get("/api/organization/audit").json()
    mine = [e for e in shown["items"] if e["action"] == "workflow_run.result_exported"]
    assert len(mine) == 7
    elsewhere = world.client_as(world.gina, world.globex).get("/api/organization/audit").json()
    assert [e for e in elsewhere["items"] if e["action"].startswith("workflow_run.")] == []
    assert journal(world, world.globex) == []

    # Everything that must be found nowhere, with the words of the result.
    files = created(world)
    assert len(files) == 2
    secrets = dict(WORDS)
    for n, done in enumerate(files):
        secrets[f"file {n}"] = done.file_id
        secrets[f"link {n}"] = f"docs.google.com/{done.kind}/d/{done.file_id}"
    for n, seal in enumerate(dict.fromkeys(seals)):
        secrets[f"seal {n}"] = seal
    tokens = fake_google.issued_secrets()
    assert len(tokens) >= 3  # the two refresh tokens, and access tokens
    secrets |= {f"token {n}": token for n, token in enumerate(tokens)}
    assert words_in("\n".join(errors), secrets) == set()
    assert_no_content(world, caplog, secrets)
    assert {"forge.drive", "sqlalchemy.engine.Engine"} <= {r.name for r in caplog.records}
    assert words_in(json.dumps(mine, default=str), secrets) == set()

    world.close()  # the applications' sessions end: Postgres's counts are final
    contexts = [
        (person.id, person.email, organization_id)
        for person in world.people.values()
        for organization_id in (None, *world.organizations.values())
    ]
    found = read_every_context(contexts)
    live = live_row_counts(world.conn)
    assert set(found) == set(tables.metadata.tables) == set(live) - MIGRATION_TOOL_TABLES
    assert {k: v for k, v in unseen_rows(found, live).items() if k in found} == {}
    kept: dict[str, set[str]] = {kind: set() for kind in secrets}
    for table, texts in found.items():
        for kind in words_in("\n".join(texts.values()), secrets):
            kept[kind].add(table)
    assert len(found["result_exports"]) == 5  # one row per sending that reached the last step
    assert kept == {kind: set() for kind in secrets} | {
        # The names of the documents stay where they were indexed (`search_vector`: spec 007).
        "uploaded": {"documents", "chunks"},
        "in drive": {"documents", "chunks", "drive_items"},
    }
