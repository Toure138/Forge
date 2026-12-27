"""Mail sources are sealed headers and opaque references, read again on opening (T017)."""

import pytest

from tests.api.analyst import data_of, events_of, rows
from tests.api.test_mail_connection import CONNECTION
from tests.api.test_mail_runs import approve, full, waiting
from tests.api.workflow import RUNS


@pytest.mark.parametrize("removed", ["deleted", "withdrawn", "disabled"])
def test_mail_sources(drive_world, fake_google, removed):
    world = drive_world
    alice, carole, shown, _ = waiting(world, fake_google)
    kept = shown["approval"]["emails"][:1]
    result = data_of(events_of(approve(carole, shown, kept)), "final")
    assert result["source"] == "mail" and result["citations"] == []
    assert result["seal"]
    sources = result["email_sources"]
    assert sources and sources[0]["email_id"] == kept[0]["email_id"]
    assert sources[0]["subject"] == kept[0]["subject"]
    assert sources[0]["sender"] == kept[0]["sender"]
    assert sources[0]["date"] == kept[0]["date"]
    assert "private-id-" not in str(result)
    (row,) = rows(world, "workflow_runs", world.carole)
    assert row["citations"] and row["pending"] is None
    assert all(set(c) == {"chunk_id", "email_id", "ref"} for c in row["citations"])
    assert "private-id-" not in str(row["citations"])
    url = f"{RUNS}/{shown['run_id']}/email-sources/1"
    before = len(full(fake_google))
    available = carole.get(url)
    assert available.status_code == 200 and available.json()["status"] == "available"
    assert available.json()["source"]["subject"] == kept[0]["subject"]
    assert len(full(fake_google)) == before + 1
    assert "private-id-" not in available.text
    eve = world.client_as(world.eve, world.acme)
    assert eve.get(url).status_code == 404
    assert carole.get(f"{RUNS}/{shown['run_id']}/sources/1").status_code == 404
    if removed == "withdrawn":
        assert carole.delete(CONNECTION).status_code == 204
    elif removed == "disabled":
        assert alice.put("/api/organization/mail-access", json={"mode": "off"}).status_code == 200
    else:
        account = world.google_account(world.carole)
        message_id = "private-id-" + kept[0]["subject"][-1]
        fake_google.gmail.remove(account, message_id)
    response = carole.get(url)
    assert response.status_code == 200
    assert response.json() == {"status": "unavailable", "source": None}
