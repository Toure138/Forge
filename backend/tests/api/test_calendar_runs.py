"""A workflow on the calendar of its launcher: what the launch tells, the list, what is read, the
sources (spec 029, T008 and T009, AC-2 to AC-6)."""

from datetime import timedelta

import pytest

from tests.agents.test_workflow_graph import writer
from tests.api.analyst import CLAUDE, GEMINI, GEMINI_REF, allow, data_of, events_of, rows
from tests.api.test_calendar_connection import CONNECTION, authorize_calendar
from tests.api.test_calendar_setting import SETTING
from tests.api.test_mail_launch import launch, nothing_started
from tests.api.test_mail_runs import approve as approve_items
from tests.api.test_workflow_launch import launch_path, preview, refused
from tests.api.test_workflows import WORKFLOWS
from tests.api.workflow import RUNS
from tests.fakes.calendar import EVENTS_PATH, FakeEvent
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import approve, ask, body, read, search, write


def calendar_search(**settings):
    return search(
        **{"mode": "calendar", "text": "point", "question_indexes": [0], "period": "next_7"}
        | settings
    )


def setup(world, *, shared=False):
    allow(world, CLAUDE, GEMINI, confidential=[CLAUDE])
    models = FakeModels(default="never")
    alice = world.client_as(world.alice, world.acme)
    carole = world.client_as(
        world.carole, world.acme, models=models, embedder=FakeEmbedder(available=False)
    )
    workflow = world.workflow(
        world.eve if shared else world.carole,
        [],
        org=world.acme,
        steps=[ask("s"), calendar_search(), approve(), read(), write()],
        shared_with=[world.carole] if shared else [],
    )
    return alice, carole, workflow, models


def set_mode(alice, mode):
    assert alice.put(SETTING, json={"mode": mode}).status_code == 200


def event(world, n, **fields):
    """The n-th event to come: found by the words of the block and by the answer « Acme »."""
    start = world.now.replace(minute=0, second=0, microsecond=0) + timedelta(days=n, hours=1)
    given = {"summary": f"Point Acme {n}", "description": f"Ordre du jour {n}"}
    return FakeEvent(f"rawid{n}", start, **given | fields)


def waiting(world, google, *events):
    """Two events to come, the second one private, on the list that waits for Carole."""
    alice, carole, workflow, models = setup(world)
    models.default = writer
    set_mode(alice, "standard")
    account = world.google_account(world.carole)
    assert authorize_calendar(carole, google, account) == "connected"
    google.calendar.add(
        account, *(events or (event(world, 1), event(world, 2, visibility="private")))
    )
    told = events_of(launch(carole, workflow, preview(carole, workflow, GEMINI)))
    assert [name for name, _ in told][-2:] == ["approval", "done"], told
    shown = data_of(told, "approval")
    assert shown["approval"]["kind"] == "events" and not models.received
    return alice, carole, shown, models


def keep(client, shown, events=None):
    """Approve these events, all by default."""
    kept = shown["approval"]["events"] if events is None else events
    return approve_items(client, shown, [{"email_id": e["event_id"]} for e in kept])


def test_a_calendar_is_never_read_without_approval(kb_world):
    """AC-3: nothing is saved without Faire valider, then Lire, right after the search."""
    world = kb_world
    allow(world, GEMINI)
    carole = world.client_as(world.carole, world.acme)

    def save(*steps, bases=()):
        sent = body(list(steps), knowledge_base_ids=[str(b.id) for b in bases])
        return carole.post(WORKFLOWS, json=sent | {"default_model_id": GEMINI})

    found = calendar_search(question_indexes=[])
    for steps, bases, rule, index in (
        ((found, read(), write()), [], "calendar_approval", 1),
        ((found, approve(), write()), [], "calendar_approval", 2),
        ((found, approve(), read(), write()), [world.contrats], "calendar_alone", 0),
    ):
        response = save(*steps, bases=bases)
        assert refused(response) == (422, "invalid_workflow")
        assert response.json()["workflow"] == {"rule": rule, "step_index": index}
    for wrong in ({"period": None}, {"period": "next_60"}, {"max_documents": 21}):
        assert save(found | wrong, approve(), read(), write()).status_code == 422
    saved = save(found, approve(), read(), write())
    assert saved.status_code == 201, saved.text
    assert saved.json()["steps"][0]["period"] == "next_7"


