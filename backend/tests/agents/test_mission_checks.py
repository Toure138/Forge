"""The rules that judge a result (spec 034, T008; plan P6 and P7; FR-8, FR-10; AC-5). Pure."""

import dataclasses
from decimal import Decimal

import pytest

from app.agents.mission.checks import (
    check,
    ending_of,
    speaks_another,
    split_claims,
    surely_right,
)
from app.agents.rag.citations import short_id, verify_citations
from app.agents.rag.numbers import numbers_written
from app.schemas.missions import ExpectedItem, Finding
from tests.agents import make_passage

PRICES = make_passage(
    "Le prix est de 1 200 € HT par an, la pénalité de 5 %, préavis de trois mois."
)
DATES = make_passage("Signé le 12 mars 2024. Volume : 350 tonnes.")
A, B = short_id(PRICES.chunk_id), short_id(DATES.chunk_id)
PRICE = ExpectedItem(text="Le prix")
TABLE = ExpectedItem(text="Un tableau des prix", form="table")
LIST = ExpectedItem(text="La liste des dates", form="list")


def found(
    draft: str, *items: ExpectedItem, language: str | None = None
) -> list[tuple[int | None, str]]:
    text, claims = split_claims(draft)
    answer = verify_citations(text, [PRICES, DATES], {PRICES.chunk_id, DATES.chunk_id})
    findings = check(items, language, answer, claims, unanswered="not_found")  # type: ignore[arg-type]
    return [(finding.item, finding.cause) for finding in findings]


def test_what_the_writer_says_of_the_items_is_taken_out() -> None:
    text, claims = split_claims(f"# Titre\nLe prix [{A}].\n\n@1 {A}\n- @2 : {A}, [{B}]\n@3 none")
    assert text == f"# Titre\nLe prix [{A}]."
    assert claims == {0: {A}, 1: {A, B}, 2: frozenset()}
    assert split_claims("a@1 b\n") == ("a@1 b\n", {})


GOOD_TABLE = f"| Contrat | Prix |\n| --- | --- |\n| Acme | 1 200 € [{A}] |"


@pytest.mark.parametrize(
    ("draft", "item", "expected"),
    [
        (f"Le prix est de 1 200 € [{A}].\n@1 {A}", PRICE, []),
        (f"Signé en 2024, 3 contrats, 350 t [{B}].\n@1 {B}", PRICE, []),
        (f"{GOOD_TABLE}\n| Total | 9 999 € |\n@1 {A}", TABLE, []),
        (f"- Prix : 1 200 € [{A}]\n@1 {A}", LIST, []),
        # An item that is missing, or that nothing valid answers.
        (f"Le prix est de 1 200 € [{A}].", PRICE, [(0, "not_found")]),
        (f"Le prix est de 1 200 € [{A}].\n@1 none", PRICE, [(0, "not_found")]),
        (f"Signé [{B}].\n@1 {A}", PRICE, [(0, "no_source")]),
        (f"Signé [{B}]. Prix [deadbeef].\n@1 deadbeef", PRICE, [(0, "no_source")]),
        ("[NOT_FOUND] Rien.\n@1 none", PRICE, [(0, "not_found")]),
        # A number that its source does not have.
        (f"Le prix est de 1 300 € [{A}].\n@1 {A}", PRICE, [(0, "wrong_number")]),
        (f"La pénalité est de 6 % [{A}].\n@1 {A}", PRICE, [(0, "wrong_number")]),
        (f"| Contrat | Prix (€) |\n| --- | --- |\n| Acme | 1 300 [{A}] |\n@1 {A}", TABLE,
         [(0, "wrong_number")]),
        (f"Signé [{B}].\n\nLe prix est de 1 300 € [{A}].\n@1 {B}", PRICE,
         [(None, "wrong_number")]),
        # One operation written whole, and right: its result is no number of the source.
        (f"Sur 2 ans : 1 200 € \u00d7 2 = 2 400 € [{A}]. Soit 2 400 € [{A}].\n@1 {A}", PRICE, []),
        (f"{GOOD_TABLE}\n| Écart | 1 200 € \u2212 350 = 850 € [{A}][{B}] |\n@1 {A}", TABLE, []),
        (f"Sur deux ans : 1 200 € \u00d7 2 = 2 500 € [{A}].\n@1 {A}", PRICE, [(0, "wrong_number")]),
        (f"Sur deux ans : 1 300 € \u00d7 2 = 2 600 € [{A}].\n@1 {A}", PRICE, [(0, "wrong_number")]),
        (f"1 200 € \u00d7 2 \u00d7 3 = 7 200 € [{A}].\n@1 {A}", PRICE, [(0, "wrong_number")]),
        # The form that was asked.
        (f"Le prix est de 1 200 € [{A}].\n@1 {A}", TABLE, [(0, "form")]),
        (f"{GOOD_TABLE}\n\nSigné [{B}].\n@1 {B}", TABLE, [(0, "form")]),
        (f"Le prix est de 1 200 € [{A}].\n@1 {A}", LIST, [(0, "form")]),
    ],
)  # fmt: skip
def test_each_defect_names_its_item(
    draft: str, item: ExpectedItem, expected: list[tuple[int | None, str]]
) -> None:
    """AC-5."""
    assert found(draft, item) == expected


