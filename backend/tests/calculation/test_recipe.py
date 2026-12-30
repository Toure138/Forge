"""A recipe is checked whole before anything is calculated (spec 035, T003; FR-5, FR-6; AC-4)."""

from typing import Any

import pytest

from app.calculation.recipe import RecipeRefused, check
from app.calculation.values import Column
from tests.calculation.tables import column, recipe

DUES = [column(name) for name in ("Élève", "Classe", "Dû €", "Payé $", "Le @", "Part %")]
OTHER = [column(name) for name in ("Élève", "Payé €", "Le @", "Âge #")]


def op(kind: str, **settings: Any) -> dict[str, Any]:
    return {"op": kind, **settings}


def where(column: str, test: str, *values: str) -> dict[str, Any]:
    return op("filter", conditions=[{"column": column, "test": test, "values": values}])


def total(measure: str, column: str | None, name: str = "Total", **more: Any) -> dict[str, Any]:
    return op("group", measures=[{"measure": measure, "column": column, "name": name}], **more)


def add(calculation: str, column: str, **more: Any) -> dict[str, Any]:
    return op("add_column", calculation=calculation, column=column, **{"name": "Reste"} | more)


GOOD = where("classe", "equal", "3B")
WRONG = {
    "unknown_operation": [op("forecast"), op("python", code="print(1)"), op("")],
    "unknown_table": [
        op("dedupe", columns=[{"column": "Élève"}], table=one) for one in ("T3", "R2", "R9", "x")
    ],
    "unknown_column": [
        where("Montant", "empty"),
        where("Dû; DROP TABLE x", "empty"),
        op("select", columns=[{"column": "=SUM(A1:A9)"}]),
        total("sum", "__import__('os')"),
        op("join", with_table="T2", pairs=[{"left": "Élève", "right": "Classe"}]),
    ],
    "wrong_kind": [
        total("sum", "Classe"),
        total("average", "Le"),
        total("max", "Élève"),
        where("Classe", "greater", "3"),
        where("Dû", "contains", "3"),
        where("Dû", "month", "3"),
        add("subtract", "Dû", other_column="Classe"),
        add("days_between", "Le", other_column="Dû"),
        op("join", with_table="T2", pairs=[{"left": "Élève", "right": "Le"}]),
        op("compare", column="Le", other_column="Le", name="Écart"),
    ],
    "different_units": [
        add("add", "Dû", other_column="Payé"),
        add("multiply", "Dû", other_column="Payé"),
        add("divide", "Dû", other_column="Payé"),
        op("compare", column="Dû", other_column="Payé", name="Écart"),
        op("join", with_table="T2", pairs=[{"left": "Payé", "right": "Payé"}]),
    ],
    "missing_setting": [
        op("filter"),
        where("Classe", "equal"),
        op("select"),
        op("sort"),
        op("join", pairs=[{"left": "Élève", "right": "Élève"}]),
        op("join", with_table="T2"),
        op("group", by=["Classe"]),
        total("sum", None),
        add("subtract", "Dû"),
        op("add_column", column="Dû", name="Reste"),
        op("compare", column="Dû", name="Écart"),
        op("dedupe"),
    ],
    "wrong_value": [
        where("Classe", "matches", "3B"),
        where("Dû", "greater", "beaucoup"),
        where("Dû", "greater", "1,234"),  # two readings
        where("Le", "at_least", "03/04/2026"),
        where("Le", "month", "13"),
        where("Dû", "greater", "1", "2"),
        op("sort", order=[{"column": "Dû"}], first=0),
        op("join", with_table="T2", pairs=[{"left": "Élève", "right": "Élève"}], keep="all"),
        total("median", "Dû"),
        add("power", "Dû", number="2"),
        op("filter", conditions=[{"column": "Dû", "test": "empty"}] * 21),
    ],
    "wrong_name": [
        total("sum", "Dû", name="<script>alert(1)</script>"),
        total("sum", "Dû", name="=1+1"),
        total("sum", "Dû", name="a" * 61),
        total("sum", "Dû", name="classe", by=["Classe"]),
        add("multiply", "Dû", number="2", name="Dû"),
        op("select", columns=[{"column": "Dû"}, {"column": "Dû"}]),
        op("select", columns=[{"column": "Dû"}, {"column": "Classe", "name": "dû"}]),
    ],
}


def test_a_right_recipe_gives_its_columns() -> None:
    found = check(
        recipe(
            op(
                "join",
                with_table="T2",
                pairs=[{"left": "élève", "right": "ÉLÈVE"}],
                keep="all_left",
            ),
            add("subtract", "Dû", other_column="Payé (2)", empty_as_zero=True),
            total("average", "Reste", by=["Classe"], name="Moyenne"),
            op("sort", order=[{"column": "Moyenne", "descending": True}], first=10),
            where("Dû", "greater", "100") | {"table": "T1"},
        ),
        [DUES, OTHER],
    )
    assert [one.name for one in found[0].columns][-3:] == ["Payé (2)", "Le (2)", "Âge"]
    assert found[1].columns[-1] == Column("Reste", "number", "€")
    assert found[2].columns == (Column("Classe", "text"), Column("Moyenne", "number", "€", 2))
    assert [one.source for one in found] == [0, 2, 3, 4, 0]


@pytest.mark.parametrize(
    ("problem", "operation"), [(kind, one) for kind, all_ in WRONG.items() for one in all_]
)
def test_a_wrong_recipe_is_refused_whole(problem: str, operation: dict[str, Any]) -> None:
    """AC-4: even when only its second operation is wrong."""
    with pytest.raises(RecipeRefused) as caught:
        check(recipe(GOOD, {"table": "T1"} | operation), [DUES, OTHER])
    assert (caught.value.problem.kind, caught.value.problem.operation) == (problem, 1)


def test_the_number_of_operations_and_of_columns() -> None:
    assert len(check(recipe(*[GOOD] * 15), [DUES])) == 15
    for operations, problem in (([], "no_operation"), ([GOOD] * 16, "too_many_operations")):
        with pytest.raises(RecipeRefused) as caught:
            check(recipe(*operations), [DUES])
        assert (caught.value.problem.kind, caught.value.problem.operation) == (problem, None)
    wide = [Column(f"C{n}", "text") for n in range(60)]
    with pytest.raises(RecipeRefused) as caught:
        join = op("join", with_table="T2", pairs=[{"left": "C0", "right": "C0"}])
        check(recipe(join), [wide, wide])
    assert caught.value.problem.kind == "too_many_columns"
