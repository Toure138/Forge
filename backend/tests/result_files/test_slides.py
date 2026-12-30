"""The slides of a result, and their PowerPoint file (spec 036, T005 and T006; FR-4 to FR-8, FR-11,
FR-14, FR-17; AC-2 to AC-5, AC-10)."""

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PIL import ImageFont

from app.result_files import slides
from app.result_files.check import check_slides
from app.result_files.content import Run, plain
from app.result_files.layout import (
    HEIGHT,
    MAX_POINTS,
    Drawn,
    Rows,
    Slide,
    Text,
    TooManySlides,
    is_whole,
    joined,
    slides_of,
    width_of,
    wrap,
)
from tests.result_files.results import ARABIC, LONG, TEXT, TRAPS, WIDE, charts, content

HUGE = (
    "## " + "Un titre qui ne finit pas " * 20 + "\n\nIntro " + "mot " * 900 + "x" * 3_000
    + "\n\n### Un sous-titre\n\n| A | B |\n| --- | --- |\n| " + "long " * 2_000 + "| b |"
)  # fmt: skip


def laid(text: str = TEXT, **more: Any) -> list[Slide]:
    """Slides that hold everything, in a file that passed the check, and on which nothing
    overflows."""
    given = content(text, **more)
    found = slides_of(given, charts(text))
    assert is_whole(given, found)
    for slide in found:
        assert sum(piece.height for piece in slide.pieces) <= HEIGHT, slide.title
        points = [p for p in slide.pieces if isinstance(p, Text) and p.sign and p.indent == 1]
        assert len(points) <= MAX_POINTS
    check_slides(slides.write(given, found), slides.texts(given, found))
    return found


@pytest.mark.parametrize(
    "text",
    [TEXT, ARABIC, LONG, TRAPS, WIDE, HUGE],
    ids=["all", "arabic", "long", "trap", "wide", "huge"],
)
def test_nothing_overflows_and_nothing_is_lost(text: str) -> None:
    """AC-2, AC-4, AC-5."""
    laid(text)


def test_a_result_becomes_slides() -> None:
    """AC-2, AC-3: the title, a slide for each heading, a drawing then its table, the sources."""
    found = laid(LONG, incomplete=True)
    assert (found[0].title, found[0].subtitle) == ("Bilan", "Présentation")
    assert found[1].title == "Des points longs" and found[2].title == "Des points longs (suite)"
    assert found[1].sources == (1,)
    tables = [s for s in found if any(isinstance(p, Rows) for p in s.pieces)]
    assert len(tables) > 1 and all(slide.sources == (2,) for slide in tables)
    headers = [[plain(c) for c in p.header] for s in tables for p in s.pieces if type(p) is Rows]
    assert headers == [["Classe", "Élèves", "Remarque"]] * len(tables)
    assert found[-1].title == "Sources" and 3 <= len(found) <= 25
    drawn = [slide for slide in laid() if any(isinstance(p, Drawn) for p in slide.pieces)]
    assert [slide.sources for slide in drawn] == [(1,), (2,)]


def test_too_many_slides_are_refused_with_their_number() -> None:
    """AC-2."""
    text = "\n\n".join(f"## Titre {n}\n\n- Un point" for n in range(24))
    with pytest.raises(TooManySlides) as refused:
        slides_of(content(text), [])
    assert refused.value.count == 26
    assert len(slides_of(content(text.replace("## Titre 23", "Suite")), [])) == 25


def test_a_heading_goes_with_what_follows() -> None:
    lines = "\n".join(f"Ligne {n}\\" for n in range(12))
    found = laid(f"## A\n\n{lines}\nfin\n\n### Sous-titre\n\nUn texte\\\nqui suit\\\nencore")
    last = [plain(p.runs) for p in found[2].pieces if isinstance(p, Text)]
    assert last[0] == "Sous-titre"


def test_bars_are_read_from_their_names() -> None:
    """AC-10, FR-11, FR-14."""
    given = content(incomplete=True, confidential=True)
    found = slides_of(given, charts())
    archive = zipfile.ZipFile(io.BytesIO(slides.write(given, found)))
    pages = [archive.read(f"ppt/slides/slide{n + 1}.xml").decode() for n in range(len(found))]
    assert "Résultat incomplet" in pages[0]
    assert all("Confidentiel" in page and 'type="title"' in page for page in pages)
    drawing = next(page for page in pages if "Tableau 1 en barres" in page)
    assert drawing.count('descr="') == 4 and "Retours : 450" in drawing
    assert "Bilan" not in archive.read("docProps/core.xml").decode()


ARIAL = Path("C:/Windows/Fonts/arial.ttf")


def test_lines_are_the_text_and_never_wider_than_arial() -> None:
    text = "L'été, « 1 200 € » à 50 % — où ? ÉLÈVE N° 12 @mail; WWW mmm (fin) العقود الإجمالي ✓"
    assert plain(joined(wrap([Run(text)], 60, 20))) == text
    assert plain(joined(wrap([Run("mot " + "x" * 200)], 60, 20))) == "mot " + "x" * 200
    if ARIAL.exists():
        font = ImageFont.truetype(str(ARIAL), 1000)
        for char in set(text):
            assert font.getlength(char) / 1000 <= width_of(char, 1), char
