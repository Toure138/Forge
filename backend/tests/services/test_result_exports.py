"""The service of the sending of a result: its checks in the order of the plan (spec 022, T012;
plan P3, P7; FR-5, FR-6, FR-9, FR-12, FR-13; AC-4, AC-6, AC-7, AC-8, service side).

`services/result_exports.send` is reached through its route, which gives it the application's
Google (the fake Drive of `drive_world`), its seal key and its clock: each check is seen refusing
while every later one would refuse too, then put right, so that the next one answers. No refusal
reaches Google: the fake records no creation. The titles of the sources come from the database,
never from what the page sends.
"""

import uuid

import pytest

from app.services import export_content
from tests.api.result_exports import (
    RUNS,
    authorize_export,
    cited,
    code_of,
    created,
    creation_requests,
    final,
    finished_run,
    journal,
    sending,
)
from tests.db.conftest import insert, org_row, set_context
from tests.factories import World, _transaction

NO_TABLE = "# Bilan\n\nLe préavis est de trois mois [1]."
SECRET_DOCUMENT = "Contrat-secret-Lambert.pdf"


def test_checks_in_the_order_of_the_plan(drive_world: World) -> None:
    """P3, steps 2 to 9: every refusal before any call to Google, in this order; each one logged
    `denied` with its code (a run that is not hers is not: it does not exist for her)."""
    world = drive_world
    eve = world.client_as(world.eve, world.acme)
    document = world.indexed_document(
        world.contrats, ["Préavis de trois mois"], name=SECRET_DOCUMENT
    )
    run = finished_run(world, world.eve, [world.contrats])
    sources = [cited(1, document)]

    # Everything is wrong at first.
    world.execute(
        world.acme,
        "UPDATE organizations SET result_export_enabled = false WHERE id = %s",
        world.acme,
    )
    world.execute(
        world.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        world.contrats.id,
    )
    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        world.contrats.id,
        world.eve.id,
    )
    unfinished = org_row(
        "result_exports", world.acme, world.eve.id, run_id=run.id, started_at=world.now
    )
    with _transaction(world.conn):
        set_context(world.conn, org=world.acme, user=world.eve.id)
        insert(world.conn, "result_exports", unfinished)

    def send(kind: str, text: str, *, sealed: bool = True) -> tuple[int, str]:
        result = final(run, text, sources, sealed=sealed)
        response = eve.post(f"{RUNS}/{run.id}/exports", json=sending(result, kind))
        assert response.status_code != 201, response.text
        assert SECRET_DOCUMENT not in response.text and "Contrats" not in response.text
        return code_of(response)

    # 2. Somebody else's run, a run over without a result, none: as if it did not exist.
    carole_run = finished_run(world, world.carole, [world.contrats])
    empty_run = finished_run(world, world.eve, [world.contrats], status="empty")
    for other, result in ((carole_run, final(carole_run)), (empty_run, final(empty_run))):
        response = eve.post(f"{RUNS}/{other.id}/exports", json=sending(result))
        assert code_of(response) == (404, "workflow_run_not_found")
    missing = eve.post(f"{RUNS}/{uuid.uuid4()}/exports", json=sending(final(run)))
    assert code_of(missing) == (404, "workflow_run_not_found")

    assert send("spreadsheet", NO_TABLE, sealed=False) == (422, "result_not_recognized")  # 3
    assert send("spreadsheet", NO_TABLE) == (403, "result_export_disabled")  # 4
    world.execute(
        world.acme,
        "UPDATE organizations SET result_export_enabled = true WHERE id = %s",
        world.acme,
    )
    assert send("spreadsheet", NO_TABLE) == (422, "result_has_no_table")  # 5
    assert send("document", NO_TABLE) == (409, "result_confidential")  # 6
    world.execute(
        world.acme, "UPDATE knowledge_bases SET level = 'standard' WHERE id = %s", world.contrats.id
    )
    assert send("document", NO_TABLE) == (409, "result_access_lost")  # 7
    world.add_kb_member(world.contrats, world.eve, "reader")
    assert send("document", NO_TABLE) == (409, "export_not_authorized")  # 8
    authorize_export(world, world.eve, status="reconnect_required")
    assert send("document", NO_TABLE) == (409, "export_reconnect_required")
    authorize_export(world, world.eve)
    assert send("document", NO_TABLE) == (409, "result_export_in_progress")  # 9

    assert creation_requests(world) == [] and created(world) == []
    assert [entry["reason"] for entry in journal(world)] == [
        "result_not_recognized",
        "result_export_disabled",
        "result_has_no_table",
        "result_confidential",
        "result_access_lost",
        "export_not_authorized",
        "export_reconnect_required",
        "result_export_in_progress",
    ]
    assert {entry["outcome"] for entry in journal(world)} == {"denied"}

    # An unfinished sending older than two minutes no longer blocks (the process stopped).
    world.clock.advance(minutes=2, seconds=1)
    response = eve.post(f"{RUNS}/{run.id}/exports", json=sending(final(run, NO_TABLE, sources)))
    assert response.status_code == 201, response.text
    assert len(created(world)) == 1


def test_source_titles_come_from_the_database(drive_world: World) -> None:
    """FR-9, AC-6: the section « Sources » names each cited document as the database has it now;
    the name the page sends is never used."""
    world = drive_world
    authorize_export(world, world.eve)
    first = world.indexed_document(world.contrats, ["Préavis"], name="Contrat-cadre.pdf")
    second = world.indexed_document(world.contrats, ["Indemnité"], name="Avenant 2.pdf")
    run = finished_run(world, world.eve, [world.contrats])
    text = "# Bilan\n\nPréavis [1], indemnité [2]."
    result = final(run, text, [cited(1, first, "Faux titre"), cited(2, second, "<b>Autre</b>")])
    eve = world.client_as(world.eve, world.acme)

    response = eve.post(f"{RUNS}/{run.id}/exports", json=sending(result))

    assert response.status_code == 201, response.text
    (doc,) = created(world)
    assert doc.html is not None
    assert "[1] Contrat-cadre.pdf" in doc.html and "[2] Avenant 2.pdf" in doc.html
    assert "Faux titre" not in doc.html and "Autre" not in doc.html
    (entry,) = journal(world)
    assert entry == {
        "outcome": "success",
        "actor": world.eve.id,
        "target_id": str(run.workflow.id),
        "kind": "document",
        "reason": None,
        "sections": 1,
        "tables": 0,
        "sources": 2,
        "with_sources": True,
    }


def test_too_large_is_refused_before_google(
    drive_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = drive_world
    authorize_export(world, world.eve)
    run = finished_run(world, world.eve, [world.contrats])
    monkeypatch.setattr(export_content, "MAX_HTML_BYTES", 100)
    eve = world.client_as(world.eve, world.acme)
    response = eve.post(f"{RUNS}/{run.id}/exports", json=sending(final(run)))
    assert code_of(response) == (422, "result_too_large")
    assert creation_requests(world) == []
    assert [entry["reason"] for entry in journal(world)] == ["result_too_large"]
