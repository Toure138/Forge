"""The operations, exact (spec 035, T004 and T005; FR-5, FR-7 to FR-10; AC-3, AC-5, AC-6).

The references are calculated apart, in whole cents or with fractions: never by the engine."""

import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest

from app.calculation import engine
from app.calculation.recipe import check
from app.calculation.values import Doubt, Table, table_and_line
from app.calculation.words import notes, rounding, sentences
from tests.calculation.tables import made, recipe, shown, table
from tests.calculation.test_recipe import add, op, total, where

CLASSES = ("3A", "3B", "3C", "3D", "4A", "4B", "4C")


def cents(n: int) -> str:
    return f"{'-' if n < 0 else ''}{abs(n) // 100}.{abs(n) % 100:02}"


@pytest.fixture(scope="module")
def big() -> tuple[Table, list[dict[str, Any]]]:
    """10,000 rows whose cents mislead a float."""
    chance = random.Random(35)
    rows = [
        {
            "id": n,
            "class": chance.choice(CLASSES),
            "due": chance.choice((10, 20, 30, 1010, 99_999_999_99)) + chance.randrange(100),
            "paid": None if n % 11 == 0 else chance.randrange(1, 50_000),
            "day": date(2026, 1, 1) + timedelta(days=chance.randrange(365)),
        }
        for n in range(10_000)
    ]
    given = [
        (
            str(row["id"]),
            row["class"],
            cents(row["due"]),
            None if row["paid"] is None else cents(row["paid"]),
            row["day"].isoformat(),
        )
        for row in rows
    ]
    return table("Dus", ["N° #", "Classe", "Dû €", "Payé €", "Le @"], given), rows


def values(result: engine.Result, place: int) -> list[Any]:
    return [row.cells[place] for row in result.table.rows]


def nearest(value: Fraction) -> Decimal:
    """To the cent, a half away from zero."""
    whole = int(abs(value) * 100 + Fraction(1, 2))
    return Decimal(cents(whole if value >= 0 else -whole))


def test_every_operation_equals_its_reference(big: tuple[Table, list[dict[str, Any]]]) -> None:
    """AC-3."""
    dues, rows = big
    kept = made([dues], where("Classe", "equal", "3b", "4A"), where("Dû", "greater", "10.5"))
    wanted = [r for r in rows if r["class"] in ("3B", "4A") and r["due"] > 1050]
    assert values(kept, 0) == [r["id"] for r in wanted]
    march = made([dues], where("Le", "month", "3"), where("Le", "at_most", "2026-03-15"))
    assert values(march, 0) == [r["id"] for r in rows if r["day"].month == 3 and r["day"].day <= 15]

    chosen = made([dues], op("select", columns=[{"column": "Dû", "name": "Montant"}]))
    assert values(chosen, 0) == [Decimal(cents(r["due"])) for r in rows]

    order = [{"column": "Dû", "descending": True}, {"column": "Classe"}]
    best = made([dues], op("sort", order=order, first=10))
    assert values(best, 0) == [
        r["id"] for r in sorted(rows, key=lambda r: (-r["due"], r["class"], r["id"]))[:10]
    ]

    names = {"count": "Payé", "sum": "Payé", "average": "Payé", "min": "Payé", "max": "Payé"}
    measures = [{"measure": m, "column": c, "name": m} for m, c in names.items()]
    grouped = made([dues], op("group", by=["Classe"], measures=measures))
    paid = defaultdict(list)
    for r in rows:
        if r["paid"] is not None:
            paid[r["class"]].append(r["paid"])
    for name, *found in (row.cells for row in grouped.table.rows):
        them = paid[str(name)]
        assert found == [
            Decimal(len(them)),
            Decimal(cents(sum(them))),
            nearest(Fraction(sum(them), 100 * len(them))),
            Decimal(cents(min(them))),
            Decimal(cents(max(them))),
        ]
    assert grouped.reports[0].empty == sum(r["paid"] is None for r in rows)

    left = made([dues], add("subtract", "Dû", other_column="Payé", empty_as_zero=True))
    assert values(left, 5) == [Decimal(cents(r["due"] - (r["paid"] or 0))) for r in rows]
    taxed = made([dues], add("multiply", "Dû", number="1.2"))
    assert values(taxed, 5) == [Decimal(r["due"] * 12).scaleb(-3) for r in rows]
    share = made([dues], add("divide", "Dû", other_column="Payé"))
    assert values(share, 5) == [
        None
        if r["paid"] is None
        else Decimal(int(Fraction(r["due"], r["paid"]) * 10_000 + Fraction(1, 2))).scaleb(-4)
        for r in rows
    ]

    compared = made([dues], op("compare", column="Dû", other_column="Payé", name="Écart"))
    assert values(compared, 6) == [
        None if r["paid"] is None else nearest(Fraction(100 * (r["due"] - r["paid"]), r["paid"]))
        for r in rows
    ]
    single = made([dues], op("dedupe", columns=[{"column": "Classe"}, {"column": "Le"}]))
    first: dict[Any, int] = {}
    for r in rows:
        first.setdefault((r["class"], r["day"]), r["id"])
    assert values(single, 0) == list(first.values())


