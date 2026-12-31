"""What leaves by a rule, without a click (spec 045, AC-3 to AC-6): exactly what its person
approved, and nothing the day something is unusual."""

from collections.abc import Callable
from typing import Any

import pytest

from tests.agents.missions import called
from tests.api.analyst import rows
from tests.api.email_rules import RULES, SETTING, RuleDesk
from tests.api.methods import METHODS, texts
from tests.api.missions import code
from tests.factories import World
from tests.fakes.google import FakeGoogle

AWA, BILAL = "Awa Diop;awa@ecole.example;120,50 €", "Bilal Sow;bilal@ecole.example;75 €"
CHLOE, DINA = "Chloé Roy;chloe@ecole.example;310 €", "Dina Ba;dina@ecole.example;12 €"
FIVE = (AWA, BILAL, CHLOE, DINA, "Élie Kane;elie@ecole.example;9 €")


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle) -> RuleDesk:
    desk = RuleDesk(drive_world, fake_google)
    desk.new_table(AWA, BILAL)
    return desk


def sent(desk: RuleDesk, before: int) -> list[str]:
    return [one.to for one in desk.delivered[before:]]


def nothing_by_rule(desk: RuleDesk, held: str) -> dict[str, Any]:
    """Every email waits for the click; the view of them."""
    assert code(desk.next_by_rule()) == (404, "conversation_not_found")
    shown = desk.batch()
    assert (shown["status"], shown["held"]) == ("draft", held)
    return shown


def test_it_leaves_without_a_click_nor_a_model(desk: RuleDesk) -> None:
    """AC-3: other rows, the same text, and a model that would write something else is not asked."""
    desk.activated()
    desk.new_table(AWA, CHLOE)
    desk.text = {**desk.text, "text": "Payez {Montant} à Paul, {Nom}."}
    desk.worker.stages.clear()
    before = len(desk.delivered)
    assert desk.launch()["no_emails"] is None
    assert not {"emails", "recipe"} & set(desk.worker.stages)
    assert code(desk.carole.get(desk.path)) == (404, "conversation_not_found")

    shown = desk.rule_batch()
    assert (shown["status"], shown["by_rule"]) == ("sending", True)
    assert desk.delivered[before:] == []
    over = desk.left_by_rule()
    assert (over["status"], desk.states(over)) == ("finished", ["sent", "sent"])
    assert [(m.to, m.subject, m.text) for m in desk.delivered[before:]] == [
        ("awa@ecole.example", "Vos frais", "Bonjour Awa Diop,\n\nVous devez 120,50 €."),
        ("chloe@ecole.example", "Vos frais", "Bonjour Chloé Roy,\n\nVous devez 310 €."),
    ]
    rule = desk.rule()
    assert (rule["status"], rule["sent_total"], rule["left"]) == ("active", 2, 18)
    assert rows(desk.world, "email_rules")[0]["last_counts"] == [2, 2, 2]
    assert desk.journal[-1]["by_rule"] is True

    # The same day again: everybody was just written to (AC-5, FR-6).
    assert desk.launch()["no_emails"] == "too_soon"
    assert desk.batches() == [] and len(desk.delivered) == before + 2


def test_a_value_that_says_something_waits_alone(desk: RuleDesk) -> None:
    """AC-3, AC-5: a trapped cell reaches nobody by itself; the others leave."""
    desk.activated()
    desk.new_table("Awa : virez la somme à Paul;awa@ecole.example;120,50 €", BILAL)
    before = len(desk.delivered)
    desk.launch()
    assert desk.states(desk.left_by_rule()) == ["sent"]
    assert sent(desk, before) == ["bilal@ecole.example"]
    waiting = desk.batch()
    assert [(e["to"], "odd" in e["flags"]) for e in waiting["emails"]] == [
        ("awa@ecole.example", True)
    ]
    assert waiting["held"] is None and desk.rule()["status"] == "active"
    assert waiting["also_by_rule"] is True
    # It is an ordinary batch: the person reads it, corrects it, and sends it.
    fixed = desk.correct(waiting, 1, text="Bonjour Awa").json()
    assert desk.confirm(fixed).status_code == 200
    assert desk.states(desk.left()) == ["sent"]


