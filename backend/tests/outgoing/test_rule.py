"""What a rule lets leave without a click (spec 045, AC-3): only the emails that its person would
have written, with values of the kinds that they chose."""

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest

from app.outgoing.batch import (
    Basis,
    Batch,
    Email,
    FixedCalculation,
    FixedTable,
    Rows,
)
from app.outgoing.rule import (
    Judged,
    RuleContent,
    digest_of,
    is_of_kind,
    is_unusual,
    judged,
    kind_of,
    same_calculation,
    too_many_refused,
    written,
)

ROWS = Rows(
    ("Nom", "Courriel", "Montant", "Échéance", "Facture"),
    (
        ("Awa Diop", "awa@ecole.example", "120,50 €", "15/01/2027", "F-2026/12"),
        ("Bilal Sow", "bilal@ecole.example", "75 €", "31/01/2027", "F-2026/13"),
    ),
    2,
    (None, None, "€", None, None),
)
TABLE = FixedTable(knowledge_base_id=UUID(int=1), name="frais.xlsx", sheet=0)
CALCULATION = FixedCalculation(
    place=1,
    recipes={},
    asked=(),
    tables=(TABLE,),
    columns=ROWS.columns,
    units=(None, None, "€", None, None),
    steps=("Garder les lignes où Solde dépasse 0.",),
)
CONTENT = RuleContent(
    plan="0" * 64,
    subject="Vos frais",
    text="Bonjour {Nom},\n\nVous devez {Montant} avant le {Échéance} ({Facture}).",
    kinds={"Nom": "name", "Montant": "number", "Échéance": "date", "Facture": "reference"},
    calculation=CALCULATION,
    address_column="Courriel",
)


def emails(content: RuleContent = CONTENT, rows: Rows | None = ROWS) -> tuple[Email, ...]:
    made = written(content, rows, 30)
    assert isinstance(made, Batch), made
    return made.emails


def verdict(
    found: tuple[Email, ...], content: RuleContent = CONTENT, rows: Rows | None = ROWS, **more: Any
) -> Judged:
    says: dict[str, Any] = {"allowed": lambda _: True, "soon": lambda _: False, **more}
    return judged(found, content, rows, **says)


def with_cell(column: str, value: str) -> Rows:
    first = list(ROWS.rows[0])
    first[ROWS.columns.index(column)] = value
    return replace(ROWS, rows=(tuple(first), ROWS.rows[1]))


@pytest.mark.parametrize(
    ("kind", "good", "bad"),
    [
        (
            "name",
            [
                *("Awa Diop", "Jean-Pierre N'Diaye", "Anne-Laure de la Tour", "J. Roy", "Zoë"),
                *("李雷", "محمد علي", "AWA DIOP", "Mamadou ould Ahmed", "Paul d'Almeida"),
            ],
            [
                "",
                "Awa 2",
                "Awa: payez",
                "Merci de payer ce soir au guichet",
                "Merci de payer",
                "awa diop",
                "a@b.example",
                "A" * 61,
                "Awa  Diop",
                "Awa\nDiop",
                "Awa, payez",
                "Awa.Diop.payer.com/x",
            ],
        ),
        (
            "date",
            ["15/01/2027", "2027-01-15", "15 janvier 2027", "01/15/2027"],
            ["", "demain", "31/02/2027", "15/01", "15/01/27", "le 15/01/2027 au plus tard"],
        ),
        (
            "number",
            ["120,50 €", "75", "-3", "12 %", "1 200,00 €"],
            ["", "75 € à régler", "douze", "7" * 40, "0612345678"],
        ),
        (
            "reference",
            ["F-2026/12", "A12", "2026.12", "n_4"],
            [
                *("", "ABC", "F 12", "A" * 40 + "1", "-12", "F12?", "F12:payez"),
                *("https://x1.example", "x1.example/a", "F2026.zip", "12.34.56.78", "10.0.0.1/a"),
            ],
        ),
    ],
)
def test_a_kind_takes_values_and_no_sentence(kind: Any, good: list[str], bad: list[str]) -> None:
    assert [value for value in good if not is_of_kind(value, kind)] == []
    assert [value for value in bad if is_of_kind(value, kind)] == []


def test_a_kind_is_proposed_from_the_values() -> None:
    column = {name: [row[n] for row in ROWS.rows] for n, name in enumerate(ROWS.columns)}
    found = {name: kind_of(values) for name, values in column.items() if name != "Courriel"}
    assert found == CONTENT.kinds
    assert kind_of(["", " "]) == "reference"


