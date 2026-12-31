"""A calculation of a Mission, shown and downloaded (spec 035, T016 and T017; FR-10, FR-12, FR-13;
AC-6 to AC-8)."""

import io
from typing import Any

from openpyxl import load_workbook

from tests.api.analyst import rows
from tests.api.calculations import TABLE, Sales, calculating, numbers_in_brackets
from tests.factories import World

GONE = (409, "calculation_unavailable")


def last_answer(sales: Sales) -> dict[str, Any]:
    view = sales.carole.get(f"/api/conversations/{sales.thread}").json()
    return view["exchanges"][-1]["answer"]


def test_the_result_cites_its_calculation_and_draws_it(kb_world: World) -> None:
    """FR-10, FR-12: the number after those of the citations opens the calculation; a chart is made
    of it, now and in the history, although no passage holds its numbers."""
    sales = Sales(kb_world)
    final = sales.result()
    assert (final["ending"], final["findings"]) == ("complete", [])
    assert [c["document_name"] for c in final["citations"]] == ["ventes.csv"]
    assert final["calculations"] == [{"n": 2, "title": "Total par classe", "doubtful": False}]
    assert numbers_in_brackets(final["text"]) == {1, 2}
    (block,) = final["blocks"]
    assert (block["state"], block["not_found"]) == ("ready", [])
    cells = block["charts"][0]["columns"][0]["cells"]
    assert [cell["value"] for cell in cells] == ["16.90", "20.20"]

    answer = last_answer(sales)
    assert (answer["text"], answer["calculations"]) == (final["text"], final["calculations"])
    assert answer["blocks"] == final["blocks"]


def test_a_wrong_number_is_told_and_not_drawn(kb_world: World) -> None:
    """AC-7, FR-11."""
    sales = Sales(kb_world, calculating(TABLE.replace("16,90", "16,91")))
    final = sales.result()
    assert final["ending"] != "complete"
    assert "wrong_number" in {finding["cause"] for finding in final["findings"]}
    for blocks in (final["blocks"], last_answer(sales)["blocks"]):
        assert [block["charts"] for block in blocks] == [[]]


def test_the_steps_the_rows_and_what_was_set_aside(kb_world: World) -> None:
    """AC-6, AC-7: calculated again without any model, at each opening."""
    sales = Sales(kb_world)
    sales.result()
    called = len(sales.models.received)
    views = [sales.carole.get(f"{sales.path}/calculations/2") for _ in range(3)]
    assert views[0].status_code == 200, views[0].text
    assert views[0].json() == views[1].json() == views[2].json()
    view = views[0].json()
    assert view["title"] == "Total par classe"
    assert view["documents"] == [{"document_id": str(sales.file.id), "name": "ventes.csv"}]
    assert view["rows_read"] == 11
    assert view["result"]["rows"] == [["3A", "16,90 €"], ["3B", "20,20 €"]]
    assert [step["rows"] for step in view["steps"]] == [2]
    assert view["aside_total"] == 1
    (aside,) = view["aside"]
    assert (aside["line"], aside["column"], aside["written"]) == (12, "Montant", "à voir")

    behind = sales.carole.get(f"{sales.path}/calculations/2/rows/0").json()
    (table,) = behind["tables"]
    assert table["table"] == "ventes.csv"
    assert table["rows"]["rows"] == [["3A", "10,10 €"], *[["3A", "0,85 €"]] * 8]
    assert (table["rows"]["lines"], table["rows"]["total"]) == ([2, *range(4, 12)], 9)
    assert len(sales.models.received) == called


def test_the_workbook_holds_true_numbers(kb_world: World) -> None:
    """AC-8, FR-13."""
    sales = Sales(kb_world)
    sales.result()
    response = sales.carole.get(f"{sales.path}/workbook")
    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"] == 'attachment; filename="calculs.xlsx"'
    assert response.headers["cache-control"] == "no-store"
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["Total par classe", "Calculs et sources"]
    found = [[cell.value for cell in row] for row in book.worksheets[0].iter_rows()]
    assert [row for row in found if row[0] in ("3A", "3B")] == [["3A", 16.9], ["3B", 20.2]]


def test_only_a_calculation_of_the_result_can_be_opened(kb_world: World) -> None:
    """What the database keeps is not a row of a table; anything else has the same answer."""
    sales = Sales(kb_world)
    sales.result()
    (row,) = rows(kb_world, "missions")
    assert [(one["n"], one["task"], one["right"]) for one in row["calculations"]] == [(2, 2, True)]
    assert "16,90" not in str(row["calculations"]) and "à voir" not in str(row["calculations"])
    for path in ("calculations/1", "calculations/9", "calculations/2/rows/2"):
        response = sales.carole.get(f"{sales.path}/{path}")
        assert (response.status_code, response.json()["code"]) == GONE, path
    assert sales.carole.get(f"{sales.path}/calculations/2/rows/-1").status_code == 422


def test_nothing_to_calculate_is_told(kb_world: World) -> None:
    """FR-4: a Mission without any text says why; nothing can be opened."""
    sales = Sales(kb_world)
    sales.change("Rien ici")
    events = dict(sales.events())
    assert events["error"]["code"] == "mission_no_table"
    response = sales.carole.get(f"{sales.path}/workbook")
    assert (response.status_code, response.json()["code"]) == (404, "conversation_not_found")
