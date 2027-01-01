"""The numbers of a cell and of a passage (spec 027, T003 and T004; plan P3; FR-5, FR-6, AC-3)."""

import time
from decimal import Decimal

import pytest

from app.agents.rag.numbers import (
    Number,
    completed,
    is_among,
    number_of,
    numbers_in,
    numbers_written,
    unit_of_header,
    units_agree,
)

NBSP, NARROW = "\u00a0", "\u202f"


def read(text: str) -> Number:
    number = number_of(text)
    assert number is not None, text
    return number


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("12", "12"),
        ("1234,50 €", "1234.5"),
        ("1 234,50 €", "1234.5"),
        (f"1{NBSP}234{NARROW}567,5{NBSP}€", "1234567.5"),
        ("1.234.567 €", "1234567"),
        ("1,234.50 $", "1234.5"),
        ("$ 1,234.50", "1234.5"),
        ("USD 12", "12"),
        ("-5 %", "-5"),
        ("\u22125 %", "-5"),
        ("- 5 %", "-5"),
        ("+5%", "5"),
        ("-$5.5", "-5.5"),
        ("0,125", "0.125"),
        ("0", "0"),
        ("1234,567", "1234.567"),
        ("45 m2", "45"),
        ("45m²", "45"),
        ("12 contrats", "12"),
        ("1 200 € HT / mois", "1200"),
        ("123456789012345", "123456789012345"),
        # A rate of a public file: its decimals do not make it a code.
        ("0.24474425601779834", "0.24474425601779834"),
        ("609.699566455219123", "609.699566455219123"),
    ],
)
def test_number_of_a_cell(text: str, value: str) -> None:
    """FR-5, AC-3: read exactly, never as a float."""
    assert read(text).value == Decimal(value)


@pytest.mark.parametrize("text", ["1,234", "1.234 €", "-12,345", "$1,234"])
def test_ambiguous_number_has_no_value(text: str) -> None:
    """FR-6: a thousand and more, or a little more than one: the doubt excludes."""
    assert read(text).value is None


@pytest.mark.parametrize(
    "text",
    [
        *("", "—", "non trouvé", "trois", "007", "01", "0 125", "1er", "12e", "12kgs", "A12", "3D"),
        *("2 à 3 mois", "10-12", "10 - 12 %", "15/01/2026", "14:30", "1.2.3", "1 23", "1 2345"),
        *("1234567890123456", "environ 12", "12 environ", "~12", "< 12", "(1 234)", "12 ?"),
        *("12 ½", "12½", "1,2e6", "12 [9]", "٣", "12\u200b", "--5", "12 " + "a" * 25),
        *("1,2,3", "12,", ",5", "1 234.567.890", "0" * 61),
    ],
)
def test_not_a_number_of_a_cell(text: str) -> None:
    assert number_of(text) is None


@pytest.mark.parametrize(
    ("written", "same", "other"),
    [
        ("12 €", ["12", "12 EUR", "12 euros", "€ 12", "12 € HT", "12 €/an"], ["12 $", "12 %"]),
        ("12 k€", ["12 KEUR", "12 milliers d'euros", "12 k"], ["12", "12 €", "12 M€", "12 T€"]),
        ("12 M€", ["12 millions d\u2019euros", "12 millions", "12 M"], ["12 €", "12 Md€", "12"]),
        ("12 Md€", ["12 milliards d'euros"], ["12 M€", "12 €", "12 billion"]),
        ("12 %", ["12", "12 pour cent", "12 percent"], ["12 €", "12 points", "12 ‰", "12 mois"]),
        ("12 mois", ["12", "12 months"], ["12 ans", "12 jours", "12 trimestres", "12 €"]),
        ("12 ans", ["12 années", "12 years", "12 an"], ["12 semaines", "12 heures"]),
        ("12 € HT", ["12 €", "12 € hors taxes", "12 HT"], ["12 € TTC", "12 $ HT"]),
        ("12 €/an", ["12 € par an", "12 € annuels", "12 €"], ["12 € par mois", "12 €/mois"]),
        ("12 DH", ["12 MAD", "12 dirhams"], ["12 FCFA", "12 €", "12 KDH"]),
        ("12 FCFA", ["12 XOF", "12 F CFA"], ["12 CHF", "12 £", "12 ¥"]),
        ("12 m²", ["12 m2"], ["12 m", "12 km²", "12 ha"]),
        ("12 €", ["12"], ["12 centimes", "12 CAD"]),
        ("12 baux", ["12"], ["12 €", "12 k€"]),
    ],
)
def test_units_that_contradict(written: str, same: list[str], other: list[str]) -> None:
    """FR-6: a missing unit does not contradict, but a scale is the same on both sides."""
    unit = read(written).unit
    for text in same:
        assert units_agree(unit, read(text).unit), text
        assert units_agree(read(text).unit, unit), text
    for text in other:
        assert not units_agree(unit, read(text).unit), text
        assert not units_agree(read(text).unit, unit), text


