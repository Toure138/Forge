"""The emails of a confirmed batch leave one by one (spec 041, T012 to T014; FR-13 to FR-16, FR-21,
FR-22; AC-6 to AC-8, AC-12): never twice, whatever happens, and nothing more once one of the
conditions is gone."""

import asyncio
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest

from app.drive.gmail_send import GmailSend
from tests.api.analyst import leave, rows
from tests.api.emails import EmailDesk, many
from tests.api.missions import code
from tests.api.test_email_batches import make_confidential, set_role
from tests.factories import Person, World
from tests.fakes.google import FakeGoogle
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import wait_until, worker_in_background

COUNTS = {"sent": 0, "refused": 0, "uncertain": 0, "not_sent": 0, "removed": 0}


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle) -> EmailDesk:
    return EmailDesk(drive_world, fake_google, many(3))


def counted(desk: EmailDesk) -> int:
    return len(rows(desk.world, "email_sendings"))


def ended(desk: EmailDesk, reason: str | None, **counts: int) -> None:
    """The batch is over: numbers in the journal, and no content anywhere."""
    row = desk.row
    assert (row["content"], row["current"], row["claimed_at"]) == (None, None, None)
    (entry,) = desk.journal
    assert entry == {
        "by": desk.world.carole.id,
        "prepared": 3,
        "set_aside": 0,
        "reason": reason,
        **COUNTS,
        **counts,
    }


# --- T012 ---


def test_each_email_leaves_once_as_it_was_shown(desk: EmailDesk) -> None:
    """FR-13, FR-21: one request, one email; after the last one, only the states are left."""
    shown = desk.confirmed(copy_to_me=True)
    one = desk.next().json()
    assert (one["status"], desk.states(one)) == ("sending", ["sent", "ready", "ready"])
    assert (len(desk.delivered), one["left"]) == (1, 49)
    over = desk.left()
    assert (over["status"], over["reason"], desk.states(over)) == ("finished", None, ["sent"] * 3)
    assert [(m.to, m.subject, m.text) for m in desk.delivered] == [
        (e["to"], e["subject"], e["text"]) for e in shown["emails"]
    ]
    for one_sent in desk.delivered:
        message = one_sent.message
        assert one_sent.sender == desk.world.carole.email
        assert (message["Cc"], message["Bcc"]) == (desk.world.carole.email, None)
        assert message.get_content_type() == "text/plain"
    assert {e["to"] for e in over["emails"]} == {None}
    assert code(desk.next()) == (409, "emails_over") and len(desk.delivered) == 3
    ended(desk, None, sent=3)


class Slow:
    """Gmail answers when the test lets it."""

    def __init__(self, desk: EmailDesk) -> None:
        self.reached, self.answers = threading.Event(), threading.Event()
        google: GmailSend = desk.carole.app.state.gmail_send  # type: ignore[attr-defined]
        send = google.send

        async def slow(token: str, message: bytes) -> Any:
            self.reached.set()
            assert await asyncio.to_thread(self.answers.wait, 20)
            return await send(token, message)

        google.send = slow  # type: ignore[method-assign]


def test_a_double_click_and_two_tabs_send_once(desk: EmailDesk) -> None:
    """AC-6."""
    desk.confirmed()
    slow, tab = Slow(desk), desk.browser(desk.world.carole)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(desk.next)
        assert slow.reached.wait(20)
        for again in (desk.next(), desk.next(tab)):
            assert code(again) == (409, "emails_busy")
        assert desk.states() == ["sending", "ready", "ready"] and desk.delivered == []
        slow.answers.set()
        assert desk.states(first.result(20).json()) == ["sent", "ready", "ready"]
    assert len(desk.delivered) == 1
    desk.left()
    assert [m.to for m in desk.delivered] == [f"e{n}@ecole.example" for n in range(3)]


def test_both_at_the_same_instant(desk: EmailDesk) -> None:
    """AC-6: whichever comes first, one email leaves for one reservation."""
    desk.confirmed()
    tab = desk.browser(desk.world.carole)
    with ThreadPoolExecutor(4) as pool:
        asked = [pool.submit(desk.next, client) for client in (None, tab, None, tab)]
        answers = [one.result(30) for one in asked]
    assert {one.status_code for one in answers} <= {200, 409}
    sent = [m.to for m in desk.delivered]
    assert len(sent) == len(set(sent)) == sum(s == "sent" for s in desk.states())


