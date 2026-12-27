"""No mail content, raw identifier or grant appears in logs or stored run data (T021)."""

import asyncio
import logging

import pytest

from app.ingestion.workflow_expiry import expire_one
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, data_of, events_of, rows
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_mail_connection import authorize_mail
from tests.api.test_mail_launch import launch, set_mode, setup
from tests.api.test_mail_runs import approve
from tests.api.test_workflow_launch import preview
from tests.api.workflow import RUNS
from tests.conftest import create_test_worker_engine, read_every_context
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.gmail import GmailMessage
from tests.test_workflow_schemas import approve as approval_step
from tests.test_workflow_schemas import ask, read, search, write

QUERY = "ZebraMailQuery"
SUBJECT = "GiraffeMailSubject"
SENDER = "LynxMailSender@example.test"
BODY = "PangolinMailBody"
RAW_ID = "PrivateGmailRawID"


@pytest.mark.parametrize("ending", ["completed", "refused", "stopped", "expired", "failed"])
def test_mail_logs_and_storage(drive_world, fake_google, caplog, ending):
    world = drive_world
    caplog.set_level(logging.DEBUG)
    alice, carole, _, models = setup(world)
    models.default = writer
    set_mode(alice, "standard")
    account = world.google_account(world.carole)
    assert authorize_mail(carole, fake_google, account) == "connected"
    fake_google.gmail.add(
        account,
        GmailMessage(
            RAW_ID,
            world.now,
            SENDER,
            f"{SUBJECT} {QUERY} Acme",
            BODY,
        ),
    )
    workflow = world.workflow(
        world.carole,
        [],
        org=world.acme,
        steps=[
            ask("s"),
            search(mode="mail", text=QUERY, question_indexes=[0], recent_days=7),
            approval_step(),
            read(),
            write(),
        ],
    )
    shown = data_of(
        events_of(launch(carole, workflow, preview(carole, workflow, GEMINI))), "approval"
    )
    (row,) = rows(world, "workflow_runs", world.carole)
    ref = row["pending"]["emails"][0]["ref"]
    assert row["emails_found"] == 1
    assert RAW_ID not in str(row["pending"])
    assert ref and RAW_ID not in ref
    url = f"{RUNS}/{shown['run_id']}"
    if ending == "completed":
        data_of(events_of(approve(carole, shown)), "final")
    elif ending == "failed":
        fake_google.gmail.fail("full", 403)
        assert data_of(events_of(approve(carole, shown)), "error")["code"] == "mail_not_authorized"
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
    assert details["source"] == "mail" and details["emails_found"] == 1
    assert details.keys() >= {"emails_kept", "emails_read", "emails_partial", "emails_unread"}
    if ending == "completed":
        assert (
            details["emails_kept"],
            details["emails_read"],
            details["emails_partial"],
            details["emails_unread"],
        ) == (1, 1, 0, 0)
    else:
        assert details["emails_kept"] == (1 if ending == "failed" else 0)
    assert not [e for e in world.audit(world.globex) if e["action"] == "workflow.run"]
    secrets = [SUBJECT, SENDER, BODY, RAW_ID, *fake_google.issued_secrets()]
    logs = logged_by_the_platform(caplog) + str(entries)
    assert all(secret not in logs for secret in [*secrets, QUERY, ref])
    contexts = [
        (p.id, p.email, org)
        for p, org in (
            (world.alice, world.acme),
            (world.carole, world.acme),
            (world.gina, world.globex),
        )
    ]
    stored = read_every_context(contexts)
    for table, records in stored.items():
        data = "\n".join(records.values())
        assert all(secret not in data for secret in secrets), table
        if table not in ("workflow_runs", "workflows"):
            assert QUERY not in data, table
        if table != "workflow_runs" or ending != "completed":
            assert ref not in data, table
