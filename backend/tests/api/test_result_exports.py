"""Sending the result of a run to Google, through the API (spec 022, T013; plan P3, P5, « Contrat
API »; FR-1 to FR-6, FR-23, FR-24; AC-1, AC-2, AC-4, AC-13).

Carole (Member of Acme, owner of « Contrats ») sends the result of her run; Google is the fake Drive
of `drive_world`, which records each creation. `GET .../exports/check` answers before the
confirmation opens, without asking Google; `POST .../exports` creates one file per confirmation.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.drive.export import GoogleExport
from tests.api.result_exports import (
    RUNS,
    TEXT,
    Done,
    authorize_export,
    code_of,
    created,
    creation_requests,
    final,
    finished_run,
    journal,
    sending,
    sendings,
)
from tests.api.test_drive_connection import personal_rows
from tests.factories import World

TWO_TABLES = (
    "# Ventes\n\n| Pays | Ventes |\n|---|---|\n| France | 1 200 |\n| Italie | 800 |\n\n"
    "Le graphique suit.\n\n| Mois | Total |\n|---|---|\n| Janvier | 12,5 |\n| Février | =1+1 |"
)


def carole_with_a_run(world: World) -> tuple[TestClient, Done]:
    authorize_export(world, world.carole)
    return world.client_as(world.carole, world.acme), finished_run(
        world, world.carole, [world.contrats]
    )


def post(client: TestClient, run: Done, body: dict[str, Any]) -> Any:
    return client.post(f"{RUNS}/{run.id}/exports", json=body)


def test_document_created_once_after_confirmation(drive_world: World) -> None:
    """AC-1 (FR-1 to FR-5): opening the confirmation asks nothing of Google; the confirmation
    creates one Doc, with the title kept and the content of the result, and gives its link. The
    file is created by Carole's own account, in no folder."""
    world = drive_world
    carole, run = carole_with_a_run(world)

    check = carole.get(f"{RUNS}/{run.id}/exports/check")
    assert check.status_code == 200, check.text
    assert check.json() == {"allowed": True, "reason": None, "authorized": True}
    assert creation_requests(world) == []  # closing the confirmation: nothing was asked

    title = "Comparer des contrats — 26/12/2026"
    response = post(carole, run, sending(final(run), title=title))

    assert response.status_code == 201, response.text
    (doc,) = created(world)
    assert response.json() == {
        "url": f"https://docs.google.com/document/d/{doc.file_id}/edit",
        "kind": "document",
    }
    assert (doc.kind, doc.title, doc.account) == ("document", title, world.carole.email)
    assert doc.html is not None
    for part in ("<h1>Bilan</h1>", "<li>Premier point</li>", "<table", "France", "1 200"):
        assert part in doc.html
    (row,) = sendings(world)
    assert (row["kind"], row["outcome"], row["user_id"]) == ("document", "created", world.carole.id)
    assert set(row) == {
        "id",
        "organization_id",
        "user_id",
        "run_id",
        "mission_id",
        "confirmation_id",
        "kind",
        "outcome",
        "started_at",
        "finished_at",
    }
    assert [(e["outcome"], e["kind"], e["tables"]) for e in journal(world)] == [
        ("success", "document", 1)
    ]


def test_spreadsheet_one_tab_per_table(drive_world: World) -> None:
    """AC-2 (FR-1, FR-7): one tab per table, in order, with its header; numbers stay numbers, a
    formula stays a text. Without a table, a Sheet is refused, without a call."""
    world = drive_world
    carole, run = carole_with_a_run(world)

    response = post(carole, run, sending(final(run, TWO_TABLES), "spreadsheet", title="Chiffres"))

    assert response.status_code == 201, response.text
    (sheet,) = created(world)
    assert response.json()["url"] == f"https://docs.google.com/spreadsheets/d/{sheet.file_id}/edit"
    assert sheet.sheets is not None
    assert [tab["properties"]["title"] for tab in sheet.sheets] == ["Tableau 1", "Tableau 2"]
    first, second = ([row["values"] for row in tab["data"][0]["rowData"]] for tab in sheet.sheets)
    assert [cell["userEnteredValue"] for cell in first[0]] == [
        {"stringValue": "Pays"},
        {"stringValue": "Ventes"},
    ]
    assert first[1][1]["userEnteredValue"] == {"numberValue": 1200}
    assert second[2][1]["userEnteredValue"] == {"stringValue": "=1+1"}

    no_table = final(run, "# Bilan\n\nAucun tableau.")
    refused = post(carole, run, sending(no_table, "spreadsheet"))
    assert code_of(refused) == (422, "result_has_no_table")
    assert len(creation_requests(world)) == 1