@pytest.mark.parametrize(("failure", "delivered"), [("cut", 1), ("timeout", 0), (503, 0)])
def test_a_doubt_ends_the_batch(desk: EmailDesk, failure: Any, delivered: int) -> None:
    """AC-6, FR-14: the email left or not, nobody knows: it is told, and never sent again."""
    desk.confirmed()
    desk.google.gmail.fail("send", failure)
    view = desk.next().json()
    assert (view["status"], view["reason"]) == ("stopped", "uncertain")
    assert desk.states(view) == ["uncertain", "not_sent", "not_sent"]
    assert code(desk.next()) == (409, "emails_over")
    assert (len(desk.delivered), counted(desk)) == (delivered, 1)  # it may have left: it counts
    ended(desk, "uncertain", uncertain=1, not_sent=2)


def test_a_restart_never_sends_again(desk: EmailDesk) -> None:
    """AC-6: the server stopped between the reservation and the answer."""
    desk.confirmed()
    desk.write(
        "UPDATE email_batches SET current = 1, claimed_at = %s,"
        " states = ARRAY['sending', 'ready', 'ready']",
        desk.world.now,
    )
    desk.world.clock.advance(seconds=59)
    assert code(desk.next()) == (409, "emails_busy")
    desk.world.clock.advance(seconds=1)
    view = desk.next().json()
    assert (view["reason"], desk.states(view)) == ("uncertain", ["uncertain"] + ["not_sent"] * 2)
    assert desk.google.gmail.requests == []


@pytest.mark.parametrize(
    ("failure", "reason", "states"),
    [
        (400, None, ["refused", "sent", "sent"]),  # this one only
        ("network", "unreachable", ["not_sent"] * 3),
        (429, "google_limit", ["not_sent"] * 3),
        (401, "not_authorized", ["not_sent"] * 3),
    ],
)
def test_what_did_not_leave_is_told_and_not_counted(
    desk: EmailDesk, failure: Any, reason: str | None, states: list[str]
) -> None:
    desk.confirmed()
    desk.google.gmail.fail("send", failure)
    view = desk.left()
    assert (view["reason"], desk.states(view)) == (reason, states)
    assert counted(desk) == len(desk.delivered) == states.count("sent")
    assert view["sender"] == (None if failure == 401 else desk.world.carole.email)


def test_the_person_stops(desk: EmailDesk) -> None:
    """FR-13: the one that is leaving ends, and no other follows."""
    desk.confirmed()
    slow = Slow(desk)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(desk.next)
        assert slow.reached.wait(20)
        assert desk.carole.post(f"{desk.path}/stop").json()["status"] == "sending"
        slow.answers.set()
        view = first.result(20).json()
    assert (view["status"], view["reason"]) == ("stopped", "person")
    assert desk.states(view) == ["sent", "not_sent", "not_sent"] and len(desk.delivered) == 1
    assert desk.carole.post(f"{desk.path}/stop").json() == view  # nothing more to stop
    ended(desk, "person", sent=1, not_sent=2)


def test_the_person_stops_between_two(desk: EmailDesk) -> None:
    desk.confirmed()
    desk.next()
    view = desk.carole.post(f"{desk.path}/stop").json()
    assert (view["status"], desk.states(view)) == ("stopped", ["sent", "not_sent", "not_sent"])
    assert code(desk.next()) == (409, "emails_over") and len(desk.delivered) == 1


LOST: dict[str, tuple[Callable[[EmailDesk], Any], str]] = {
    "setting": (lambda d: d.allow(mode="off"), "disabled"),
    "domain": (lambda d: d.allow(mode="domain", domain="acme.example"), "disabled"),
    "authorization": (lambda d: d.disconnect(), "not_authorized"),
    "at Google": (
        lambda d: d.google.revoke_grants_of(d.world.google_account(d.world.carole)),
        "not_authorized",
    ),
    "base": (lambda d: leave(d.world, d.world.contrats, d.world.carole), "access_lost"),
    "confidential": (lambda d: make_confidential(d.world), "access_lost"),
    "limit": (lambda d: d.allow(person_limit=1), "day_limit"),
}


