"""A mail result can be exported only with current standard mail access (T018)."""

import pytest

from tests.api.analyst import data_of, events_of
from tests.api.result_exports import authorize_export, created, creation_requests, sending
from tests.api.test_mail_connection import CONNECTION
from tests.api.test_mail_runs import approve, waiting
from tests.api.test_workflow_launch import refused
from tests.api.workflow import RUNS


def finished(world, google):
    alice, carole, shown, _ = waiting(world, google)
    authorize_export(world, world.carole)
    final = data_of(events_of(approve(carole, shown)), "final")
    assert final["source"] == "mail" and final["email_sources"]
    return alice, carole, f"{RUNS}/{shown['run_id']}/exports", final


def test_standard_mail_export(drive_world, fake_google):
    world = drive_world
    _, carole, url, final = finished(world, fake_google)
    before = len(fake_google.gmail.requests)
    assert carole.get(f"{url}/check").json() == {
        "allowed": True,
        "reason": None,
        "authorized": True,
    }
    response = carole.post(url, json=sending(final))
    assert response.status_code == 201, response.text
    (doc,) = created(world)
    assert doc.html
    for email in final["email_sources"]:
        assert email["subject"] in doc.html and email["sender"] in doc.html
    assert "private-id-" not in doc.html
    assert len(fake_google.gmail.requests) == before


@pytest.mark.parametrize("change", ["off", "confidential", "withdrawn"])
def test_mail_export_access_lost(drive_world, fake_google, change):
    world = drive_world
    alice, carole, url, final = finished(world, fake_google)
    if change == "withdrawn":
        assert carole.delete(CONNECTION).status_code == 204
    else:
        assert alice.put("/api/organization/mail-access", json={"mode": change}).status_code == 200
    assert carole.get(f"{url}/check").json() == {
        "allowed": False,
        "reason": "result_access_lost",
        "authorized": True,
    }
    assert refused(carole.post(url, json=sending(final))) == (409, "result_access_lost")
    assert not creation_requests(world)