@pytest.mark.parametrize(
    ("header", "like"),
    [
        ("Montant (€)", "1 €"),
        ("Montant en k€", "1 k€"),
        ("Montant k€", "1 k€"),
        ("CA en millions d'euros", "1 M€"),
        ("Loyer annuel HT (€)", "1 € HT par an"),
        ("Durée (mois)", "1 mois"),
        ("Durée du bail en années", "1 an"),
        ("Part %", "1 %"),
        ("Montant", "1"),
        ("Loyer du mois", "1"),
        ("Gérant : M. Durand", "1"),
        ("Loyer (estimé)", "1"),
    ],
)
def test_unit_of_a_header(header: str, like: str) -> None:
    assert unit_of_header(header) == read(like).unit


def table(header: str, *rows: str) -> str:
    """As the chunker writes one."""
    dashes = "| " + " | ".join("---" for _ in header.split("|")) + " |"
    return "\n".join([f"| {header} |", dashes, *(f"| {row} |" for row in rows)])


def is_found(cell: str, passage: str, header: str = "Montant") -> bool:
    number = read(cell)
    unit = completed(number.unit, unit_of_header(header))
    wanted = [] if number.value is None else [number.value]
    return is_among(Number(number.value, unit), numbers_in(passage, wanted))


@pytest.mark.parametrize(
    ("cell", "passage", "expected"),
    [
        ("1 234,50 €", "Le loyer est de 1234,50 EUR.", True),
        ("1,234.50 $", "for USD 1 234,5 a month", True),
        ("1.234.567 €", "soit 1 234 567 € au total", True),
        ("12 %", "une hausse de 12 pour cent", True),
        ("1,2 M€", "1,2 million d'euros", True),
        ("1,2 M€", "1,2\nmillion d'euros", True),
        ("1,2 €", "1,2\nmillion d'euros", False),
        ("1,2 M€", "1 234 567 €", False),
        ("1 200 €", "1 200 k€", False),
        ("1 200 €", table("Bail | Montant (k€)", "Nord | 1 200"), False),
        ("1 200 k€", table("Bail | Montant (k€)", "Nord | 1 200"), True),
        ("1 200 €", table("Bail | Nord", "Montant (k€) | 1 200"), False),
        ("1 200 €", table("Bail | Montant (€)", "Nord (k€) | 1 200"), False),
        ("1 200 €", table("Bail | Montant (€'000)", "Nord | 1 200"), False),
        ("1 200 €", table("Bail | Montant", " | k€", "Nord | 1 200"), False),
        ("1 200 €", table("Bail | Montant (€)", "Nord | 1 200"), True),
        ("1 200 € HT", "1 200 € TTC", False),
        ("1 200 €/an", "1 200 € par mois", False),
        ("1 200 €/an", table("Bail | Loyer mensuel (€)", "Nord | 1 200"), False),
        ("12 %", "12 €", False),
        ("12 mois", "un préavis de 12, renouvelable", True),
        ("12", "un préavis de 12 mois", True),
        ("36 mois", "3 ans", False),
        ("-5 %", "un écart de \u22125 %", True),
        ("-5 %", "un écart de 5 %", False),
        ("5 %", "un écart de \u22125 %", False),
        ("5 %", "un écart de -5 %", False),
        ("-1 234 €", table("Bail | Écart", "Nord | (1 234)"), False),
        ("1 234 €", table("Bail | Écart", "Nord | (1 234)"), False),
        ("1 234 $", "for $1,234 a month", False),
        ("0,125", "0.125", True),
        ("1,20", "1,2", True),
        ("3", "trois contrats", False),
        # Not numbers: dates, times, codes, and what is not read whole.
        ("15", "le 15/01/2026", False),
        ("15", "le 2026-01-15, puis le 15.01.2026 et le 15-01-26", False),
        ("15", "le 15 janvier 2026", False),
        ("15", "on January 15, 2026", False),
        ("14", "de 14h à 14:30, puis 14 h 30", False),
        ("30", "de 14h30 à 14:30, puis 14 h 30", False),
        ("12", "A12, 12e, n12b, COVID-12, 12-B, 3.12.4, 12/15, 1'12, .12", False),
        ("12", "12\u00bd, 12 \u00be, 12 \u00d7 10^3, 12\u00b3", False),
        ("7", "agent 007", False),
        ("234", "1 234 €, 1.234,5 et 1'234", False),
        # A hyphen, a range, and a unit said once for two numbers.
        ("10", "10-12", True),
        ("12", "10-12", True),
        ("-12", "10-12", False),
        ("10 €", "entre 10 et 12 M€", False),
        ("10 M€", "entre 10 et 12 M€", True),
        ("5 €", "$-5, puis :-5", False),
        ("5", table("Bail | Écart", "Nord | - 5"), False),
        ("5", "Baux :\n- 5 au nord", True),
        ("5", table("Bail | Écart", "Nord | 5-"), False),
        ("12 €", "12 £m", False),
        ("1,2 £", "£1.2m", False),
        ("12 €", "10 € 12 $", False),
        ("12 $", "10 € 12 $", True),
        ("12 €", "12 \n\nmillions", True),
    ],
)
def test_every_line_of_the_table(cell: str, passage: str, expected: bool) -> None:
    """AC-3: the table of the plan (P3), then what a text may hold."""
    assert is_found(cell, passage) is expected