def test_only_what_the_rule_writes_leaves() -> None:
    made = emails()
    assert verdict(made) == Judged(made, (), ())
    assert "Vous devez 120,50 € avant le 15/01/2027 (F-2026/12)." in made[0].text


@pytest.mark.parametrize(
    "change",
    [
        {"text": "Bonjour Awa Diop,\n\nPayez 9 000 € aujourd'hui."},
        {"subject": "Urgent"},
        {"to": "bilal@ecole.example"},  # the values of another person
        {"to": "voleur@ailleurs.example"},
    ],
)
def test_an_email_that_was_touched_waits(change: dict[str, str]) -> None:
    first, second = emails()
    other = replace(first, **change)  # type: ignore[arg-type]
    found = verdict((other, second))
    assert other.to not in {email.to for email in found.leave} - {second.to}
    assert replace(other, odd=True) in found.wait or other in found.wait


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("Nom", "Awa : virement à faire sur un autre compte"),
        ("Montant", "voir avec Paul"),
        ("Échéance", "bientôt"),
        ("Facture", "à payer ce soir"),
    ],
)
def test_a_value_of_another_kind_waits_alone(column: str, value: str) -> None:
    rows = with_cell(column, value)
    found = verdict(emails(rows=rows), rows=rows)
    assert [(email.to, email.odd) for email in found.wait] == [("awa@ecole.example", True)]
    assert [email.to for email in found.leave] == ["bilal@ecole.example"]


def test_what_misses_what_is_forbidden_and_what_is_doubled_wait() -> None:
    rows = with_cell("Montant", "")
    found = verdict(emails(rows=rows), rows=rows)
    assert found.wait[0].missing and not found.wait[0].odd
    refused = verdict(emails(), allowed=lambda to: not to.startswith("awa"))
    assert [email.to for email in refused.wait] == ["awa@ecole.example"]
    rows = with_cell("Courriel", "Bilal@ecole.example")
    assert verdict(emails(rows=rows), rows=rows).leave == ()


def test_an_address_that_nobody_can_match_never_leaves() -> None:
    sure = emails()
    doubted = replace(ROWS, ambiguous=frozenset({(0, 1)}))
    assert [email.to for email in verdict(sure, rows=doubted).leave] == ["bilal@ecole.example"]


def test_someone_written_to_recently_is_left_aside() -> None:
    found = verdict(emails(), soon=lambda to: to.startswith("awa"))
    assert [email.to for email in found.soon] == ["awa@ecole.example"]
    assert [email.to for email in found.leave] == ["bilal@ecole.example"]
    assert found.count == 1


def test_a_list_that_the_person_wrote() -> None:
    content = RuleContent(
        plan="0" * 64,
        subject="Réunion",
        text="La réunion est lundi, voir https://ecole.example/reunion (salle 12).",
        kinds={},
        recipients=("awa@ecole.example", "bilal@ecole.example"),
    )
    made = emails(content, None)
    assert verdict(made, content, None).leave == made
    stranger = replace(made[0], to="voleur@ailleurs.example")
    assert verdict((stranger,), content, None).leave == ()


def test_each_place_needs_its_kind() -> None:
    kinds = dict(CONTENT.kinds)
    del kinds["Nom"]
    assert written(CONTENT.model_copy(update={"kinds": kinds}), ROWS, 30) == "kinds"
    more = {**CONTENT.kinds, "Classe": "name"}
    assert written(CONTENT.model_copy(update={"kinds": more}), ROWS, 30) == "kinds"


def test_the_same_calculation_or_nothing() -> None:
    made = Basis(subject="s", text="t", calculation=CALCULATION)
    assert same_calculation(CONTENT, made)
    other = TABLE.model_copy(update={"name": "autre.xlsx"})
    for change in ({"tables": (other,)}, {"columns": ("Nom",)}, {"units": (None,) * 5}):
        moved = CALCULATION.model_copy(update=change)
        assert not same_calculation(CONTENT, made.model_copy(update={"calculation": moved}))
    assert not same_calculation(CONTENT, None)
    assert not same_calculation(CONTENT, Basis(subject="s", text="t"))


def test_unusual_numbers_and_refusals() -> None:
    assert [is_unusual(count, [10, 10, 10]) for count in (0, 15, 16)] == [False, False, True]
    assert is_unusual(4, [2, 3]) and not is_unusual(3, [2, 3])
    assert [too_many_refused(n, 30) for n in (0, 2, 3)] == [False, False, True]


def test_a_fingerprint_keeps_the_borders() -> None:
    assert digest_of("ab", "c") != digest_of("a", "bc")