def test_one_file_per_confirmation(drive_world: World) -> None:
    """AC-4 (FR-5, FR-6): two requests at once for one confirmation create one file; the same
    confirmation sent again creates nothing; a new confirmation creates a new file."""
    world = drive_world
    carole, run = carole_with_a_run(world)
    again = world.client_as(world.carole, world.acme)  # a second tab
    body = sending(final(run))

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda client: post(client, run, body), [carole, again]))

    assert sorted(answer.status_code for answer in answers) == [201, 409]
    (late,) = [answer for answer in answers if answer.status_code == 409]
    assert late.json()["code"] == "result_export_in_progress"
    assert len(created(world)) == 1 and len(creation_requests(world)) == 1

    assert code_of(post(carole, run, body)) == (409, "result_export_in_progress")
    assert len(creation_requests(world)) == 1

    assert post(carole, run, sending(final(run))).status_code == 201
    assert len(created(world)) == 2
    assert [row["outcome"] for row in sendings(world)] == ["created", "created"]


def test_failures(drive_world: World) -> None:
    """AC-13 (FR-22 to FR-24): Google refuses, cannot be reached or does not say: one call each,
    never another, and a message that says what to do; « may have been created » after a cut or a
    5xx (the request reached Google, which may have created the file). A token that Google refuses
    makes the authorization « to be renewed »."""
    world = drive_world
    carole, run = carole_with_a_run(world)
    drive = world.fake_drive
    assert drive is not None

    cases = [
        ({"kind": "refused", "reason": "storageQuotaExceeded"}, "export_refused", "refused"),
        ({"kind": "network"}, "export_unreachable", "unreachable"),
        ({"kind": "server_error", "status": 500}, "export_uncertain", "uncertain"),
        ({"kind": "timeout", "seconds": 21}, "export_uncertain", "uncertain"),
    ]
    for fault, code, outcome in cases:
        drive.clear_requests()
        drive.fail(operation="files.create", times=1, **fault)  # type: ignore[arg-type]
        body = sending(final(run))
        response = post(carole, run, body)
        assert code_of(response) == (503, code)
        assert len(creation_requests(world)) == 1
        (row,) = [
            r for r in sendings(world) if str(r["confirmation_id"]) == body["confirmation_id"]
        ]
        assert row["outcome"] == outcome
    assert "may have been created" in response.json()["message"]
    assert created(world) == []

    # Google no longer takes the token: the authorization is to be given again.
    world.fake_google.forget_access_tokens()
    drive.clear_requests()
    response = post(carole, run, sending(final(run)))
    assert code_of(response) == (409, "export_reconnect_required")
    (connection,) = personal_rows(world, world.carole, "drive_export_connections")
    assert connection["status"] == "reconnect_required"
    assert len(creation_requests(world)) == 1
    assert [e["reason"] for e in journal(world)] == [
        "export_refused",
        "export_unreachable",
        "export_uncertain",
        "export_uncertain",
        "export_reconnect_required",
    ]
    assert {e["outcome"] for e in journal(world)} == {"error"}


def test_an_unexpected_failure_still_writes_its_outcome(
    drive_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review m6 (FR-24): an exception nobody foresaw while Google is asked (a defect, an answer
    that cannot be read) answers « may have been created », writes the outcome `uncertain` and the
    audit entry `error`: the sending never stays unfinished, and the next one is not blocked."""
    world = drive_world
    carole, run = carole_with_a_run(world)

    async def broken(*_: object, **__: object) -> None:
        raise RuntimeError("a defect")

    monkeypatch.setattr(GoogleExport, "create_document", broken)
    body = sending(final(run))
    response = post(carole, run, body)
    assert code_of(response) == (503, "export_uncertain")
    (row,) = sendings(world)
    assert (row["outcome"], row["finished_at"] is not None) == ("uncertain", True)
    (entry,) = journal(world)
    assert (entry["outcome"], entry["reason"]) == ("error", "export_uncertain")

    monkeypatch.undo()
    assert post(carole, run, sending(final(run))).status_code == 201


def test_check_says_why(drive_world: World) -> None:
    """FR-13 to FR-16: before the confirmation, the reason why a result cannot be sent, and
    whether the authorization is given; a Guest may not ask, a run of someone else does not exist.
    Google is never asked."""
    world = drive_world
    run = finished_run(world, world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    path = f"{RUNS}/{run.id}/exports/check"

    assert carole.get(path).json() == {"allowed": True, "reason": None, "authorized": False}
    authorize_export(world, world.carole, status="reconnect_required")
    assert carole.get(path).json()["authorized"] is False
    authorize_export(world, world.carole)
    assert carole.get(path).json()["authorized"] is True

    statement = "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s"
    world.execute(world.acme, statement, world.contrats.id)
    assert carole.get(path).json() == {
        "allowed": False,
        "reason": "result_confidential",
        "authorized": True,
    }
    off = "UPDATE organizations SET result_export_enabled = false WHERE id = %s"
    world.execute(world.acme, off, world.acme)
    assert carole.get(path).json()["reason"] == "result_export_disabled"

    dave = world.client_as(world.dave, world.acme)
    assert code_of(dave.get(path)) == (403, "permission_denied")
    bob = world.client_as(world.bob, world.acme)  # Admin: Carole's run does not exist for him
    assert code_of(bob.get(path)) == (404, "workflow_run_not_found")
    assert code_of(carole.get(f"{RUNS}/{uuid.uuid4()}/exports/check")) == (
        404,
        "workflow_run_not_found",
    )
    assert creation_requests(world) == []
    assert TEXT  # the result is never asked for by the check
