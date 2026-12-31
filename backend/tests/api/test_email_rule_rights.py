"""Whose a rule is, how it ends, and what it leaves behind (spec 045, AC-2, AC-7, AC-8; FR-9 to
FR-13; constitution X)."""

import logging
import uuid
from collections.abc import Callable
from typing import Any

import pytest

from tests.api.analyst import rows
from tests.api.email_rules import RULES, SETTING, TERMS, RuleDesk
from tests.api.emails import plain, students
from tests.api.missions import code
from tests.api.test_analyst_logs import words_in
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_email_logs import stored
from tests.api.test_mail_sending_connection import authorize_sending
from tests.factories import World
from tests.fakes.google import FakeGoogle
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import wait_until, worker_in_background


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle) -> RuleDesk:
    return RuleDesk(drive_world, fake_google)


def test_a_rule_is_its_person_s(desk: RuleDesk) -> None:
    """AC-2, AC-8: Eve sees nothing of it, an administrator its numbers only, Gina not even that."""
    world = desk.world
    desk.third()
    made = desk.activate().json()
    body = desk.terms()
    eve, gina = desk.browser(world.eve), desk.browser(world.gina, world.globex)
    for other in (eve, desk.alice, gina):
        assert other.get(RULES).json()["rules"] == []
        for answer in (
            other.get(f"{RULES}/draft", params={"mission_id": desk.mission}),
            other.post(f"{RULES}/trial", json=body),
            other.post(RULES, json=body | {"digest": "0" * 64}),
        ):
            assert code(answer) == (404, "conversation_not_found")
        for rule_id in (made["id"], str(uuid.uuid4())):
            assert code(other.delete(f"{RULES}/{rule_id}")) == (404, "not_found")
    assert other.post(f"{RULES}/stop-all").json()["rules"] == []

    for asked in (eve.get(SETTING), eve.put(SETTING, json={"allowed": True}),
                  eve.post(f"{SETTING}/stop-all")):  # fmt: skip
        assert code(asked) == (403, "permission_denied")
    (seen,) = desk.alice.get(SETTING).json()["rules"]
    assert seen == {
        "id": made["id"],
        "author": world.carole.name,
        "status": "active",
        "reason": None,
        "created_at": made["created_at"],
        "ends_at": made["ends_at"],
        "ended_at": None,
        "sent_total": 0,
        "last_sent_at": None,
    }
    gina_view = desk.browser(world.gina, world.globex).get(SETTING)
    assert gina_view.json() == {"allowed": False, "rules": []}
    assert desk.rule()["status"] == "active"


def set_role(desk: RuleDesk, role: str) -> None:
    path = f"/api/organization/members/{desk.world.carole.id}"
    assert desk.alice.patch(path, json={"role": role}).status_code == 200


ENDS: dict[str, tuple[Callable[[RuleDesk], Any], str | None]] = {
    "their click": (lambda d: d.carole.delete(f"{RULES}/{d.rule()['id']}"), "person"),
    "an administrator": (lambda d: d.alice.post(f"{SETTING}/stop-all"), "administrator"),
    "the setting": (lambda d: d.alice.put(SETTING, json={"allowed": False}), "administrator"),
    "a guest": (lambda d: set_role(d, "guest"), "guest"),
    "removed": (lambda d: d.alice.delete(f"/api/organization/members/{d.world.carole.id}"), "left"),
    "they leave": (lambda d: d.carole.post("/api/organization/leave"), "left"),
    "the authorization": (lambda d: d.disconnect(), "authorization"),
    "the method": (lambda d: d.carole.delete(f"/api/workflows/{d.method}"), "person"),
}


