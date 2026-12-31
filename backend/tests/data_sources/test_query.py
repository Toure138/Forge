"""From a choice to a query (spec 052, AC-5, AC-7, AC-13)."""

from typing import Any
from uuid import uuid4

import pytest
from psycopg import sql

from app.data_sources.errors import DataSourceError
from app.data_sources.query import Opened, asked
from app.schemas.data_sources import DataRequest

TABLE = Opened(
    "boutique",
    'ven"tes',
    {"montant": "number", "le": "date", "état": "text", "livrée": "boolean"},
)


def request(**given: Any) -> DataRequest:
    return DataRequest.model_validate({"table_id": uuid4(), "timezone": "Africa/Abidjan", **given})


def written(given: DataRequest) -> tuple[str, tuple[Any, ...]]:
    query = asked(TABLE, given)
    assert isinstance(query.statement, sql.Composed)
    return query.statement.as_string(None), query.values


def test_the_names_come_from_the_table_and_the_values_stay_apart() -> None:
    hostile = "x'; DROP TABLE ventes; --"
    text, values = written(
        request(
            filters=[
                {"column": "état", "test": "equal", "values": [hostile, "%s"]},
                {"column": "état", "test": "contains", "values": ["100 %"]},
            ]
        )
    )
    assert text == (
        'SELECT "montant", "le", "état", "livrée" FROM "boutique"."ven""tes" WHERE '
        '"état"::text = ANY (%s::text[]) AND position(lower(%s::text) IN lower("état"::text)) > 0'
    )
    assert values == ([hostile, "%s"], "100 %")


def test_a_summary_says_its_rows_and_those_without_a_value() -> None:
    query = asked(
        TABLE,
        request(
            summary={
                "by": [{"column": "le", "each": "month"}, {"column": "état"}],
                "measures": [
                    {"does": "sum", "column": "montant"},
                    {"does": "average", "column": "montant"},
                    {"does": "max", "column": "le"},
                ],
            }
        ),
    )
    assert query.headers == (
        "le (mois)",
        "état",
        "Nombre de lignes",
        "Total : montant",
        "Lignes sans valeur : montant",
        "Moyenne : montant",
        "Maximum : le",
        "Lignes sans valeur : le",
    )
    assert query.blanks == {4, 7}
    assert query.statement.as_string(None).endswith("GROUP BY 1, 2 ORDER BY 1, 2")


@pytest.mark.parametrize(
    ("given", "kind"),
    [
        ({"filters": [{"column": "salaire", "test": "empty"}]}, "changed"),
        ({"filters": [{"column": 'état" OR 1=1 --', "test": "empty"}]}, "changed"),
        ({"summary": {"by": [{"column": "salaire"}]}}, "changed"),
        ({"summary": {"measures": [{"does": "sum", "column": "salaire"}]}}, "changed"),
        ({"filters": [{"column": "montant", "test": "contains", "values": ["1"]}]}, "invalid"),
        ({"filters": [{"column": "montant", "test": "equal", "values": ["1 OR 1"]}]}, "invalid"),
        ({"filters": [{"column": "montant", "test": "at_least", "values": ["NaN"]}]}, "invalid"),
        ({"filters": [{"column": "montant", "test": "at_least", "values": []}]}, "invalid"),
        ({"filters": [{"column": "le", "test": "at_most", "values": ["9999-12-31"]}]}, "invalid"),
        ({"filters": [{"column": "livrée", "test": "equal", "values": ["peut-être"]}]}, "invalid"),
        ({"summary": {"by": [{"column": "montant", "each": "month"}]}}, "invalid"),
        ({"summary": {"measures": [{"does": "sum", "column": "état"}]}}, "invalid"),
        ({"summary": {"by": [{"column": "état"}, {"column": "état"}]}}, "invalid"),
    ],
)
def test_what_does_not_fit_is_refused(given: dict[str, Any], kind: str) -> None:
    with pytest.raises(DataSourceError) as refused:
        asked(TABLE, request(**given))
    assert refused.value.kind == kind