def test_the_launch_tells_what_will_be_searched(drive_world, fake_google):
    world = drive_world
    alice, carole, workflow, models = setup(world, shared=True)
    assert refused(carole.get(launch_path(workflow))) == (403, "calendar_disabled")
    (listed,) = carole.get(WORKFLOWS).json()
    assert (listed["source"], listed["total_knowledge_bases"]) == ("calendar", 0)
    set_mode(alice, "standard")
    shown = preview(carole, workflow, GEMINI)
    assert shown["calendar"] == {
        "period": "next_7",
        "words": "point",
        "question_indexes": [0],
        "max_events": 12,
        "level": "standard",
        "authorization": "none",
    }
    assert shown["mail"] is None and shown["model"] == GEMINI_REF
    assert shown["knowledge_bases"] == [] and shown["reads_without_approval"] is False
    # Its maker's own authorization is worth nothing here; neither is that for the mail.
    assert refused(launch(carole, workflow, shown)) == (409, "calendar_not_authorized")
    assert authorize_calendar(carole, fake_google, world.google_account(world.carole))
    shown = preview(carole, workflow, GEMINI)
    assert shown["calendar"]["authorization"] == "active"
    set_mode(alice, "confidential")
    assert refused(carole.get(launch_path(workflow), params={"model_id": GEMINI})) == (
        403,
        "model_not_confidential",
    )
    assert refused(launch(carole, workflow, shown)) == (403, "model_not_confidential")
    set_mode(alice, "off")
    assert refused(launch(carole, workflow, shown)) == (403, "calendar_disabled")
    assert not fake_google.calendar.requests
    nothing_started(world, models)


def test_only_the_kept_events_are_read(drive_world, fake_google):
    """AC-2, AC-4, AC-5: the list says when, what, and if it is private; nothing else is read, and
    Google receives nothing but readings."""
    world, calendar = drive_world, fake_google.calendar
    _, carole, shown, models = waiting(
        world,
        fake_google,
        event(world, 1),
        event(world, 2, visibility="private"),
        event(world, 3, summary="Point Globex"),
        event(world, 4, status="cancelled"),
        event(world, 5, attendees=({"email": "c@x.test", "self": True},)),
        event(world, 6, attendees=({"self": True, "responseStatus": "declined"},)),
        event(world, 9),
    )
    events = shown["approval"]["events"]
    assert [(e["title"], e["private"]) for e in events] == [
        ("Point Acme 1", False),
        ("Point Acme 2", True),
        ("Point Acme 5", False),
    ]
    assert set(events[0]) == {
        "event_id",
        "title",
        "start_date",
        "start_time",
        "end_date",
        "end_time",
        "private",
    }
    assert shown["approval"]["emails"] == [] and shown["approval"]["documents"] == []
    (row,) = rows(world, "workflow_runs", world.carole)
    assert (row["source"], row["emails_found"], row["emails_kept"]) == ("calendar", 3, None)
    assert "rawid" not in str(row["pending"]) and "rawid" not in str(shown)
    again = carole.get(f"{RUNS}/{shown['run_id']}").json()
    assert again["approval"]["events"] == events

    before = len(calendar.requests)
    answer = keep(carole, shown, events[:1])
    final = data_of(events_of(answer), "final")
    # Only the first one, once to approve the list again, then to read it.
    assert {r.url.path for r in calendar.requests[before:]} == {f"{EVENTS_PATH}/rawid1"}
    sent = str([message.content for messages in models.received for message in messages])
    assert "Ordre du jour 1" in sent
    assert all(f"Ordre du jour {n}" not in sent for n in range(2, 10))
    assert final["source"] == "calendar" and final["citations"] == [] and final["seal"]
    assert final["email_sources"] == []
    source = final["event_sources"][0]
    assert source == events[0] | {"n": 1}
    assert "rawid" not in str(final)
    assert all(r.method == "GET" for r in calendar.requests)
    assert all("q" not in r.url.params for r in calendar.requests)
    (row,) = rows(world, "workflow_runs", world.carole)
    assert row["emails_kept"] == 1 and row["pending"] is None and "rawid" not in str(row)


