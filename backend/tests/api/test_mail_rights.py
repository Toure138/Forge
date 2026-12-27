"""Mail grants and run data belong entirely to the launcher (T019)."""

from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, data_of, events_of
from tests.api.test_drive_connection import personal_rows
from tests.api.test_mail_connection import CONNECTION, START, authorize_mail
from tests.api.test_mail_launch import launch, set_mode, setup
from tests.api.test_mail_runs import approve
from tests.api.test_workflow_launch import preview
from tests.api.workflow import RUNS, WORKFLOWS
from tests.fakes.gmail import GmailMessage


def shared(world, google):
    alice, carole, workflow, models = setup(world, shared=True)
    models.default = writer
    set_mode(alice, "standard")
    eve = world.client_as(world.eve, world.acme)
    for client, person, subject in ((eve, world.eve, "OWNER"), (carole, world.carole, "LAUNCHER")):
        account = world.google_account(person)
        assert authorize_mail(client, google, account) == "connected"
        google.gmail.add(
            account,
            GmailMessage(
                f"private-{subject}",
                world.now,
                f"{subject}@example.test",
                f"contrat Acme {subject}",
                "contrat Acme",
            ),
        )
    shown = data_of(
        events_of(launch(carole, workflow, preview(carole, workflow, GEMINI))), "approval"
    )
    return alice, carole, eve, shown


def test_shared_workflow_uses_launcher_authorization(drive_world, fake_google):
    world = drive_world
    _, carole, _, shown = shared(world, fake_google)
    emails = shown["approval"]["emails"]
    assert [email["subject"] for email in emails] == ["contrat Acme LAUNCHER"]
    result = data_of(events_of(approve(carole, shown)), "final")
    assert result["email_sources"]
    assert carole.get(f"{RUNS}/{shown['run_id']}/email-sources/1").json()["status"] == "available"
    for request in fake_google.gmail.requests:
        token = request.headers["authorization"].removeprefix("Bearer ")
        info = fake_google.issued_info(token)
        assert info is not None and info.account.sub == world.carole.google_sub
    assert "OWNER" not in str(result)


def test_others_see_nothing(drive_world, fake_google):
    world = drive_world
    alice, carole, eve, shown = shared(world, fake_google)
    gina = world.client_as(world.gina, world.globex)
    for client in (alice, eve, gina):
        for suffix in ("", "/sources/1", "/email-sources/1"):
            assert client.get(f"{RUNS}/{shown['run_id']}{suffix}").status_code == 404
        assert shown["run_id"] not in client.get(WORKFLOWS).text
    data_of(events_of(approve(carole, shown)), "final")
    for client in (alice, eve, gina):
        assert client.get(f"{RUNS}/{shown['run_id']}/email-sources/1").status_code == 404


def test_authorization_invisible_and_unusable(drive_world, fake_google):
    world = drive_world
    alice, _, _, _ = shared(world, fake_google)
    gina = world.client_as(world.gina, world.globex)
    for client, person in ((alice, world.alice), (gina, world.gina)):
        assert client.get(CONNECTION).json()["status"] == "none"
        assert not personal_rows(world, person, "gmail_connections")
        assert "LAUNCHER@example.test" not in client.get("/api/organization").text
    assert "private-LAUNCHER" not in str(world.audit(world.acme))
    assert "private-LAUNCHER" not in str(world.audit(world.globex))


def test_guest_cannot_authorize(drive_world, fake_google):
    world = drive_world
    guest = world.client_as(world.dave, world.acme)
    assert guest.get(CONNECTION).json()["can_connect"] is False
    assert guest.post(START).status_code == 403
    assert not fake_google.requests
    assert not personal_rows(world, world.dave, "gmail_connections")
    for person in (world.alice, world.bob, world.carole, world.eve):
        client = world.client_as(person, world.acme)
        assert client.get(CONNECTION).json()["can_connect"] is True
