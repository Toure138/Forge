"""Mail workflow approvals are bounded to the launcher and the current rights (T016)."""

import pytest

from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, data_of, events_of, rows
from tests.api.test_mail_connection import CONNECTION, authorize_mail
from tests.api.test_mail_launch import launch, set_mode, setup
from tests.api.test_workflow_launch import preview, refused
from tests.api.workflow import RUNS
from tests.fakes.gmail import GmailMessage


def waiting(world, google):
    alice, carole, workflow, models = setup(world)
    models.default = writer
    set_mode(alice, "standard")
    account = world.google_account(world.carole)
    assert authorize_mail(carole, google, account) == "connected"
    for i in range(2):
        google.gmail.add(
            account,
            GmailMessage(
                f"private-id-{i}",
                world.now,
                f"sender-{i}@example.test",
                f"contrat Acme {i}",
                "contrat Acme : trois mois",
                labels=("INBOX", "UNREAD"),
            ),
        )
    response = launch(carole, workflow, preview(carole, workflow, GEMINI))
    events = events_of(response)
    assert [name for name, _ in events][-2:] == ["approval", "done"], events
    shown = data_of(events, "approval")
    assert shown["approval"]["kind"] == "emails"
    assert len(shown["approval"]["emails"]) == 2
    assert not models.received
    return alice, carole, shown, models


def full(google):
    return [
        request for request in google.gmail.requests if request.url.params.get("format") == "full"
    ]


def approve(carole, shown, emails=None):
    if emails is None:
        emails = shown["approval"]["emails"]
    return carole.post(
        f"{RUNS}/{shown['run_id']}/approve",
        json={
            "step_index": shown["step_index"],
            "document_ids": [e["email_id"] for e in emails],
        },
    )


def test_list_then_only_kept_emails_read(drive_world, fake_google):
    world = drive_world
    _, carole, shown, models = waiting(world, fake_google)
    assert not full(fake_google)
    (row,) = rows(world, "workflow_runs", world.carole)
    assert row["emails_found"] == 2 and row["emails_kept"] is None
    assert "private-id-" not in str(row["pending"])
    before = len(fake_google.gmail.requests)
    again = carole.get(f"{RUNS}/{shown['run_id']}").json()
    assert again["approval"]["emails"] == shown["approval"]["emails"]
    assert len(fake_google.gmail.requests) == before + 2
    kept = shown["approval"]["emails"][:1]
    response = approve(carole, shown, kept)
    assert response.status_code == 200
    assert models.received
    assert len(full(fake_google)) == 1
    (row,) = rows(world, "workflow_runs", world.carole)
    assert row["emails_kept"] == 1


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("withdraw", "mail_not_authorized"),
        ("off", "mail_disabled"),
        ("confidential", "model_not_allowed"),
    ],
)
def test_rights_rechecked_at_approval(drive_world, fake_google, change, code):
    world = drive_world
    alice, carole, shown, models = waiting(world, fake_google)
    if change == "withdraw":
        assert carole.delete(CONNECTION).status_code == 204
    else:
        set_mode(alice, change)
    response = approve(carole, shown)
    assert response.status_code == 409
    assert refused(response) == (409, code)
    assert not full(fake_google) and not models.received
    (row,) = rows(world, "workflow_runs", world.carole)
    assert row["ended_reason"] == code and row["pending"] is None
    assert all(r["spent_micros"] == 0 for r in rows(world, "spending_reservations", world.carole))


def test_refused_token_to_renew(drive_world, fake_google):
    world = drive_world
    _, carole, shown, models = waiting(world, fake_google)
    fake_google.gmail.fail("full", 403)
    events = events_of(approve(carole, shown))
    assert data_of(events, "error")["code"] == "mail_not_authorized"
    assert carole.get(CONNECTION).json()["status"] == "reconnect_required"
    assert not models.received
