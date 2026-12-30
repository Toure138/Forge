"""The drawings of a file (spec 036, T003; FR-2, FR-7; AC-3)."""

import io

from PIL import Image

from app.result_files.charts import CURVE_SIZE, curve_picture, drawings_of
from app.result_files.content import TableBlock, read
from tests.result_files.results import TEXT, charts


def tables(text: str = TEXT) -> list[TableBlock]:
    return [block for block in read(text, {1, 2}) if isinstance(block, TableBlock)]


def test_a_table_is_drawn_as_its_block_says() -> None:
    sales, months = tables()
    (bars,), (curve,) = drawings_of(sales, 1, charts()), drawings_of(months, 2, charts())
    assert (bars.kind, bars.label, bars.named) == ("bars", "Tableau 1 en barres", True)
    assert [one.name for one in bars.series] == ["Ventes", "Retours"]
    assert [name for _, name in bars.rows] == ["3A", "3B"]
    assert bars.span == (-300.0, 1200.0)
    assert (curve.kind, len(curve.days)) == ("curve", 3)
    picture = Image.open(io.BytesIO(curve_picture(curve)))
    assert picture.size == CURVE_SIZE and len(picture.convert("RGB").getcolors(100_000)) > 10


def test_a_number_that_was_not_found_is_not_drawn() -> None:
    """AC-3: its column is not in the block; without any block, no drawing."""
    wrong = TEXT.replace("1 200 €", "1 201 €")
    assert [one.name for one in drawings_of(tables(wrong)[0], 1, charts(wrong))[0].series] == [
        "Retours"
    ]
    assert drawings_of(tables()[0], 1, []) == ()