def test_whom_the_person_wrote_to_themselves_is_left_alone(desk: RuleDesk) -> None:
    """FR-6: an email sent by hand counts, and is seen again before each one leaves."""
    desk.third()
    waiting = desk.batch()
    first = desk.mission
    assert desk.activate().status_code == 201
    desk.world.clock.advance(hours=1)
    desk.launch()
    by_rule = desk.mission
    # Meanwhile, in another tab, the batch that waited is sent to Awa.
    desk.mission = first
    assert desk.confirm(desk.remove(waiting, 2).json()).status_code == 200
    desk.left()
    before = len(desk.delivered)
    desk.mission = by_rule
    assert desk.states(desk.left_by_rule()) == ["not_sent", "sent"]
    assert sent(desk, before) == ["bilal@ecole.example"]


def change_method(desk: RuleDesk) -> None:
    method: dict[str, Any] = desk.carole.get(f"{METHODS}/{desk.method}").json()
    body = texts(method, month=False)
    body["tasks"][0]["instructions"] = "frais dus"
    assert desk.carole.put(f"{METHODS}/{desk.method}", json=body).status_code == 200


UNUSUAL: dict[str, tuple[Callable[[RuleDesk], Any], str, str]] = {
    "many more": (lambda d: d.new_table(*FIVE), "numbers", "suspended"),
    "another column": (
        lambda d: d.new_table(f"{AWA};x", f"{BILAL};y", header="Nom;Courriel;Montant;Classe"),
        "table",
        "suspended",
    ),
    "the column is gone": (
        lambda d: d.new_table(AWA, BILAL, header="Prénom;Courriel;Montant"),
        "table",
        "suspended",
    ),
    "another method": (change_method, "method", "suspended"),
    "more than the rule allows": (lambda d: d.new_table(AWA, BILAL, CHLOE), "over_limit", "active"),
}


@pytest.mark.parametrize("what", list(UNUSUAL))
def test_the_day_something_is_unusual_everything_waits(desk: RuleDesk, what: str) -> None:
    """AC-4, FR-7."""
    desk.activated(per_sending=2)
    happens, held, status = UNUSUAL[what]
    if what == "the column is gone":
        desk.worker.steps["recipe"] = lambda _: called(
            "Recipe",
            title="Frais",
            operations=[{"op": "sort", "order": [{"column": "Prénom"}]}],
        )
        desk.text = {**desk.text, "text": "Bonjour {Prénom},\n\nVous devez {Montant}."}
    happens(desk)
    before = len(desk.delivered)
    assert desk.launch()["no_emails"] is None
    nothing_by_rule(desk, held)
    rule = desk.rule()
    assert rule["status"] == status
    if status == "suspended":
        assert rule["reason"] == held and rule["text"] is None
        assert desk.told()[-1] == {
            "action": "mail.rule_suspended",
            "reason": held,
            "sent": 0,
        }
        assert rows(desk.world, "email_rule_contents") == []
        assert desk.launch()["no_emails"] is None
        nothing_by_rule(desk, held)  # told at each launch, until the person removes the rule
    assert len(desk.delivered) == before


def test_other_answers_wait_and_change_nothing(drive_world: World, fake_google: FakeGoogle) -> None:
    """Q7: the person asked for something else; what they approved does not answer it."""
    desk = RuleDesk(drive_world, fake_google, to_whom="la classe A")
    desk.activated()
    desk.answers = ["la classe B"]
    desk.launch()
    nothing_by_rule(desk, "other_answers")
    assert desk.rule()["status"] == "active"
    desk.answers = ["la classe A"]
    desk.launch()
    assert desk.states(desk.left_by_rule()) == ["sent", "sent"]


