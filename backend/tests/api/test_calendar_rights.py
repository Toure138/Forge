"""Who sees what of a run on a calendar, what stops it, and the sending of its result
(spec 029, T010, AC-8 and AC-9)."""

import pytest

from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, data_of, events_of, rows
from tests.api.result_exports import authorize_export, created, creation_requests, sending
from tests.api.test_calendar_connection import (
    CONNECTION,
    START,
    authorize_calendar,
)
from tests.api.test_calendar_runs import event, keep, set_mode, setup, waiting
from tests.api.test_drive_connection import personal_rows
from tests.api.test_mail_launch import launch
from tests.api.test_workflow_launch import preview, refused
from tests.api.workflow import RUNS, WORKFLOWS
from tests.fakes.calendar import EVENTS_PATH


def shared(world, google):
    """A workflow of Eve, launched by Carole; each has a calendar and an authorization."""
    alice, carole, workflow, models = setup(world, shared=True)
    models.default = writer
    set_mode(alice, "standard")
    eve = world.client_as(world.eve, world.acme)
    for client, person, whose in ((eve, world.eve, "OWNER"), (carole, world.carole, "LAUNCHER")):
        account = world.google_account(person)
        assert authorize_calendar(client, google, account) == "connected"
        google.calendar.add(account, event(world, 1, summary=f"Point Acme {whose}"))
    shown = data_of(
        events_of(launch(carole, workflow, preview(carole, workflow, GEMINI))), "approval"
    )
    return alice, carole, eve, shown


def test_only_the_calendar_of_the_launcher(drive_world, fake_google):
    world = drive_world
    _, carole, _, shown = shared(world, fake_google)
    assert [e["title"] for e in shown["approval"]["events"]] == ["Point Acme LAUNCHER"]
    final = data_of(events_of(keep(carole, shown)), "final")
    assert final["event_sources"] and "OWNER" not in str(final)
    for request in fake_google.calendar.requests:
        assert request.method == "GET" and request.url.path.startswith(EVENTS_PATH)
        info = fake_google.issued_info(request.headers["authorization"].removeprefix("Bearer "))
        assert info is not None and info.account.sub == world.carole.google_sub


def test_nobody_else_sees_anything(drive_world, fake_google):
    """AC-8: neither the administrators, nor the owner of the workflow, nor another organization."""
    world = drive_world
    alice, carole, eve, shown = shared(world, fake_google)
    others = [alice, world.client_as(world.bob, world.acme), eve]
    others.append(world.client_as(world.gina, world.globex))
    run = f"{RUNS}/{shown['run_id']}"

    def nothing():
        for client in others:
            for path in (run, f"{run}/sources/1", f"{run}/email-sources/1"):
                assert client.get(path).status_code == 404
            assert client.get(f"{run}/event-sources/1").status_code == 404
            assert keep(client, shown).status_code == 404
            assert client.post(f"{run}/stop").status_code == 404
            assert shown["run_id"] not in client.get(WORKFLOWS).text

    nothing()
    data_of(events_of(keep(carole, shown)), "final")
    nothing()
    for client, person in ((alice, world.alice), (others[-1], world.gina)):
        assert client.get(CONNECTION).json()["status"] == "none"
        assert not personal_rows(world, person, "calendar_connections")
    told = str(world.audit(world.acme)) + str(world.audit(world.globex))
    assert "LAUNCHER" not in told and "rawid" not in told


def test_a_guest_has_no_access(drive_world, fake_google):
    """AC-9 (FR-15)."""
    world = drive_world
    dave = world.client_as(world.dave, world.acme)
    assert dave.get(CONNECTION).json()["can_connect"] is False
    assert dave.post(START).status_code == 403
    assert not fake_google.requests
    assert not personal_rows(world, world.dave, "calendar_connections")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("withdraw", "calendar_not_authorized"),
        ("off", "calendar_disabled"),
        ("confidential", "model_not_allowed"),
    ],
)
def test_the_rights_are_checked_again(drive_world, fake_google, change, code):
    """AC-9: what changes while the list waits ends the run, and gives its budget back."""
    world = drive_world
    alice, carole, shown, models = waiting(world, fake_google)
    before = len(fake_google.calendar.requests)
    if change == "withdraw":
        assert carole.delete(CONNECTION).status_code == 204
    else:
        set_mode(alice, change)
    assert refused(keep(carole, shown)) == (409, code)
    assert len(fake_google.calendar.requests) == before and not models.received
    (row,) = rows(world, "workflow_runs", world.carole)
    assert row["ended_reason"] == code and row["pending"] is None
    held = rows(world, "spending_reservations", world.carole)
    assert held and all(r["spent_micros"] == 0 for r in held)


def test_an_authorization_that_google_refuses(drive_world, fake_google):
    world = drive_world
    _, carole, shown, models = waiting(world, fake_google)
    fake_google.calendar.fail("get", 403)
    assert data_of(events_of(keep(carole, shown)), "error")["code"] == "calendar_not_authorized"
    assert carole.get(CONNECTION).json()["status"] == "reconnect_required"
    assert not models.received


@pytest.mark.parametrize("change", [None, "off", "confidential", "withdrawn"])
def test_the_sending_of_a_result(drive_world, fake_google, change):
    """FR-16: to Google Docs on the standard level only, with an access that still stands."""
    world = drive_world
    alice, carole, shown, _ = waiting(world, fake_google)
    authorize_export(world, world.carole)
    final = data_of(events_of(keep(carole, shown)), "final")
    url = f"{RUNS}/{shown['run_id']}/exports"
    before = len(fake_google.calendar.requests)
    if change == "withdrawn":
        assert carole.delete(CONNECTION).status_code == 204
    elif change is not None:
        set_mode(alice, change)
    checked = carole.get(f"{url}/check").json()
    response = carole.post(url, json=sending(final))
    assert len(fake_google.calendar.requests) == before
    if change is None:
        assert checked == {"allowed": True, "reason": None, "authorized": True}
        assert response.status_code == 201, response.text
        (doc,) = created(world)
        assert doc.html and "rawid" not in doc.html
        assert all(source["title"] in doc.html for source in final["event_sources"])
    else:
        assert checked == {"allowed": False, "reason": "result_access_lost", "authorized": True}
        assert refused(response) == (409, "result_access_lost")
        assert not creation_requests(world)