def test_dates_and_percentages(big: tuple[Table, list[dict[str, Any]]]) -> None:
    rows = [
        ("a", "2026-03-31", "2026-02-27", "200.00", "12.5"),
        ("b", "2025-01-01", None, "3", "50"),
    ]
    dates = table("D", ["Nom", "Payé le @", "Dû le @", "Prix €", "Taux %"], rows)
    found = made(
        [dates],
        add("days_between", "Payé le", other_column="Dû le", name="Retard"),
        add("month", "Payé le", name="Mois"),
        add("multiply", "Prix", other_column="Taux", name="Remise"),
        add("divide", "Prix", other_column="Taux", name="Base"),
    )
    assert [row[5:] for row in shown(found)] == [
        ["32 jours", "2026-03", "25 €", "1 600 €"],
        ["", "2025-01", "1,50 €", "6 €"],
    ]


def test_a_division_by_zero_is_not_a_number() -> None:
    given = table("T", ["Nom", "A €", "B €"], [("x", "5", "0"), ("y", "1", "3")])
    found = made([given], add("divide", "A", other_column="B", name="Part"))
    assert [row[3] for row in shown(found)] == ["non calculable", "0,3333"]
    after = made(
        [given],
        op("compare", column="A", other_column="B", name="Écart"),
        total("sum", "Écart (%)"),
    )
    assert shown(after) == [["-66,67 %"]]
    ((step, lost),) = after.aside
    assert (step, lost.line, lost.why) == (1, 2, "not_computable")


def test_an_average_is_rounded_once_at_the_end() -> None:
    given = table("T", ["A €"], [("0.01",), ("0.01",), ("0.02",)])
    found = made([given], total("average", "A", name="M"), add("multiply", "M", number="3"))
    # 0.01333…: rounded first, three times it would be 0.03.
    assert shown(found) == [["0,01 €", "0,04 €"]]
    assert "2 décimales" in str(rounding(found.table.columns))
    assert rounding(made([given], total("sum", "A")).table.columns) is None


def test_a_match_tells_who_is_alone_and_who_comes_twice() -> None:
    """AC-5."""
    dues = table(
        "Dus", ["Numéro #", "Dû €"], [(1, "10"), (2, "20"), (3, "30"), (3, "5"), (None, "1")]
    )
    paid = table(
        "Payés",
        ["Élève", "Payé €"],
        [("1", "4"), ("1", "6"), ("3", "30"), ("9", "7"), ("8", "8"), (None, "2")],
        place=1,
    )
    pairs = [{"left": "Numéro", "right": "Élève"}]
    found = {
        keep: made([dues, paid], op("join", with_table="T2", pairs=pairs, keep=keep))
        for keep in ("matched", "all_left", "unmatched")
    }
    assert shown(found["matched"]) == [
        ["1", "10 €", "4 €"],
        ["1", "10 €", "6 €"],
        ["3", "30 €", "30 €"],
        ["3", "5 €", "30 €"],
    ]
    assert [row[0] for row in shown(found["all_left"])] == ["1", "1", "2", "3", "3", ""]
    assert shown(found["unmatched"]) == [["2", "20 €"], ["", "1 €"]]
    for result in found.values():
        (report,) = result.reports
        assert (report.unmatched_left, report.unmatched_right) == (2, 3)
        assert (report.several_left, report.several_right) == (1, 1)
    said = notes(found["matched"].reports[0])
    assert said[:2] == ["2 lignes sans paire", "3 lignes de l'autre tableau sans paire"]
    assert len(said) == 4


def test_a_grouping_tells_its_grand_total_out_of_its_digest() -> None:
    given = table("T", ["Poste", "A €"], [("Loyer", "450"), ("Taxi", "145.5"), ("Loyer", "50")])
    found = made([given], total("sum", "A", by=["Poste"]))
    (report,) = found.reports
    (said,) = notes(report)
    assert said.startswith("total général de « ") and said.endswith(" : 645,50 €")
    assert "totals" not in str(report)  # what the digest reads
    # No total of averages, nor of one group.
    assert notes(made([given], total("average", "A", by=["Poste"])).reports[0]) == []
    assert notes(made([given], total("sum", "A")).reports[0]) == []