@pytest.mark.parametrize("how", list(ENDS))
def test_how_a_rule_ends(desk: RuleDesk, how: str) -> None:
    """AC-7, AC-8: at once, told once, and opened again by nothing."""
    desk.third()
    assert desk.activate().status_code == 201
    happens, reason = ENDS[how]
    answer = happens(desk)
    assert answer is None or answer.status_code in (200, 204), answer.text
    ended = desk.told()[-1]
    assert (ended["action"], ended["reason"], ended["sent"]) == ("mail.rule_ended", reason, 0)
    if how != "the method":
        (row,) = rows(desk.world, "email_rules")
        assert (row["status"], row["reason"]) == ("ended", reason)
    if how == "the setting":
        assert desk.alice.put(SETTING, json={"allowed": True}).json()["rules"][0]["status"] == (
            "ended"
        )
    if how in (
        "an administrator",
        "the setting",
        "a guest",
        "removed",
    ):  # not theirs to erase: the worker does
        with worker_in_background(desk.world, reader=FakeReader({})):
            wait_until(lambda: not rows(desk.world, "email_rule_contents"))
    assert rows(desk.world, "email_rule_contents") == []


def test_a_rule_ends_at_its_date(desk: RuleDesk) -> None:
    """AC-7: nothing leaves from then on, before the worker as after it."""
    desk.activated(days=30)
    desk.world.clock.advance(days=20)
    desk.sign_in()
    before = len(desk.delivered)
    shown = desk.rule()
    assert (shown["status"], shown["reason"], shown["text"]) == ("ended", "date", None)
    desk.launch()
    assert desk.batch()["status"] == "draft" and len(desk.delivered) == before
    with worker_in_background(desk.world, reader=FakeReader({})):
        wait_until(lambda: desk.told()[-1]["action"] == "mail.rule_ended")
    assert desk.told()[-1] == {
        "action": "mail.rule_ended",
        "user_id": str(desk.world.carole.id),
        "reason": "date",
    }


def test_a_method_that_was_received_has_no_rule(desk: RuleDesk) -> None:
    """Q11: Eve launches the same method, with every right: she has an ordinary batch, that waits
    for her click, and nothing of the rule of Carole serves."""
    desk.activated()
    world, google = desk.world, desk.google
    path = f"/api/workflows/{desk.method}/shares"
    shared = desk.carole.post(path, json={"email": world.eve.email, "read_again": True})
    assert shared.status_code == 201, shared.text
    eve = desk.browser(world.eve)
    assert authorize_sending(eve, google, world.google_account(world.eve)) == "connected"
    before = len(desk.delivered)
    assert desk.launch(eve)["no_emails"] is None
    shown = desk.batch(eve)
    assert (shown["status"], shown["held"], shown["can_automate"]) == ("draft", None, False)
    assert code(eve.post(f"{desk.path}/next", params={"by_rule": True})) == (
        404,
        "conversation_not_found",
    )
    assert code(eve.get(f"{RULES}/draft", params={"mission_id": desk.mission})) == (
        409,
        "rule_not_possible",
    )
    assert len(desk.delivered) == before and desk.rule()["sent_total"] == 0


# One invented word per text that only a rule holds.
WRITTEN = {"subject": "MaraboutObjet", "text": "AxolotlTexte", "address": "cormoran@ecole.example"}


def test_nothing_of_a_rule_is_kept_nor_logged(
    drive_world: World, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-8, FR-13: sealed while it is active, gone once it is over; numbers in the journal."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    desk = RuleDesk(
        drive_world,
        fake_google,
        students("Awa Diop;cormoran@ecole.example;120,50 €", "Bilal Sow;b@e.example;75 €"),
    )
    own = {"subject": WRITTEN["subject"], "text": f"{{Nom}} {WRITTEN['text']} {{Montant}}"}
    desk.activated(**(TERMS | own))
    assert words_in(stored(drive_world), WRITTEN) == set()
    desk.launch()
    assert words_in(stored(drive_world), WRITTEN) == set()
    desk.left_by_rule()
    assert WRITTEN["text"] in desk.delivered[-1].text
    desk.carole.post(f"{RULES}/stop-all")
    assert rows(drive_world, "email_rule_contents") == []
    journal = plain([drive_world.audit(org) for org in drive_world.organizations.values()])
    assert words_in(logged_by_the_platform(caplog) + journal, WRITTEN) == set()
