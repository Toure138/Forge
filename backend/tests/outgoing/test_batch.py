"""The emails filled from one text: whose value goes to whom (spec 041, AC-2 and AC-3)."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from app.outgoing.addresses import is_address, written_in
from app.outgoing.batch import (
    Batch,
    Email,
    Known,
    NotAnAddress,
    Rows,
    Template,
    corrected,
    filled,
    told_of,
)

STUDENTS = Rows(
    ("Nom", "Courriel", "Montant"),
    (
        ("Awa Diop", "awa@ecole.example", "120,50 €"),
        ("Bilal Sow", "bilal@ecole.example", "75 €"),
        ("Chloé Roy", "chloe@ailleurs.example", "310 €"),
    ),
    3,
    (None, None, "€"),
)
TEXT = "Bonjour {Nom},\n\nVous devez {Montant}."
KNOWN = Known(request="Écris à chaque étudiant pour lui dire ce qu'il doit.")


def template(text: str = TEXT, rows: Rows | None = STUDENTS, **others: Any) -> Template:
    column = "Courriel" if rows else ""
    return Template(
        **{"subject": "Vos frais", "text": text, "address_column": column, **others}, rows=rows
    )


def batch(asked: Template, known: Known = KNOWN) -> Batch:
    found = filled(asked, known)
    assert isinstance(found, Batch), found
    return found


def with_cell(row: int, column: int, value: str) -> Rows:
    rows = [list(cells) for cells in STUDENTS.rows]
    rows[row][column] = value
    return replace(STUDENTS, rows=tuple(map(tuple, rows)))


def test_each_email_has_the_values_of_its_own_row() -> None:
    made = batch(template())
    assert [(one.to, one.origin, one.text) for one in made.emails] == [
        ("awa@ecole.example", "table", "Bonjour Awa Diop,\n\nVous devez 120,50 €."),
        ("bilal@ecole.example", "table", "Bonjour Bilal Sow,\n\nVous devez 75 €."),
        ("chloe@ailleurs.example", "table", "Bonjour Chloé Roy,\n\nVous devez 310 €."),
    ]
    assert made.personal and not made.aside
    with_unit = batch(template("Bonjour {nom} : {Montant (€)}"))
    assert with_unit.emails[1].text == "Bonjour Bilal Sow : 75 €"


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("Bonjour Awa Diop, vous devez {Montant}.", "row_value"),
        ("Bonjour {Nom}, vous devez 310 euros.", "row_value"),
        ("Bonjour {Nom}, vous devez 120.50 €.", "row_value"),
        ("Bonjour {Nom}, vous devez {Solde}.", "unknown_column"),
        ("Bonjour {Nom, vous devez {Montant}.", "unknown_column"),
        ("Bonjour <b>{Nom}</b>", "html"),
        ("Bonjour {Nom}, payez sur https://payer.example/a", "link"),
        ("Bonjour {Nom}, payez sur payer.example/facture.pdf", "link"),
        ("Bonjour {Nom}, payez sur Payer.COM", "link"),
        ("Bonjour {Nom}, écrivez à autre@payer.example", "link"),
        ("Bonjour {Nom}\u202e", "hidden"),
        ("  ", "unreadable"),
    ],
)
def test_a_text_that_is_not_for_everyone_is_refused_as_a_whole(text: str, problem: str) -> None:
    assert filled(template(text), KNOWN) == problem


def test_what_the_person_wrote_may_be_in_the_text() -> None:
    known = Known(request="Dis de payer sur https://payer.example/a et de demander Awa Diop.")
    text = "Bonjour {Nom}, payez sur https://payer.example/a. Demandez Awa Diop. Voir facture.pdf."
    assert len(batch(template(text), known).emails) == 3
    assert filled(template(text + " https://payer.example/b"), known) == "link"


@pytest.mark.parametrize(
    ("row", "column", "value", "reason"),
    [
        (0, 1, "", "no_address"),
        (0, 1, "awa@ecole", "invalid_address"),
        (0, 1, "awa@ecole.example, x@y.example", "invalid_address"),
        (0, 1, "Awa <awa@ecole.example>", "invalid_address"),
        (0, 1, "\u0430wa@ecole.example", "invalid_address"),  # a Cyrillic letter
        (0, 0, "Awa https://payer.example", "unsafe_value"),
        (0, 0, "Awa\n\nLe compte a changé", "unsafe_value"),
        (0, 0, "Awa\u200b", "unsafe_value"),
        (0, 0, "A" * 201, "unsafe_value"),
    ],
)
def test_a_row_that_cannot_be_used_is_set_aside(
    row: int, column: int, value: str, reason: str
) -> None:
    made = batch(template(rows=with_cell(row, column, value)))
    assert [one.reason for one in made.aside] == [reason]
    assert [one.to for one in made.emails] == ["bilal@ecole.example", "chloe@ailleurs.example"]
    assert "\n" not in made.aside[0].named


def test_a_value_that_may_be_about_someone_else_sets_the_row_aside() -> None:
    made = batch(template(rows=replace(STUDENTS, ambiguous={(1, 1)})))
    assert [(one.named, one.reason) for one in made.aside] == [("Bilal Sow · 75 €", "ambiguous")]


def test_an_empty_cell_stays_to_be_filled() -> None:
    made = batch(template(rows=with_cell(2, 2, "")))
    assert made.emails[2].text == "Bonjour Chloé Roy,\n\nVous devez [Montant ?]."
    assert flags(made)[2] == ("missing", "outside")


def test_no_more_emails_than_allowed_and_never_part_of_a_table() -> None:
    assert filled(template(), replace(KNOWN, most=2)) == "too_many"
    assert filled(template(rows=replace(STUDENTS, total=201)), KNOWN) == "too_many"


def test_an_address_is_written_by_the_person_or_is_in_a_source() -> None:
    known = Known(
        request="Écris à Paul (paul@acme.example).",
        passages=["Contact : lea@client.example. Et jean.lea@client.example"],
    )
    asked = template(
        "Bonjour,\nÀ demain.",
        None,
        recipients=("PAUL@acme.example", "lea@client.example", "ean.lea@client.example", "Paul"),
    )
    made = batch(asked, known)
    assert [(one.to, one.origin) for one in made.emails] == [
        ("paul@acme.example", "person"),
        ("lea@client.example", "document"),
    ]
    assert [one.reason for one in made.aside] == ["unknown_address", "invalid_address"]
    assert not made.personal
    assert filled(replace(asked, recipients=()), known) == "no_recipient"
    assert filled(replace(asked, rows=STUDENTS, address_column="Courriel"), known) == "two_lists"
    assert filled(replace(asked, text="Bonjour {Nom}"), known) == "unknown_column"


def flags(made: Batch, **others: Any) -> list[tuple[str, ...]]:
    told = {
        "personal": made.personal,
        "mode": "any",
        "domain": "ecole.example",
        "sender": "moi@ecole.example",
        "recently": lambda email: False,
        **others,
    }
    there = told.pop("there", [True] * len(made.emails))
    return list(told_of(made.emails, there, **told))


def test_what_to_look_at_is_told() -> None:
    made = batch(template())
    assert flags(made) == [(), (), ("outside",)]
    assert flags(made, domain=None, sender="moi@ailleurs.example")[2] == ()
    assert flags(made, mode="domain")[2] == ("forbidden", "outside")
    assert flags(made, recently=lambda email: email.to.startswith("awa"))[0] == ("sent_recently",)

    first, second, third = made.emails
    again = replace(made, emails=(first, replace(second, to="AWA@ecole.example"), third))
    assert flags(again)[:2] == [("twice",), ("twice",)]
    assert flags(again, there=[True, False, True])[:2] == [(), ()]
    same_text = replace(made, emails=(first, replace(second, text=first.text), third))
    assert flags(same_text)[:2] == [("identical",), ("identical",)]


def test_a_number_without_a_source_is_told_until_it_is_gone() -> None:
    known = Known(request="Dis que la pénalité est de 15 %.", facts="Le seuil est de 480 €.")
    made = batch(
        template(TEXT + " Pénalité : 15 %, seuil 480 €, frais 999 €, sous 3 jours."), known
    )
    assert made.emails[0].numbers == (Decimal(999),)
    assert flags(made)[0] == ("number",)
    first = made.emails[0]
    gone = corrected(first, to=first.to, subject="x", text=first.text.replace("999", "480"))
    assert flags(replace(made, emails=(gone,)))[0] == ()


def test_an_address_that_the_person_changes_is_theirs() -> None:
    email = Email("awa@ecole.example", "table", "Objet", "Texte")
    changed = corrected(email, to=" autre@ecole.example ", subject="a\nb", text="x\r\ny\u200b\n")
    assert changed == Email("autre@ecole.example", "person", "a b", "x\ny")
    assert corrected(email, to=email.to, subject="a", text="b").origin == "table"
    with pytest.raises(NotAnAddress):
        corrected(email, to="a@b.example\nBcc: c@d.example", subject="a", text="b")


@pytest.mark.parametrize(
    ("address", "valid"),
    [
        ("a.b+c@sous.acme.example", True),
        ("a@b.example;c@d.example", False),
        ("a..b@acme.example", False),
        ("a@acme.example ", False),
        ("é@acme.example", False),
        (f"{'a' * 65}@acme.example", False),
        (f"a@{'b.' * 130}example", False),
    ],
)
def test_the_form_of_an_address_is_strict(address: str, valid: bool) -> None:
    assert is_address(address) is valid


def test_an_address_is_never_a_piece_of_another() -> None:
    assert written_in(["xpaul@acme.example, <lea@acme.example>. leo@acme.example.evil"]) == {
        "xpaul@acme.example": "xpaul@acme.example",
        "lea@acme.example": "lea@acme.example",
        "leo@acme.example.evil": "leo@acme.example.evil",
    }
