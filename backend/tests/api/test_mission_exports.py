"""The result of a Mission in Google Docs or Sheets (spec 044, T016; plan P12; FR-8; AC-5): a
confirmation for each file, and nothing that came from a confidential source, whatever became of
it since."""

import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest

from app.api import mission_runs
from app.schemas.missions import MissionView
from tests.api.analyst import data_of
from tests.api.missions import code
from tests.api.result_exports import (
    authorize_export,
    created,
    creation_requests,
    journal,
    sendings,
)
from tests.api.services import TOOL, YES, ServiceDesk
from tests.api.test_mail_connection import CONNECTION as MAIL_CONNECTION
from tests.api.test_tool_server_admin import SERVERS
from tests.db.conftest import set_context
from tests.factories import World, _transaction
from tests.fakes.google import FakeGoogle

SUBJECT = "Relance Durand"
SETTING = "/api/organization/result-export"


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle, monkeypatch: Any) -> ServiceDesk:
    monkeypatch.setattr(mission_runs, "SENDING_POLL", 0.02)
    found = ServiceDesk(drive_world, fake_google, confidential_model=True)
    authorize_export(drive_world, drive_world.carole)
    return found


def path_of(desk: ServiceDesk) -> str:
    row = desk.row
    return f"/api/conversations/{row['conversation_id']}/messages/{row['message_id']}/exports"


def body(kind: str = "document", **more: Any) -> dict[str, Any]:
    given = {"kind": kind, "title": "Bilan", "with_sources": True}
    return given | {"confirmation_id": str(uuid.uuid4())} | more


def on_the_mail(desk: ServiceDesk) -> dict[str, Any]:
    desk.open_mail(SUBJECT)
    final: dict[str, Any] = data_of(desk.play(YES), "final")
    assert final["ending"] == "complete"
    return final


def test_each_file_has_its_own_confirmation(desk: ServiceDesk) -> None:
    """The end of the Mission creates nothing, whatever its plan wished; one confirmation gives one
    file, the same one again gives none. The subject is read at Google for the file, and is neither
    in the row nor in the journal."""
    desk.more = {"deposit": "document"}
    desk.open_mail(SUBJECT)
    shown = desk.plan()
    MissionView.model_validate(shown)
    assert shown["deposit"] == "document"
    data_of(desk.play(YES, mission=shown), "final")
    assert creation_requests(desk.world) == []

    path = path_of(desk)
    assert desk.carole.get(f"{path}/check").json() == {
        "allowed": True,
        "reason": None,
        "authorized": True,
    }
    asked = body()
    response = desk.carole.post(path, json=asked)
    assert response.status_code == 201, response.text
    (doc,) = created(desk.world)
    assert response.json()["url"].endswith(f"/{doc.file_id}/edit")
    assert (doc.kind, doc.title, doc.account) == ("document", "Bilan", desk.world.carole.email)
    assert doc.html is not None and SUBJECT in doc.html

    assert code(desk.carole.post(path, json=asked)) == (409, "result_export_in_progress")
    assert desk.carole.post(path, json=body(with_sources=False)).status_code == 201
    assert len(created(desk.world)) == 2
    without = created(desk.world)[1].html
    assert without is not None and SUBJECT not in without

    mission = desk.row
    first, second = sendings(desk.world)
    assert (first["mission_id"], first["run_id"], first["outcome"]) == (
        mission["id"],
        None,
        "created",
    )
    assert second["mission_id"] == mission["id"]
    entries = journal(desk.world)
    assert [(e["outcome"], e["target_id"], e["kind"]) for e in entries] == [
        ("success", "mission", "document"),
        ("denied", "mission", "document"),
        ("success", "mission", "document"),
    ]
    assert SUBJECT not in json.dumps([entries, sendings(desk.world)], default=str)


def relabel(desk: ServiceDesk) -> None:
    """What the run keeps once a confidential source was read, a revision included."""
    world, row = desk.world, desk.row
    with _transaction(world.conn):
        set_context(world.conn, org=world.acme, user=world.carole.id)
        done = world.conn.execute(
            "UPDATE missions SET label = 'private_confidential' WHERE id = %s", (row["id"],)
        )
        assert done.rowcount == 1


def confidential_base(desk: ServiceDesk) -> None:
    world = desk.world
    world.execute(
        world.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        world.contrats.id,
    )


def disconnected(desk: ServiceDesk) -> None:
    assert desk.carole.delete(MAIL_CONNECTION).status_code == 204


def setting_off(desk: ServiceDesk) -> None:
    assert desk.alice.put(SETTING, json={"enabled": False}).status_code == 200


def deleted(desk: ServiceDesk) -> None:
    """Google does not give the email any more: what the result says of it cannot be checked."""
    world = desk.world
    desk.google.gmail.remove(
        world.google_account(world.carole), f"private-id-{world.carole.email[:3]}-0"
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (relabel, "result_confidential"),
        (confidential_base, "result_confidential"),
        (lambda desk: desk.set_mail("confidential"), "result_confidential"),
        (lambda desk: desk.set_mail("off"), "result_access_lost"),
        (disconnected, "result_access_lost"),
        (setting_off, "result_export_disabled"),
        (deleted, "result_access_lost"),
    ],
)
def test_what_is_never_sent(
    desk: ServiceDesk, change: Callable[[ServiceDesk], Any], reason: str
) -> None:
    """AC-5: what a source is now counts, and what it was when the result was written."""
    on_the_mail(desk)
    change(desk)
    path = path_of(desk)
    if change is not deleted:  # Google is only asked once the person confirmed
        shown = desk.carole.get(f"{path}/check").json()
        assert (shown["allowed"], shown["reason"]) == (False, reason)
    assert code(desk.carole.post(path, json=body()))[1] == reason
    assert creation_requests(desk.world) == []
    assert [e["reason"] for e in journal(desk.world)] == [reason]


def test_the_answer_of_a_confidential_server_stays(desk: ServiceDesk) -> None:
    desk.open_server("confidential")
    desk.tasks = TOOL
    final = data_of(desk.play(), "final")
    assert final["ending"] == "complete"
    assert code(desk.carole.post(path_of(desk), json=body()))[1] == "result_confidential"
    assert creation_requests(desk.world) == []


def test_a_server_withdrawn_since(desk: ServiceDesk) -> None:
    server = desk.open_server()
    desk.tasks = TOOL
    data_of(desk.play(), "final")
    assert desk.carole.get(f"{path_of(desk)}/check").json()["allowed"] is True
    assert desk.alice.delete(f"{SERVERS}/{server}").status_code == 204
    assert code(desk.carole.post(path_of(desk), json=body()))[1] == "result_access_lost"
    assert creation_requests(desk.world) == []


def test_a_sheet_needs_a_table(desk: ServiceDesk) -> None:
    """And it is this Mission that is sent, among the others of the person."""
    on_the_mail(desk)
    first = path_of(desk)
    data_of(desk.play(YES), "final")
    assert desk.carole.get(f"{first}/check").json()["allowed"] is True
    refused = desk.carole.post(path_of(desk), json=body("spreadsheet"))
    assert code(refused) == (422, "result_has_no_table")
    assert creation_requests(desk.world) == []


def test_only_its_author(desk: ServiceDesk) -> None:
    on_the_mail(desk)
    path = path_of(desk)
    world = desk.world
    for person, org in (
        (world.eve, world.acme),
        (world.alice, world.acme),
        (world.gina, world.globex),
    ):
        client = world.client_as(person, org)
        assert client.get(f"{path}/check").status_code == 404
        assert client.post(path, json=body()).status_code == 404
    assert creation_requests(world) == []