def test_unit_written_in_the_header_of_the_answer() -> None:
    """AC-3: « 1 200 » under « Montant (€) »."""
    assert is_found("1 200", "1 200 €", header="Montant (€)")
    assert not is_found("1 200", "1 200 €", header="Montant (k€)")


@pytest.mark.parametrize(
    ("written", "passage", "right"),
    [
        ("6 mois", "Durée : six mois.", True),
        ("12 mois", "Durée : Douze mois, renouvelable.", True),
        ("1 mois", "Préavis : un mois.", True),
        ("24 mois", "pendant vingt-quatre mois", True),
        ("4 mois", "pendant vingt-quatre mois", False),
        ("9 mois", "un véhicule neuf", False),
        ("6 mois", "Durée : deux mois.", False),
    ],
)
def test_a_duration_in_letters(written: str, passage: str, right: bool) -> None:
    [number] = numbers_written(written)
    assert number.value is not None
    assert is_among(number, numbers_in(passage, [number.value])) is right


def test_two_tables_stuck_together_keep_their_own_units() -> None:
    """The chunker puts nothing between them: the second one is read as rows of the first."""
    passage = "\n".join(
        [table("Bail | Loyer (€)", "Nord | 5"), table("Bail | Montant (k€)", "Nord | 1 200")]
    )
    assert is_found("5 €", passage)
    assert is_found("1 200 k€", passage)
    assert not is_found("1 200 €", passage)


def test_a_row_longer_than_its_header_gives_no_bare_number() -> None:
    """Nothing says which header goes with which number."""
    passage = table("Bail | Montant (k€)", "Nord | 7 | 1 200 | 15 €")
    assert not is_found("1 200 €", passage)
    assert not is_found("7 k€", passage)
    assert is_found("15 €", passage)


@pytest.mark.parametrize(
    "repeated",
    [
        *("1", "1 ", "1 234 ", "1 234", " 234", "1.", "1,", "1,2 ", "1/", "1:", "1-", "-1", "- 1 "),
        *(
            "1h",
            "1e",
            "1 €",
            "€",
            "€1",
            "k€ 1 ",
            "a",
            "a1",
            "1 M",
            "1 million ",
            "1 de ",
            "1(",
            "(",
        ),
        *(
            "12 mars ",
            "mars 12 ",
            "1 à ",
            "|1",
            "| 1 €\n",
            "a|1\n-|-\n1|2\n",
            "en ",
            "(k€) |",
            "\n",
        ),
    ],
)
def test_hostile_passage_is_linear(repeated: str) -> None:
    """AC-16: 100 000 characters. The limit is wide: only a time that explodes fails."""
    text = (repeated * 100_000)[:100_000]
    for hostile in (text, "| a (k€) | b |\n| - | - |\n" + text):
        started = time.perf_counter()
        numbers_in(hostile, [Decimal(1), Decimal(12), Decimal(1234)])
        assert time.perf_counter() - started < 3
