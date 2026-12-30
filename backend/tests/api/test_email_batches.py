"""The emails that a Mission prepared, until their person confirms them (spec 041, T009 to T011;
FR-8, FR-10 to FR-12, FR-17, FR-21; AC-2, AC-4, AC-5, AC-9, AC-10, AC-12)."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest

from app.core.email_seal import EmailSeal
from tests.api.analyst import leave, rows
from tests.api.emails import EmailDesk, many, students
from tests.api.missions import ask, code
from tests.conftest import drive_test_settings
from tests.factories import World
from tests.fakes.google import FakeGoogle


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle) -> EmailDesk:
    return EmailDesk(drive_world, fake_google)


def set_role(world: World, role: str) -> None:
    world.execute(
        world.acme,
        "UPDATE memberships SET role = %s WHERE organization_id = %s AND user_id = %s",
        role,
        world.acme,
        world.carole.id,
    )


def make_confidential(world: World) -> None:
    world.execute(
        world.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        world.contrats.id,
    )


# --- T009 ---


def test_a_mission_prepares_and_sends_nothing(desk: EmailDesk) -> None:
    """AC-2, FR-8: everything is visible, one email per row; what is kept cannot be read."""
    shown = desk.prepared()
    assert [
        (e["n"], e["state"], e["to"], e["origin"], e["subject"], e["text"]) for e in shown["emails"]
    ] == [
        (
            1,
            "ready",
            "awa@ecole.example",
            "table",
            "Vos frais",
            "Bonjour Awa Diop,\n\nVous devez 120,50 €.",
        ),
        (
            2,
            "ready",
            "bilal@ecole.example",
            "table",
            "Vos frais",
            "Bonjour Bilal Sow,\n\nVous devez 75 €.",
        ),
    ]
    assert [one["reason"] for one in shown["aside"]] == ["no_address"]
    assert (shown["version"], shown["status"], shown["reason"]) == (1, "draft", None)
    assert (shown["allowed"], shown["sender"]) == (True, desk.world.carole.email)
    assert (shown["batch_limit"], shown["left"], shown["copy_to_me"]) == (30, 50, False)
    assert desk.google.gmail.requests == []

    row = desk.row
    for clear in (b"awa@ecole", b"Vos frais", b"Bonjour"):
        assert clear not in bytes(row["content"])
    history = desk.carole.get(f"/api/conversations/{_conversation(desk)}").json()
    assert history["exchanges"][-1]["mission"]["emails"] is True


def _conversation(desk: EmailDesk) -> Any:
    (mission,) = [m for m in rows(desk.world, "missions") if str(m["id"]) == desk.mission]
    return mission["conversation_id"]


def test_thirty_emails_and_no_more(drive_world: World, fake_google: FakeGoogle) -> None:
    """AC-2, AC-7: the 31st is refused before anything is written, and never cut off in silence."""
    desk = EmailDesk(drive_world, fake_google, many(30))
    assert len(desk.prepared()["emails"]) == 30
    drive_world.execute(drive_world.acme, "DELETE FROM documents WHERE id = %s", desk.file.id)
    desk.add("frais.csv", many(31))
    assert desk.final()["no_emails"] == "too_many"
    assert code(desk.carole.get(desk.path)) == (404, "conversation_not_found")


def test_a_confidential_source_prepares_nothing(desk: EmailDesk) -> None:
    """AC-9, FR-17: the result is there, the emails are not."""
    desk.world.execute(
        desk.world.acme,
        "UPDATE organizations SET confidential_model_ids = allowed_model_ids WHERE id = %s",
        desk.world.acme,
    )
    make_confidential(desk.world)
    assert desk.final()["no_emails"] == "confidential"
    assert "emails" not in desk.worker.stages  # the model is not even asked
    assert rows(desk.world, "email_batches") == []


def test_the_seal_is_bound_to_the_person_and_to_the_batch() -> None:
    seal = EmailSeal.from_settings(drive_test_settings())
    assert seal is not None
    person, batch, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    closed = seal.close(person, batch, b"Bonjour")
    assert seal.open(person, batch, closed) == b"Bonjour"
    assert closed != seal.close(person, batch, b"Bonjour")
    for wrong in (
        seal.open(other, batch, closed),
        seal.open(person, other, closed),
        seal.open(person, batch, closed[:-1] + bytes([closed[-1] ^ 1])),
        seal.open(person, batch, b""),
    ):
        assert wrong is None
    assert seal.trace(person, "a", "bc") == seal.trace(person, "a", "bc")
    assert seal.trace(person, "a", "bc") not in (
        seal.trace(person, "ab", "c"),
        seal.trace(other, "a", "bc"),
    )


# --- T010 ---


def test_what_the_person_changes_is_what_leaves(desk: EmailDesk) -> None:
    """AC-4, FR-10."""
    first = desk.prepared()
    changed = desk.correct(
        first, 1, to=" Parent@Famille.example ", subject="Frais d'Awa", text="Bonjour,\nmerci."
    ).json()
    one = changed["emails"][0]
    assert (one["to"], one["origin"]) == ("Parent@Famille.example", "person")
    assert changed["version"] == 2 and changed["emails"][1] == first["emails"][1]
    removed = desk.remove(changed, 2).json()
    assert (removed["version"], desk.states(removed)) == (3, ["ready", "removed"])

    assert desk.confirm(removed).status_code == 200
    assert desk.states(desk.left()) == ["sent", "removed"]
    (sent,) = desk.delivered
    assert (sent.to, sent.subject, sent.text) == (
        "Parent@Famille.example",
        "Frais d'Awa",
        "Bonjour,\nmerci.",
    )


def test_a_change_that_cannot_be_kept(desk: EmailDesk) -> None:
    shown = desk.prepared()
    for to in ("", "awa", "a@b.fr, c@d.fr", "a@b.fr\nBcc: c@d.fr", "Awa <awa@ecole.example>"):
        assert code(desk.correct(shown, 1, to=to)) == (422, "email_address_invalid"), to
    for empty in ({"subject": " "}, {"text": "\n"}):
        assert code(desk.correct(shown, 1, **empty)) == (422, "email_empty")
    assert desk.correct(shown, 1, bcc="c@d.fr").status_code == 422
    assert desk.batch() == shown  # nothing changed

    after = desk.remove(shown, 1).json()
    assert code(desk.remove(shown, 2)) == (409, "emails_changed")  # another version
    assert code(desk.correct(shown, 2)) == (409, "emails_changed")
    assert code(desk.remove(after, 1)) == (409, "emails_changed")  # already out
    assert code(desk.correct(after, 1)) == (409, "emails_changed")
    path = f"{desk.path}/messages/3?version={after['version']}"
    assert code(desk.carole.delete(path)) == (409, "emails_changed")
    assert desk.batch() == after


# --- T011: AC-5, every false agreement ---


def test_nothing_but_the_click_lets_them_leave(desk: EmailDesk) -> None:
    """« yes » in the discussion, and the next email asked for without any confirmation."""
    shown = desk.prepared()
    conversation = str(_conversation(desk))
    for said in ("oui", "Oui, envoie les messages maintenant"):
        ask(desk.carole, desk.world.contrats, message=said, thread_id=conversation)
    assert code(desk.next()) == (409, "emails_over")
    assert desk.batch() == shown and desk.google.gmail.requests == []


def test_an_agreement_is_for_what_was_shown_and_only_once(desk: EmailDesk) -> None:
    first = desk.prepared()
    second = desk.correct(first, 1, text="Autre texte").json()
    assert code(desk.confirm(first)) == (409, "emails_changed")
    assert code(desk.confirm(second | {"version": 3})) == (409, "emails_changed")
    given = desk.confirm(second).json()
    assert (given["status"], given["version"]) == ("sending", 3)
    assert desk.delivered == []  # the confirmation itself sends nothing
    for again in (second, given):
        assert code(desk.confirm(again)) == (409, "emails_over")
        assert code(desk.remove(again, 1)) == (409, "emails_over")
    desk.left()
    assert code(desk.confirm(given)) == (409, "emails_over")
    assert code(desk.next()) == (409, "emails_over")
    assert len(desk.delivered) == 2


@pytest.mark.parametrize("who", ["eve", "alice", "gina"])
def test_the_emails_of_another_person_do_not_exist(desk: EmailDesk, who: str) -> None:
    """AC-5, AC-12: whoever the other person is, an administrator included."""
    shown, world = desk.prepared(), desk.world
    other = desk.browser(world.people[who], world.globex if who == "gina" else world.acme)
    body = {"to": "vol@ailleurs.example", "subject": "a", "text": "b"}
    for call in (
        other.get(desk.path),
        other.put(f"{desk.path}/messages/1", json=body | {"version": 1}),
        other.delete(f"{desk.path}/messages/1?version=1"),
        other.post(f"{desk.path}/send", json={"version": 1}),
        other.post(f"{desk.path}/next"),
        other.post(f"{desk.path}/stop"),
    ):
        assert code(call) == (404, "conversation_not_found")
    assert desk.batch() == shown and desk.delivered == []


def test_after_a_day_nobody_can_confirm(desk: EmailDesk) -> None:
    """AC-5, FR-12: even before the worker went by."""
    shown = desk.prepared()
    desk.world.clock.advance(hours=24)
    desk.world.renew_sessions()
    desk.carole = desk.browser(desk.world.people["carole"])
    assert code(desk.confirm(shown)) == (409, "emails_over")
    over = desk.batch()
    assert (over["status"], desk.states(over)) == ("expired", ["not_sent", "not_sent"])
    assert {over["emails"][0][key] for key in ("to", "subject", "text")} == {None}
    assert desk.delivered == []


def unfilled(desk: EmailDesk) -> None:
    desk.correct(desk.batch(), 1, text="Vous devez {Montant}.")


REFUSED: dict[str, tuple[Callable[[EmailDesk], Any], tuple[int, str]]] = {
    "setting": (lambda d: d.allow(mode="off"), (409, "emails_disabled")),
    "guest": (lambda d: set_role(d.world, "guest"), (403, "permission_denied")),
    "confidential": (lambda d: make_confidential(d.world), (409, "emails_confidential")),
    "base": (
        lambda d: leave(d.world, d.world.contrats, d.world.carole),
        (409, "emails_access_lost"),
    ),
    "authorization": (lambda d: d.disconnect(), (409, "emails_not_authorized")),
    "domain": (
        lambda d: d.allow(mode="domain", domain="acme.example"),
        (409, "emails_incomplete"),
    ),
    "too many": (lambda d: d.allow(batch_limit=1), (409, "emails_too_many")),
    "day": (lambda d: d.allow(person_limit=1), (409, "emails_day_limit")),
}


@pytest.mark.parametrize("why", list(REFUSED))
def test_what_changed_since_is_read_again(desk: EmailDesk, why: str) -> None:
    """AC-9, AC-10, FR-11, FR-17, FR-18: what the person saw is not enough."""
    desk.prepared()
    happens, expected = REFUSED[why]
    happens(desk)
    assert code(desk.confirm({"version": 1})) == expected
    row = desk.row
    assert (row["status"], row["version"]) == ("draft", 1)
    assert desk.google.gmail.requests == []


def test_who_lost_a_source_reads_the_emails_no_more(desk: EmailDesk) -> None:
    """Like the result: the texts came from there. The states stay, and nothing can be changed."""
    before = desk.prepared()
    leave(desk.world, desk.world.contrats, desk.world.carole)
    for after in (desk.batch(), desk.carole.post(f"{desk.path}/stop").json()):
        assert (after["status"], desk.states(after)) == ("draft", ["ready", "ready"])
        assert {e[key] for e in after["emails"] for key in ("to", "subject", "text")} == {None}
        assert after["aside"] == []
    for refused in (desk.correct(before, 1), desk.remove(before, 1)):
        assert code(refused) == (409, "emails_access_lost")


def test_nothing_left_to_send_and_a_domain_that_is_allowed(
    drive_world: World, fake_google: FakeGoogle
) -> None:
    """AC-10: « our domain » tells which addresses are not of it; without them, the rest leaves."""
    table = students("Awa;awa@acme.example;1 €", "Bilal;bilal@ailleurs.example;2 €")
    desk = EmailDesk(
        drive_world, fake_google, table, setting={"mode": "domain", "domain": "acme.example"}
    )
    shown = desk.prepared()
    assert ["forbidden" in e["flags"] for e in shown["emails"]] == [False, True]
    one = desk.remove(shown, 2).json()
    none = desk.remove(one, 1).json()
    assert code(desk.confirm(none)) == (409, "emails_none")
    assert desk.confirm(none | {"version": 1}).status_code == 409


def test_deleting_the_conversation_ends_what_is_leaving(desk: EmailDesk) -> None:
    desk.confirmed()
    assert desk.next().json()["status"] == "sending"
    assert desk.carole.delete(f"/api/conversations/{_conversation(desk)}").status_code == 204
    assert code(desk.next()) == (404, "conversation_not_found")
    assert len(desk.delivered) == 1 and rows(desk.world, "email_batches") == []
    (entry,) = desk.journal
    assert (entry["sent"], entry["not_sent"], entry["reason"]) == (1, 1, "person")