def test_what_could_not_be_read_is_set_aside_with_its_reason() -> None:
    doubt = Doubt("1,234", "two_readings")
    given = table(
        "T", ["Classe", "A €", "B €"], [("3A", "1", "1"), ("3A", doubt, "2"), ("3B", "4", None)]
    )
    found = made([given], total("sum", "A", by=["Classe"]))
    assert shown(found) == [["3A", "1 €"], ["3B", "4 €"]]
    ((step, lost),) = found.aside
    assert (step, lost.line, lost.column, lost.written) == (0, 3, "A", "1,234")
    # An operation that does not need it keeps the row.
    assert shown(made([given], total("sum", "B"))) == [["3 €"]]


def test_the_rows_behind_a_total_are_known() -> None:
    dues = table("Dus", ["Élève", "Classe"], [("a", "3A"), ("b", "3B"), ("c", "3A")])
    paid = table("P", ["Élève", "Payé €"], [("c", "5"), ("a", "1"), ("a", "2")], place=1)
    found = made(
        [dues, paid],
        op("join", with_table="T2", pairs=[{"left": "Élève", "right": "Élève"}]),
        total("sum", "Payé", by=["Classe"]),
    )
    (row,) = found.table.rows
    assert {table_and_line(one) for one in row.lines} == {(0, 2), (0, 4), (1, 2), (1, 3), (1, 4)}


def test_the_same_recipe_always_gives_the_same_result(
    big: tuple[Table, list[dict[str, Any]]],
) -> None:
    """AC-6: a hundred times."""
    given = Table(big[0].name, big[0].columns, big[0].rows[:300])
    operations = (
        total("average", "Dû", by=["Classe"], name="M"),
        op("sort", order=[{"column": "M"}]),
    )
    assert len({made([given], *operations).digest for _ in range(100)}) == 1
    other = Table(given.name, given.columns, given.rows[:-1])
    assert made([other], *operations).digest != made([given], *operations).digest


def test_a_match_that_explodes_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "MAX_JOINED", 50)
    given = table("T", ["A"], [("x",)] * 10)
    with pytest.raises(engine.TooManyRows):
        made([given], op("join", with_table="T1", pairs=[{"left": "A", "right": "A"}]))


def test_a_recipe_is_told_in_plain_words() -> None:
    dues = table("Échéances", ["Élève", "Classe", "Dû €", "Le @"], [])
    paid = table("Paiements", ["Élève", "Payé €"], [])
    operations = [
        where("Le", "month", "3"),
        op("join", with_table="T2", pairs=[{"left": "Élève", "right": "Élève"}], keep="all_left"),
        add("subtract", "Dû", other_column="Payé", empty_as_zero=True),
        total("sum", "Reste", by=["Classe"], name="Impayés"),
        op("sort", order=[{"column": "Impayés", "descending": True}], first=10),
        op("dedupe", columns=[{"column": "Élève"}], table="T1"),
    ]
    steps = check(recipe(*operations), [dues.columns, paid.columns])
    assert sentences(steps, [(one.name, one.columns) for one in (dues, paid)]) == [
        "Dans « Échéances » : garder les lignes où « Le » a pour mois mars.",
        "Rapprocher de « Paiements » par « Élève » = « Élève », en gardant toutes les lignes, "
        "même sans paire.",
        "Ajouter « Reste » : « Dû » \u2212 « Payé ». Un vide compte pour 0.",
        "Regrouper par « Classe » (« Impayés » : somme de « Reste »).",
        "Trier par « Impayés » décroissant, puis garder les 10 premières lignes.",
        "Dans « Échéances » : enlever les doublons : même « Élève ».",
    ]


def test_a_value_is_told_as_it_was_written_and_compared_without_its_case() -> None:
    """Spec 050 (FR-12)."""
    given = table("Ventes", ["Statut"], [("payé",), ("PAYÉ ",), ("Annulé",)])
    paid = where("Statut", "equal", " Payé")
    assert len(made([given], paid, where("Statut", "starts_with", "PA")).table.rows) == 2
    [said] = sentences(check(recipe(paid), [given.columns]), [(given.name, given.columns)])
    assert said == "Dans « Ventes » : garder les lignes où « Statut » = « Payé »."


def test_a_date_with_an_hour_is_of_its_day() -> None:
    given = table("T", ["Le @"], [("2026-03-31T15:30",), ("2026-04-01",)])
    assert len(made([given], where("Le", "at_most", "2026-03-31")).table.rows) == 1
    assert len(made([given], where("Le", "greater", "2026-03-31")).table.rows) == 1
    assert values(made([given], where("Le", "equal", "2026-03-31")), 0) == [
        datetime(2026, 3, 31, 15, 30)
    ]
