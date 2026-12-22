"""No log of any kind keeps a secret nor a name of Drive (spec 006, T056; FR-5, FR-56, FR-58;
AC-59)."""

import json
import logging

import pytest

from tests.api.test_drive_audit import drive_story, secrets_in
from tests.api.test_drive_connection import come_back, connect, logged_by_the_platform, start
from tests.conftest import DRIVE_TEST_SETTINGS
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.google import FakeGoogle


def test_no_secret_nor_name_in_any_log(
    drive_world: World,
    fake_drive: FakeDrive,
    fake_google: FakeGoogle,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-59: the story of `test_drive_audit` (mounting, synchronizations, reading, refusals,
    failures, suspension, taking over, unmounting) and refused authorizations, everything that
    comes from Drive, every question and every token recognizable: none of it is in the platform's
    log, the technical logs, the audit and usage log, nor the errors sent to the client."""
    world = drive_world
    caplog.set_level(logging.INFO)
    caplog.set_level(logging.DEBUG, logger="forge")
    story = drive_story(world, fake_drive, fake_google)

    # Refused authorizations: another account, an error made up by the browser, a replay.
    carole = world.client_as(world.carole, world.acme)
    assert connect(carole, fake_google, world.google_account(world.eve)) == "wrong_account"
    made_up = {"error": "zorglub-quetzal", "state": "ya29.wombat"}
    for params in (made_up, {"code": "4/xylophone", "state": "ornitho"}):
        start(carole)
        story.refusals.append(come_back(carole, params))
    story.refusals.append(come_back(carole, made_up))

    logs = logged_by_the_platform(caplog)
    names = {record.name for record in caplog.records}
    assert {"forge.drive", "forge.security", "forge.ingestion"} <= names
    organizations = (world.acme, world.globex)
    audited = json.dumps([world.audit(org) for org in organizations], default=str)
    sent = "\n".join(f"{r.text} {r.headers!r}" for r in story.refusals)
    assert [response.status_code < 400 for response in story.refusals].count(False) >= 6
    keys = [str(value) for name, value in DRIVE_TEST_SETTINGS.items() if "key" in name]
    tokens = [*fake_google.issued_secrets(), *keys]
    assert len(tokens) > 10
    for text in (logs, audited, sent):
        assert secrets_in(text) == []
        assert [token for token in tokens if token in text] == []
