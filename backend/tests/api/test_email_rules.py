"""Making a rule by which emails leave without a click (spec 045, AC-1): the draft, the trial and
the activation, from emails that wait on the screen of their person."""

from typing import Any

import pytest

from tests.api.analyst import rows
from tests.api.email_rules import PLACES, RULES, SETTING, TERMS, RuleDesk
from tests.api.methods import METHODS, texts
from tests.api.missions import code
from tests.factories import World
from tests.fakes.google import FakeGoogle


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle) -> RuleDesk:
    return RuleDesk(drive_world, fake_google)


def test_a_rule_from_the_third_batch(desk: RuleDesk) -> None:
    """AC-1: the draft, the trial, then the click; nothing leaves, and nothing is readable."""
    shown = desk.third()
    assert shown["can_automate"] is True and shown["by_rule"] is False
    sent = len(desk.delivered)

    draft = desk.draft().json()
    assert (draft["subject"], draft["text"]) == (TERMS["subject"], TERMS["text"])
    assert draft["places"] == PLACES
    assert draft["columns"] == ["Nom", "Courriel", "Montant"]
    assert [one["name"] for one in draft["sources"]] == ["frais.csv"]
    assert draft["steps"] and draft["recipients"] == []
    assert (draft["most"], draft["replaces"]) == (30, False)

    tried = desk.trial().json()
    assert [one["to"] for one in tried["emails"]] == ["awa@ecole.example", "bilal@ecole.example"]
    assert "Vous devez 75 €." in tried["emails"][1]["text"]
    assert (tried["waiting"], tried["soon"], tried["set_aside"]) == ([], 0, 1)
    assert rows(desk.world, "email_rules") == []

    made = desk.activate()
    assert made.status_code == 201, made.text
    rule = made.json()
    assert (rule["status"], rule["reason"], rule["left"]) == ("active", None, 20)
    assert (rule["text"], rule["method"]) == (TERMS["text"], "Relances")
    assert desk.draft().json()["replaces"] is True
    assert len(desk.delivered) == sent and desk.batch()["status"] == "draft"

    (row,) = rows(desk.world, "email_rules")
    assert row["last_counts"] == [2, 2]
    (content,) = rows(desk.world, "email_rule_contents")
    for clear in (b"Bonjour", b"frais", b"Courriel"):
        assert clear not in bytes(content["content"])
    assert desk.told() == [
        {
            "action": "mail.rule_activated",
            "per_sending": 10,
            "per_day": 20,
            "every_days": 7,
            "days": 60,
        }
    ]


def test_a_text_of_the_person_and_what_the_trial_refuses(desk: RuleDesk) -> None:
    """The text is theirs, links and numbers included; a value that is written in it is not."""
    desk.third()
    own = "Bonjour {Nom}, réglez {Montant} sur https://ecole.example avant 18 h (poste 4512)."
    assert desk.trial(text=own).status_code == 200
    for changes, reason in (
        ({"text": "Bonjour Awa Diop, vous devez {Montant}.", "places": PLACES[1:]}, "row_value"),
        ({"text": "Bonjour {Nom}."}, "kinds"),
        ({"places": [*PLACES, PLACES[0]]}, "kinds"),
        ({"text": "Bonjour {Prénom}.", "places": [{"name": "Prénom", "kind": "name"}]},
         "unknown_column"),
        ({"text": "<b>{Nom}</b> {Montant}"}, "html"),
        ({"text": ""}, "kinds"),
        ({"places": [PLACES[0], PLACES[1] | {"kind": "date"}]}, "nothing"),
        ({"per_sending": 1}, "over_limit"),
        ({"per_day": 1}, "over_limit"),
    ):  # fmt: skip
        refused = desk.trial(**changes)
        assert code(refused) == (422, "rule_incomplete"), changes
        assert refused.json()["reason"] == reason, changes
    for wrong in ({"per_sending": 31}, {"per_day": 0}, {"every_days": 1}, {"days": 91}):
        assert desk.trial(**wrong).status_code == 422, wrong


