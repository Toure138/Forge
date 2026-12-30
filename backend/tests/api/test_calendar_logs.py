"""No content of a calendar, raw identifier or grant appears in the logs or in what is stored
(spec 029, T011, AC-10)."""

import asyncio
import logging

import pytest

from app.ingestion.workflow_expiry import expire_one
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, data_of, events_of, rows
from tests.api.test_calendar_connection import authorize_calendar
from tests.api.test_calendar_runs import calendar_search, event, keep, set_mode, setup
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_mail_launch import launch
from tests.api.test_workflow_launch import preview
from tests.api.workflow import RUNS
from tests.conftest import create_test_worker_engine, read_every_context
from tests.fakes.calendar import FakeEvent
from tests.fakes.catalog import TEST_CATALOG
from tests.test_workflow_schemas import approve, ask, read, write

QUERY = "ZebraCalendarQuery"
TITLE = "GiraffeEventTitle"
PLACE = "LynxEventPlace"
BODY = "PangolinEventBody"
GUEST = "OkapiGuest@example.test"
RAW_ID = "PrivateCalendarRawID"


@pytest.mark.parametrize("ending", ["completed", "refused", "stopped", "expired", "failed"])
def test_calendar_logs_and_storage(drive_world, fake_google, caplog, ending):
    world = drive_world
    caplog.set_level(logging.DEBUG)
    alice, carole, _, models = setup(world)
    models.default = writer
    set_mode(alice, "standard")
    account = world.google_account(world.carole)
    assert authorize_calendar(carole, fake_google, account) == "connected"
    fake_google.calendar.add(
        account,
        FakeEvent(
            RAW_ID,
            event(world, 1).start,
            summary=f"{TITLE} {QUERY} Acme",
            location=PLACE,
            description=BODY,
            attendees=({"email": GUEST},),
        ),
    )
    workflow = world.workflow(
        world.carole,
        [],
        org=world.acme,
        steps=[ask("s"), calendar_search(text=QUERY), approve(), read(), write()],
    )
    shown = data_of(
        events_of(launch(carole, workflow, preview(carole, workflow, GEMINI))), "approval"
    )
    (row,) = rows(world, "workflow_runs", world.carole)
    ref = row["pending"]["emails"][0]["ref"]
    assert row["emails_found"] == 1 and ref and RAW_ID not in str(row["pending"])
    url = f"{RUNS}/{shown['run_id']}"
    if ending == "completed":
        data_of(events_of(keep(carole, shown)), "final")
    elif ending == "failed":
        fake_google.calendar.fail("get", 403)
        code = data_of(events_of(keep(carole, shown)), "error")["code"]
        assert code == "calendar_not_authorized"
    elif ending == "expired":
        world.clock.advance(hours=25)

        async def expire():
            engine = create_test_worker_engine()
            try:
                assert await expire_one(engine, catalog=TEST_CATALOG, now=world.now) == world.acme
            finally:
                await engine.dispose()

        asyncio.run(expire(), loop_factory=asyncio.SelectorEventLoop)
        world.renew_sessions()
        carole = world.client_as(world.carole, world.acme)
        assert carole.get(url).json()["status"] == "expired"
    else:
        action = "refuse" if ending == "refused" else "stop"
        assert carole.post(f"{url}/{action}").status_code == 204
    (row,) = rows(world, "workflow_runs", world.carole)
    assert row["status"] == ending and row["pending"] is None and row["answers"] is None

    entries = [e for e in world.audit(world.acme) if e["action"] == "workflow.run"]
    (entry,) = entries
    details = entry["details"]
    assert details["source"] == "calendar" and details["emails_found"] == 1
    counts = [details[f"emails_{what}"] for what in ("kept", "read", "partial", "unread")]
    if ending == "completed":
        assert counts == [1, 1, 0, 0]
    else:
        assert counts[0] == (1 if ending == "failed" else 0)
    assert not [e for e in world.audit(world.globex) if e["action"] == "workflow.run"]

    secrets = [TITLE, PLACE, BODY, GUEST, RAW_ID, *fake_google.issued_secrets()]
    logs = logged_by_the_platform(caplog) + str(entries)
    assert all(secret not in logs for secret in [*secrets, QUERY, ref])
    stored = read_every_context(
        (person.id, person.email, org)
        for person, org in (
            (world.alice, world.acme),
            (world.carole, world.acme),
            (world.gina, world.globex),
        )
    )
    assert "calendar_connections" in stored
    for table, records in stored.items():
        data = "\n".join(records.values())
        assert all(secret not in data for secret in secrets), table
        if table not in ("workflow_runs", "workflows"):
            assert QUERY not in data, table
        if table != "workflow_runs" or ending != "completed":
            assert ref not in data, table
