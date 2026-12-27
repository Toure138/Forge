"""Guided Gmail trial. Never run without the user's agreement for this specific run."""

import os
from urllib.parse import parse_qs, urlsplit

import pytest

from app.drive.oauth import GMAIL_READONLY_SCOPE
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, allow, data_of, events_of
from tests.api.test_mail_runs import approve
from tests.api.test_workflow_launch import preview
from tests.api.workflow import RUNS, WORKFLOWS
from tests.fakes.models import FakeModels
from tests.live.test_result_export_live import through_google, trial
from tests.test_workflow_schemas import approve as approval_step
from tests.test_workflow_schemas import read, search, write

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE") != "1" or os.getenv("RUN_MAIL_TRIAL") != "1",
        reason="Requires explicit live Gmail trial opt-in and user's agreement.",
    ),
]


def test_read_test_email(request, world):
    with trial(request, world, models=FakeModels(default=writer)) as t:
        client = t.client
        assert client.post("/api/drive/mail-authorizations").status_code == 204
        sent = client.get("/api/drive/mail-authorize", follow_redirects=False)
        location = sent.headers["location"]
        scopes = set(parse_qs(urlsplit(location).query)["scope"][0].split())
        assert scopes == {"openid", "email", GMAIL_READONLY_SCOPE}
        answer = through_google(location, t.port, "autorisation Gmail en lecture seule")
        back = client.get("/api/drive/callback", params=answer, follow_redirects=False)
        assert "mail=connected" in back.headers.get("location", "")
        try:
            allow(world, GEMINI)
            world.execute(
                world.acme,
                "UPDATE organizations SET mail_access = 'standard' WHERE id = %s",
                world.acme,
            )
            workflow = world.workflow(
                t.run.person,
                [],
                org=world.acme,
                steps=[
                    search(mode="mail", text="ForgeMailTrial", recent_days=7, max_documents=2),
                    approval_step(),
                    read(),
                    write(),
                ],
            )
            shown = preview(client, workflow, GEMINI)
            launch = client.post(
                f"{WORKFLOWS}/{workflow.id}/runs",
                json={
                    "model_id": GEMINI,
                    "fingerprint": shown["fingerprint"],
                    "answers": [],
                },
            )
            approval = data_of(events_of(launch), "approval")
            emails = approval["approval"]["emails"]
            assert emails and all("forgemailtrial" in email["subject"].lower() for email in emails)
            result = data_of(events_of(approve(client, approval, emails[:1])), "final")
            assert result["source"] == "mail" and result["email_sources"]
            source = client.get(f"{RUNS}/{approval['run_id']}/email-sources/1")
            assert source.status_code == 200 and source.json()["status"] == "available"
        finally:
            assert client.delete("/api/drive/mail-connection").status_code == 204
            assert client.get("/api/drive/mail-connection").json()["status"] == "none"
