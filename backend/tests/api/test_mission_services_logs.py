"""What is kept and logged of the services of a Mission (spec 044, T019; FR-14, FR-16; AC-9;
constitution X): nothing of an email nor of an event, nothing of a call written while it runs, and
of a tool, the extract that the result cites."""

import json
import logging
from datetime import timedelta
from typing import Any

import pytest

from app.api import mission_runs
from tests.agents.missions import called, task
from tests.api.analyst import data_of, runs
from tests.api.result_exports import authorize_export, created
from tests.api.services import NO, YES, ServiceDesk
from tests.api.test_analyst_logs import words_in
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_mission_exports import body, path_of
from tests.api.test_mission_sources import source_path
from tests.conftest import read_every_context
from tests.factories import World
from tests.fakes.calendar import FakeEvent
from tests.fakes.gmail import GmailMessage
from tests.fakes.google import FakeGoogle

EMAIL = {
    "subject": "LynxSujet",
    "sender": "lynxexpediteur",
    "body": "PangolinCorps",
    "raw email id": "IdentifiantGmailPrive",
    "left subject": "TapirEcarte",
}
EVENT = {"title": "OcelotReunion", "place": "GenetteSalle", "raw event id": "idagendaprive"}
WRITTEN = {"argument": "QuokkaArgument"}
REPLY = {"reply": "NumbatReponse"}


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle, monkeypatch: Any) -> ServiceDesk:
    monkeypatch.setattr(mission_runs, "SENDING_POLL", 0.02)
    world, found = drive_world, ServiceDesk(drive_world, fake_google)
    authorize_export(world, world.carole)
    found.open_mail()
    found.open_calendar()
    found.open_server()
    account = world.google_account(world.carole)
    for n, (subject, text) in enumerate(
        [(EMAIL["subject"], EMAIL["body"]), (EMAIL["left subject"], "rien")]
    ):
        fake_google.gmail.add(
            account,
            GmailMessage(
                f"{EMAIL['raw email id']}{n}",
                world.now - timedelta(minutes=n),
                f"{EMAIL['sender']}@example.test",
                subject,
                f"facture {text}",
            ),
        )
    at = world.now.replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
    fake_google.calendar.add(
        account,
        FakeEvent(
            EVENT["raw event id"],
            at,
            summary=f"point {EVENT['title']}",
            location=EVENT["place"],
        ),
    )
    found.server.tool_result = {"content": [{"type": "text", "text": REPLY["reply"]}]}
    found.worker.steps["calls"] = lambda _: called(
        "ProposedCalls", calls=[json.dumps({"client": WRITTEN["argument"]})]
    )
    found.tasks = [
        task("t1", "mail", words="facture", recent_days=30, max_documents=5),
        task("t2", "calendar", words="point", period="next_7", max_documents=5),
        task("t3", "read", "t1", "t2"),
        task("t4", "tool", "t3", tool="read_orders"),
        task("t5", "read", "t4"),
        task("t6", "write", "t3", "t5"),
    ]
    return found


def test_nothing_of_the_services_is_kept_nor_logged(
    desk: ServiceDesk, caplog: pytest.LogCaptureFixture
) -> None:
    world = desk.world
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    # The two lists come in any order: both keep their first line.
    final = data_of(desk.play(YES | {"kept": [0]}, YES | {"kept": [0]}, YES), "final")
    assert final["ending"] == "complete" and desk.calls == [{"client": WRITTEN["argument"]}]
    given = "".join(str(messages) for messages in desk.models.received)
    assert EMAIL["body"] in given and REPLY["reply"] in given  # the models did receive them
    for one in final["outside"]["items"]:
        assert desk.carole.get(source_path(desk, one["n"])).json()["status"] == "available"
    assert desk.carole.post(path_of(desk), json=body()).status_code == 201
    html = created(world)[0].html
    assert html is not None and EVENT["title"] in html
    refused = data_of(desk.play(NO, NO), "error")
    assert refused["code"] == "mission_no_service"

    secrets = {str(n): one for n, one in enumerate(desk.google.issued_secrets())}
    never = EMAIL | EVENT | WRITTEN | secrets
    entries = json.dumps(world.audit(world.acme), default=str)
    logs = logged_by_the_platform(caplog) + entries
    assert words_in(logs, never | REPLY) == set()
    (mission, *_) = [one for one in runs(world) if one.get("stage") == "mission"]
    assert mission["result"] == "completed"

    contexts = [
        (person.id, person.email, organization)
        for person in world.people.values()
        for organization in (None, *world.organizations.values())
    ]
    found = read_every_context(contexts)
    stored = {name: "\n".join(texts.values()) for name, texts in found.items()}
    assert words_in("\n".join(stored.values()), never) == set()
    assert {name for name, text in stored.items() if REPLY["reply"] in text} == {"missions"}
