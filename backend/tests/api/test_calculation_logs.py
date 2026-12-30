"""What the calculations leave in the logs and in the database (spec 035, T019; FR-19; AC-11;
constitution VIII)."""

import logging

import pytest

from tests.api.analyst import runs
from tests.api.calculations import Sales, calculating
from tests.api.test_analyst_logs import assert_no_content, words_in
from tests.conftest import read_every_context
from tests.factories import World

# One invented word per text: ASCII, as in the other tests of the logs.
WORDS = {
    "file": "Pangolin",
    "column": "Tamanoir",
    "cell": "Cormoran",
    "aside": "Ocelot",
    "title": "Quokka",
    "kept": "Numbat",  # a value that the recipe looks for
}
CONTENT = f"""{WORDS["column"]};Montant
{WORDS["cell"]};10,10 €
{WORDS["cell"]};{WORDS["aside"]}
"""
CONTENT += f"{WORDS['kept']};1 €\n" * 9
RECIPE = {
    "title": f"Total {WORDS['title']}",
    "operations": [
        {
            "op": "filter",
            "conditions": [
                {"column": WORDS["column"], "test": "not_equal", "values": [WORDS["kept"]]}
            ],
        },
        {
            "op": "group",
            "by": [WORDS["column"]],
            "measures": [{"measure": "sum", "column": "Montant", "name": "Total"}],
        },
    ],
}
TEXT = f"| Nom | Total |\n| --- | --- |\n| {WORDS['cell']} | 10,10 € [C3] |"


def test_no_log_says_what_was_calculated(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-11: at DEBUG, through the run, the openings, the file and the refusals. The usage log says
    the operations, a range of rows and the outcome."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    sales = Sales(kb_world, calculating(TEXT, RECIPE))
    kb_world.store.path_for(kb_world.acme, sales.file.id).unlink()
    sales.file = sales.add(f"{WORDS['file']}.csv", CONTENT)
    final = sales.result()
    n = final["calculations"][0]["n"]
    for path in (f"calculations/{n}", f"calculations/{n}/rows/0", "workbook"):
        assert sales.carole.get(f"{sales.path}/{path}").status_code == 200
    kept = {
        table
        for table, texts in read_every_context([(kb_world.carole.id, None, kb_world.acme)]).items()
        if words_in("\n".join(texts.values()), {"kept": WORDS["kept"], "aside": WORDS["aside"]})
    }
    assert kept == {"missions"}  # the recipe; no row of the file

    sales.change("Rien")
    assert sales.carole.get(f"{sales.path}/workbook").status_code == 409
    kb_world.clock.advance(minutes=1)
    assert dict(sales.events())["error"]["code"] == "mission_no_table"

    done, failed = [entry for entry in runs(kb_world) if entry.get("stage") == "mission"]
    assert (
        done["calculation_outcome"],
        done["calculation_operations"],
        done["calculation_rows"],
    ) == ("done", "filter,group", "<100")
    assert (failed["calculation_outcome"], failed["reason"]) == ("no_table", "mission_no_table")
    assert "calculation_rows" not in failed
    assert_no_content(kb_world, caplog, WORDS)