def test_the_trial_that_is_on_the_screen_and_no_other(desk: RuleDesk) -> None:
    """AC-1: another text, another limit, another version, or an old sign-in: no rule."""
    shown = desk.third()
    digest = desk.trial().json()["digest"]
    other = desk.terms(text="Bonjour {Nom}, payez {Montant}.") | {"digest": digest}
    assert code(desk.carole.post(RULES, json=other)) == (409, "rule_changed")
    longer = desk.terms(days=90) | {"digest": digest}
    assert code(desk.carole.post(RULES, json=longer)) == (409, "rule_changed")

    body = desk.terms() | {"digest": digest}
    assert desk.remove(shown, 1).status_code == 200
    assert code(desk.carole.post(RULES, json=body)) == (409, "emails_changed")

    desk.world.clock.advance(minutes=10)
    assert code(desk.activate()) == (403, "recent_login_required")
    assert rows(desk.world, "email_rules") == []
    desk.sign_in()
    assert desk.activate().status_code == 201


def test_two_batches_by_hand_and_one_s_own_method(desk: RuleDesk) -> None:
    """FR-1: neither one batch, nor one that went wrong, nor a method that was received."""
    assert desk.by_hand()["status"] == "finished"
    desk.launch()
    assert desk.batch()["can_automate"] is False
    assert code(desk.draft()) == (409, "rule_too_early")
    desk.google.gmail.fail("send", 400)
    assert desk.confirm(desk.batch()).status_code == 200
    assert "refused" in desk.states(desk.left())
    desk.launch()
    assert code(desk.trial()) == (409, "rule_too_early")
    assert desk.by_hand()["status"] == "finished"
    desk.launch()
    assert desk.batch()["can_automate"] is True

    # An ordinary Mission has no method, and what it keeps says nothing of the calculation.
    ordinary = desk.prepared()
    assert ordinary["can_automate"] is False
    assert code(desk.draft()) == (409, "rule_not_possible")


def test_where_no_rule_is_allowed(desk: RuleDesk) -> None:
    desk.third()
    assert desk.alice.put(SETTING, json={"allowed": False}).json() == {
        "allowed": False,
        "rules": [],
    }
    assert desk.batch()["can_automate"] is False
    assert code(desk.trial()) == (409, "rules_disabled")
    assert desk.alice.put(SETTING, json={"allowed": True}).status_code == 200
    desk.allow(mode="domain", domain="ailleurs.example")
    refused = desk.trial()
    assert (code(refused), refused.json()["reason"]) == ((422, "rule_incomplete"), "nothing")
    desk.allow()
    desk.disconnect()
    assert code(desk.trial()) == (409, "emails_not_authorized")


def test_a_new_rule_takes_the_place_of_the_former_one(desk: RuleDesk) -> None:
    desk.third()
    first = desk.activate().json()["id"]
    second = desk.activate(per_day=10).json()["id"]
    found = {one["id"]: one for one in desk.carole.get(RULES).json()["rules"]}
    assert (found[first]["status"], found[first]["reason"]) == ("ended", "replaced")
    assert found[first]["text"] is None and found[second]["status"] == "active"
    assert len(rows(desk.world, "email_rule_contents")) == 1


def test_a_list_that_the_person_wrote(drive_world: World, fake_google: FakeGoogle) -> None:
    """Without a table: the addresses that they wrote, and no other."""
    desk = RuleDesk(drive_world, fake_google, to_whom="awa@ecole.example bilal@ecole.example")
    desk.text = {
        "subject": "Réunion",
        "text": "La réunion a lieu lundi.",
        "recipients": ["awa@ecole.example", "bilal@ecole.example"],
    }
    assert {one["origin"] for one in desk.third()["emails"]} == {"person"}
    draft = desk.draft().json()
    assert draft["recipients"] == desk.text["recipients"]
    assert (draft["places"], draft["columns"], draft["steps"]) == ([], [], [])
    made = desk.activate(subject="Réunion", text="La réunion a lieu lundi.", places=[])
    assert made.status_code == 201, made.text
    assert made.json()["recipients"] == desk.text["recipients"]


def test_a_change_of_the_method_is_not_the_method_of_the_rule(desk: RuleDesk) -> None:
    desk.activated()
    method: dict[str, Any] = desk.carole.get(f"{METHODS}/{desk.method}").json()
    renamed = texts(method, month=False, name="Autre nom")
    assert desk.carole.put(f"{METHODS}/{desk.method}", json=renamed).status_code == 200
    assert desk.rule()["status"] == "active"