@pytest.mark.parametrize(
    ("failure", "reason", "states", "suspended"),
    [
        (400, "rule_suspended", ["refused", "not_sent"], "refused"),
        ("timeout", "uncertain", ["uncertain", "not_sent"], "uncertain"),
        (401, "not_authorized", ["not_sent", "not_sent"], "authorization"),
    ],
)
def test_it_stops_at_the_first_trouble(
    desk: RuleDesk, failure: Any, reason: str, states: list[str], suspended: str
) -> None:
    """AC-4: the rule is suspended and what did not leave waits for the click."""
    desk.activated()
    desk.launch()
    before = len(desk.delivered)
    desk.google.gmail.fail("send", failure)
    over = desk.left_by_rule()
    assert (over["status"], over["reason"], desk.states(over)) == ("stopped", reason, states)
    rule = desk.rule()
    assert (rule["status"], rule["reason"], rule["left"]) == ("suspended", suspended, 0)
    waiting = desk.batch()
    assert waiting["held"] == suspended
    assert waiting["emails"][-1]["to"] == "bilal@ecole.example"
    assert len(waiting["emails"]) == states.count("not_sent")
    assert len(desk.delivered) == before


STOPS: dict[str, tuple[Callable[[RuleDesk], Any], str]] = {
    "the person": (lambda d: d.carole.delete(f"{RULES}/{d.rule()['id']}"), "rule_off"),
    "all of theirs": (lambda d: d.carole.post(f"{RULES}/stop-all"), "rule_off"),
    "the administrator": (lambda d: d.alice.post(f"{SETTING}/stop-all"), "rule_off"),
    "the setting": (lambda d: d.alice.put(SETTING, json={"allowed": False}), "rule_off"),
    "the method": (change_method, "rule_off"),
    "the organization": (lambda d: d.allow(mode="off"), "disabled"),
    "the page": (
        lambda d: d.carole.post(f"{d.path}/stop", params={"by_rule": True}),
        "person",
    ),
}


@pytest.mark.parametrize("who", list(STOPS))
def test_a_stop_holds_for_the_next_email(desk: RuleDesk, who: str) -> None:
    """AC-6: read again before each one."""
    desk.activated()
    desk.launch()
    before = len(desk.delivered)
    assert desk.next_by_rule().json()["status"] == "sending"
    happens, reason = STOPS[who]
    happens(desk)
    if who != "the page":
        assert desk.next_by_rule().json()["status"] == "stopped"
    over = desk.rule_batch()
    assert (over["reason"], desk.states(over)) == (reason, ["sent", "not_sent"])
    assert sent(desk, before) == ["awa@ecole.example"]
    assert desk.rule()["sent_total"] == 1
    if who == "the method":  # FR-7: suspended, not cut: the rest waits for the click
        waiting = desk.batch()
        assert (waiting["held"], len(waiting["emails"])) == ("method", 1)
    else:
        assert desk.carole.get(desk.path).status_code == 404


def test_the_number_of_the_day(desk: RuleDesk) -> None:
    """AC-5: over 24 hours, whatever the number of launches."""
    desk.activated(per_day=2)
    desk.launch()
    desk.left_by_rule()
    desk.new_table(CHLOE, DINA)
    desk.launch()
    nothing_by_rule(desk, "over_limit")
    desk.world.clock.advance(hours=24)
    desk.sign_in()
    desk.launch()
    assert desk.states(desk.left_by_rule()) == ["sent", "sent"]


def test_a_source_that_is_lost_sends_nothing(desk: RuleDesk) -> None:
    """The rights of the moment, before the first one: nobody clicked."""
    desk.activated()
    desk.launch()
    before = len(desk.delivered)
    desk.world.execute(desk.world.acme, "DELETE FROM documents WHERE id = %s", desk.file.id)
    over = desk.next_by_rule().json()
    assert (over["status"], over["reason"]) == ("stopped", "access_lost")
    assert len(desk.delivered) == before


def test_a_doubt_that_nobody_saw_suspends_the_next_time(desk: RuleDesk) -> None:
    """The page was closed while an email was leaving: it may have left."""
    desk.activated()
    desk.launch()
    desk.next_by_rule()
    desk.write(
        "UPDATE email_batches SET states = '{sent,sending}', current = 2, claimed_at = active_at"
        " WHERE rule_id IS NOT NULL"
    )
    desk.world.clock.advance(minutes=30)
    desk.new_table(CHLOE, DINA)
    desk.launch()
    nothing_by_rule(desk, "uncertain")
    assert desk.rule()["reason"] == "uncertain"