@pytest.mark.parametrize("lost", list(LOST))
def test_what_is_lost_on_the_way_stops_the_rest(desk: EmailDesk, lost: str) -> None:
    """AC-8, FR-16: read again before each email, not once for the batch."""
    desk.confirmed()
    assert desk.next().json()["status"] == "sending"
    happens, reason = LOST[lost]
    happens(desk)
    view = desk.next().json()
    assert (view["status"], view["reason"]) == ("stopped", reason)
    assert desk.states(view) == ["sent", "not_sent", "not_sent"] and len(desk.delivered) == 1
    ended(desk, reason, sent=1, not_sent=2)


def test_a_guest_sends_nothing_more(desk: EmailDesk) -> None:
    """AC-8: the role is refused before the batch is even read; the worker ends it."""
    desk.confirmed()
    desk.next()
    set_role(desk.world, "guest")
    assert code(desk.next()) == (403, "permission_denied")
    assert len(desk.delivered) == 1


# --- T013 ---


def already(world: World, person: Person, count: int, ago: timedelta) -> None:
    """`person` sent `count` other emails."""
    from tests.db.conftest import set_context

    set_context(world.conn, org=world.acme, user=person.id)
    for _ in range(count):
        world.conn.execute(
            "INSERT INTO email_sendings (id, organization_id, user_id, sent_at, digest)"
            " VALUES (%s, %s, %s, %s, %s)",
            (uuid.uuid4(), world.acme, person.id, world.now - ago, uuid.uuid4().bytes * 2),
        )
    world.conn.commit()


@pytest.mark.parametrize("whose", ["the person", "the organization"])
def test_the_limits_of_the_day(desk: EmailDesk, whose: str) -> None:
    """AC-7: the 51st of Carole, the 201st of Acme. Over 24 hours, not since midnight."""
    world = desk.world
    given = [(world.carole, 48)] if whose == "the person" else [(world.eve, 50), (world.bob, 148)]
    for person, count in given:
        already(world, person, count, timedelta(hours=23))
    shown = desk.prepared()
    assert shown["left"] == 2
    assert code(desk.confirm(shown)) == (409, "emails_day_limit")
    fewer = desk.remove(shown, 1).json()
    assert desk.confirm(fewer).status_code == 200
    # Another tab, another batch: what was left is taken meanwhile.
    assert desk.next().json()["left"] == 1
    already(world, given[0][0], 1, timedelta(0))
    view = desk.next().json()
    assert (view["reason"], desk.states(view)) == ("day_limit", ["removed", "sent", "not_sent"])

    world.clock.advance(hours=2)
    assert desk.prepared()["left"] >= 48


@pytest.mark.parametrize(("days", "told"), [(6, True), (8, False)])
def test_the_same_email_a_few_days_later(desk: EmailDesk, days: int, told: bool) -> None:
    """AC-7, FR-15: told, not prevented; one that is changed is another one."""
    desk.confirmed()
    desk.left()
    desk.world.clock.advance(days=days)
    desk.world.renew_sessions()
    desk.carole = desk.browser(desk.world.carole)
    shown = desk.prepared()
    assert ["sent_recently" in e["flags"] for e in shown["emails"]] == [told] * 3
    changed = desk.correct(shown, 1, subject="Rappel").json()
    assert "sent_recently" not in changed["emails"][0]["flags"]
    assert desk.confirm(changed).status_code == 200


# --- T014 ---


@pytest.mark.parametrize("left", ["a draft", "one that was leaving"])
def test_the_worker_ends_what_nobody_follows(desk: EmailDesk, left: str) -> None:
    """FR-12, FR-21, FR-22: the content is erased and the journal told, once, without an author."""
    world, expected = desk.world, {"not_sent": 3, "reason": "expired"}
    if left == "a draft":
        desk.prepared()
        world.clock.advance(hours=24)
    else:
        desk.confirmed()
        desk.next()
        world.clock.advance(minutes=10)
        expected = {"sent": 1, "not_sent": 2, "reason": "abandoned"}
        view = desk.batch()  # whoever looks before the worker is told the same
        assert (view["status"], view["reason"]) == ("stopped", "abandoned")
        assert code(desk.next()) == (409, "emails_over")
    with worker_in_background(world, reader=FakeReader({})):
        wait_until(lambda: bool(desk.journal))
    row = desk.row
    assert row["content"] is None and row["status"] in ("expired", "stopped")
    (entry,) = desk.journal
    assert entry == {
        "by": None,
        "user_id": str(world.carole.id),
        "prepared": 3,
        "set_aside": 0,
        **COUNTS,
        **expected,
    }