@pytest.mark.parametrize("change", ["deleted", "moved", "declined"])
def test_an_event_that_changed_is_unread(drive_world, fake_google, change):
    """AC-6: one that is gone, or that is no longer when it was approved, is not read."""
    world, account = drive_world, drive_world.google_account(drive_world.carole)
    _, carole, shown, _ = waiting(world, fake_google)
    if change == "deleted":
        fake_google.calendar.remove(account, "rawid1")
    elif change == "moved":
        moved = event(world, 1).start + timedelta(hours=2)
        fake_google.calendar.add(account, FakeEvent("rawid1", moved, summary="Point Acme 1"))
    else:
        mine = ({"self": True, "responseStatus": "declined"},)
        fake_google.calendar.add(account, event(world, 1, attendees=mine))
    final = data_of(events_of(keep(carole, shown)), "final")
    assert [(r["name"], r["reading"]) for r in final["readings"]] == [
        ("", "unread"),
        ("Point Acme 2", "full"),
    ]
    assert {s["title"] for s in final["event_sources"]} == {"Point Acme 2"}


@pytest.mark.parametrize("change", ["deleted", "rewritten", "withdrawn", "disabled"])
def test_a_source_is_read_again_when_opened(drive_world, fake_google, change):
    """AC-6: with the authorization of the person, or « no longer available »."""
    world, account = drive_world, drive_world.google_account(drive_world.carole)
    alice, carole, shown, _ = waiting(world, fake_google)
    final = data_of(events_of(keep(carole, shown, shown["approval"]["events"][:1])), "final")
    run = f"{RUNS}/{shown['run_id']}"
    # Every passage of the event may be cited; the last one is its description.
    described = [
        source["n"]
        for source in final["event_sources"]
        if "Ordre du jour 1"
        in (carole.get(f"{run}/event-sources/{source['n']}").json()["source"] or {})["text"]
    ]
    url = f"{run}/event-sources/{(described or [1])[0]}"
    opened = carole.get(url)
    assert opened.status_code == 200 and opened.json()["status"] == "available"
    source = opened.json()["source"]
    assert source["title"] == "Point Acme 1" and source["text"] and "rawid" not in opened.text
    assert carole.get(f"{run}/email-sources/1").status_code == 404
    assert carole.get(f"{run}/sources/1").status_code == 404
    assert carole.get(f"{run}/event-sources/99").status_code == 404
    if change == "withdrawn":
        assert carole.delete(CONNECTION).status_code == 204
    elif change == "disabled":
        set_mode(alice, "off")
    elif change == "deleted":
        fake_google.calendar.remove(account, "rawid1")
    else:
        fake_google.calendar.add(
            account, event(world, 1, summary="Point Acme annulé", description="Autre chose")
        )
    response = carole.get(url)
    assert response.status_code == 200
    assert response.json() == {"status": "unavailable", "source": None}


def test_nothing_found(drive_world, fake_google):
    world = drive_world
    alice, carole, workflow, models = setup(world)
    set_mode(alice, "standard")
    assert authorize_calendar(carole, fake_google, world.google_account(world.carole))
    told = events_of(launch(carole, workflow, preview(carole, workflow, GEMINI)))
    final = data_of(told, "final")
    assert final["source"] == "calendar" and final["event_sources"] == []
    assert not models.received


def test_calendar_unreachable(drive_world, fake_google):
    world = drive_world
    alice, carole, workflow, models = setup(world)
    set_mode(alice, "standard")
    assert authorize_calendar(carole, fake_google, world.google_account(world.carole))
    fake_google.calendar.fail("list", 503, times=10)
    told = events_of(launch(carole, workflow, preview(carole, workflow, GEMINI)))
    assert data_of(told, "error")["code"] == "calendar_unreachable"
    assert not models.received
    (row,) = rows(world, "workflow_runs", world.carole)
    assert (row["status"], row["ended_reason"]) == ("failed", "calendar_unreachable")