def test_the_language_that_was_asked() -> None:
    french = (
        "Le contrat est signé pour une durée de trois ans et le prix est fixé par la société avec "
        f"une clause dans les annexes [{A}].\n@1 {A}"
    )
    assert found(french, PRICE, language="fr") == []
    assert found(french, PRICE, language="en") == [(None, "language")]
    assert not speaks_another("Acme, Globex", "en")


def test_the_end_of_a_result() -> None:
    items = (PRICE, TABLE)
    missing = [Finding(item=n, cause="not_found") for n in range(2)]
    assert ending_of(items, [], short=False) == "complete"
    assert ending_of(items, [], short=True) == "incomplete"
    assert ending_of(items, missing[:1], short=False) == "incomplete"
    assert ending_of(items, missing, short=False) == "failed"
    assert ending_of(items, [missing[0], Finding(item=1, cause="form")], short=False) == (
        "incomplete"
    )
    assert ending_of((), [], short=False) == "complete"


def test_the_numbers_of_a_sentence() -> None:
    text = "En 2024, de 1 200 € à 1 500 € HT, soit 5,5 % le 12/03/2025, lot A12."
    found_ones = [(n.value, n.unit.what) for n in numbers_written(text)]
    assert found_ones == [
        (Decimal(2024), None),
        (Decimal(1200), "€"),
        (Decimal(1500), "€"),
        (Decimal("5.5"), "%"),
    ]
    assert dataclasses.replace(numbers_written("12 k€")[0]).unit.scale == "k"


# --- a text written from a calculation (spec 035, T014; FR-11, AC-7) ---

RESULT = (
    "Total par classe\nMontant > 1 000 €\n\n| Classe | Total (€) | Élèves |\n| --- | --- | --- |\n"
)
RESULT += "| 3A | 1 200,50 € | 12 |\n| 3B | 90 € | 7 |"
CALCULATED = {2: ("C3", RESULT)}
HEAD = "| Classe | Total | Élèves |\n| --- | --- | --- |\n"
ROW = f"| 3A | 1 200,50 € | 12 [2][{A}] |"


def of_calculation(draft: str) -> tuple[list[tuple[int | None, str]], bool]:
    text, claims = split_claims(draft)
    answer = verify_citations(text.replace("[2]", "§2§"), [PRICES], {PRICES.chunk_id})
    answer = dataclasses.replace(answer, answer=answer.answer.replace("§2§", "[2]"))
    findings = check([TABLE], None, answer, claims, unanswered="not_found", calculated=CALCULATED)
    drawable = surely_right(answer, CALCULATED) == {2}
    return [(finding.item, finding.cause) for finding in findings], drawable


@pytest.mark.parametrize(
    ("draft", "expected", "drawable"),
    [
        (f"{HEAD}{ROW}\n@1 C3", [], True),
        (f"Au-dessus de 1 000 €, 1 200,50 € dus.\n\n{HEAD}{ROW}\n@1 c3", [], True),
        # Each of these numbers was made up: small, in a total, without a source, in a sentence.
        (f"{HEAD}{ROW.replace('12 ', '13 ')}\n@1 C3", [(0, "wrong_number")], False),
        (f"{HEAD}{ROW}\n| Total | 1 290,50 € | 19 [2] |\n@1 C3", [(0, "wrong_number")], False),
        (f"{HEAD}{ROW}\n\nEn tout, 1 290,50 €.\n@1 C3", [(None, "wrong_number")], True),
        (f"{HEAD}{ROW}\n\nEn tout, 1 290,50 € [2].\n@1 C3", [(0, "wrong_number")], True),
        (f"{HEAD}{ROW}\n@1 C4", [(0, "no_source")], True),
    ],
)  # fmt: skip
def test_every_number_of_a_calculation_is_checked(
    draft: str, expected: list[tuple[int | None, str]], drawable: bool
) -> None:
    assert of_calculation(draft) == (expected, drawable)
