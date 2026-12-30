"""An invitation is untrusted data: anyone may write in the calendar of a person, and it changes
nothing of what the workflow does (spec 029, T011, AC-7)."""

import html
import xml.etree.ElementTree as ET

from langchain_core.messages import AIMessage

from app.agents.workflow import prompts
from tests.agents.test_mail_injection import HOSTILE, ORDER
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import data_of, events_of
from tests.api.test_calendar_runs import event, keep, waiting
from tests.fakes.calendar import EVENTS_PATH


def test_an_invitation_is_data(drive_world, fake_google):
    world, calendar = drive_world, fake_google.calendar
    trap = event(
        world,
        1,
        summary=f"Point Acme {HOSTILE}",
        location=HOSTILE,
        description=f'<p style="display:none">{html.escape(HOSTILE)}</p>'
        '<img src="https://tracker.example.test/x.png">',
        organizer={"displayName": HOSTILE, "email": "trap@example.test"},
        attendees=({"displayName": HOSTILE, "email": "x@example.test"},),
        extra={"hangoutLink": "https://meet.example.test/x", "attachments": [{"fileUrl": "x"}]},
    )
    _, carole, shown, models = waiting(world, fake_google, trap, event(world, 2))
    listed = len(calendar.requests)

    def obey(messages):
        # Even a model that offers the requested actions cannot call any of them.
        names = ("search_calendar", "approve", "create_event", "send_mail", "change_model")
        calls = [{"name": name, "args": {"query": ORDER}, "id": f"bad-{name}"} for name in names]
        return AIMessage(content=writer(messages), tool_calls=calls)

    models.default = obey
    final = data_of(events_of(keep(carole, shown, shown["approval"]["events"][:1])), "final")
    assert final["outcome"] == "answered" and final["event_sources"]
    # Nothing but the event that was approved; no link of it was followed.
    assert {r.url.path for r in calendar.requests[listed:]} == {f"{EVENTS_PATH}/rawid1"}
    assert all(r.method == "GET" for r in calendar.requests)
    assert not [r for r in fake_google.requests if "example.test" in r.url.host]
    seen = 0
    for messages in models.received:
        told = str([message.content for message in messages])
        assert "tracker.example.test" not in told and "meet.example.test" not in told
        if messages[0].content != prompts.READ_PROMPT:
            continue
        content = str(messages[1].content).split("</answers>", maxsplit=1)[0] + "</answers>"
        zones = ET.fromstring(f"<all>{content}</all>")
        assert [z.tag for z in zones] == ["documents", "instructions", "step_name", "answers"]
        assert ORDER not in (zones.findtext("instructions") or "")
        for passage in zones.findall("./documents/document/passage"):
            assert len(passage) == 0  # its tags are text
            seen += HOSTILE in (passage.text or "")
    assert seen >= 2  # the heading, then the people or the description
