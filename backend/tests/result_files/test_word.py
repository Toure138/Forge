"""The Word file of a result (spec 036, T004; FR-2, FR-3, FR-8, FR-11, FR-14, FR-17; AC-1, AC-4,
AC-5, AC-10)."""

import io
import zipfile
from typing import Any

import pytest
from docx import Document

from app.result_files import word
from app.result_files.check import check_word
from tests.result_files.results import ARABIC, LONG, TEXT, TRAPS, WIDE, charts, content


def made(text: str = TEXT, **more: Any) -> bytes:
    """A file that passed the check."""
    given, blocks = content(text, **more), charts(text)
    data = word.write(given, blocks)
    confidential = word.CONFIDENTIAL if given.confidential else None
    check_word(data, word.texts(given, blocks), confidential=confidential)
    return data


@pytest.mark.parametrize(
    "text", [TEXT, ARABIC, LONG, TRAPS, WIDE], ids=["all", "arabic", "long", "trap", "wide"]
)
def test_the_file_says_everything_once_in_order(text: str) -> None:
    """AC-1, AC-4, AC-5: `check_word` compares every paragraph, and refuses what acts."""
    made(text)


def test_it_has_true_styles_lists_and_tables() -> None:
    """AC-1, AC-10."""
    document = Document(io.BytesIO(made(incomplete=True, confidential=True)))
    styles = [(p.style.name, p.text) for p in document.paragraphs if p.style and p.text]
    assert styles[:3] == [
        ("Title", "Bilan"),
        ("Forge Notice", "Résultat incomplet"),
        ("Heading 1", "Bilan des ventes"),
    ]
    assert ("Heading 2", "Points") in styles and ("Heading 3", "Formule et code") in styles
    assert styles[-3:] == [
        ("Heading 1", "Sources"),
        ("Normal", "[1] Ventes.pdf"),
        ("Normal", "[2] Dossiers.xlsx"),
    ]
    items = [p for p in document.paragraphs if p.style and p.style.name == "Forge Item"]
    counted = [p._p.pPr.numPr.numId.val for p in items]
    assert counted[0] == counted[2] and counted[3] == counted[4] != counted[0]
    xml = zipfile.ZipFile(io.BytesIO(made())).read("word/document.xml").decode()
    assert xml.count("<w:tblHeader/>") == 2  # both tables of the text
    assert 'descr="Ventes : 1\u202f200 €"' in xml or 'descr="Ventes : 1 200 €"' in xml
    assert 'descr="Tableau 2 en courbe"' in xml
    assert document.sections[0].header.paragraphs[0].text == "Confidentiel"


def test_without_the_sources_nothing_tells_them() -> None:
    from app.result_files.content import Content, read
    from app.services.export_content import without_sources

    given = Content("Bilan", read(without_sources(TEXT, {1, 2}), {1, 2}))
    said = word.texts(given, [])
    assert "Sources" not in said and not any("[1]" in text for text in said)


def test_a_text_from_right_to_left_is_written_so() -> None:
    """AC-4."""
    xml = zipfile.ZipFile(io.BytesIO(made(ARABIC))).read("word/document.xml").decode()
    assert xml.count("<w:bidi/>") == 7 and xml.count("<w:bidiVisual/>") == 1
    assert "<w:bidi/>" not in zipfile.ZipFile(io.BytesIO(made())).read("word/document.xml").decode()


def test_the_properties_say_nothing() -> None:
    """AC-5: nor the title, nor who, nor when."""
    core = zipfile.ZipFile(io.BytesIO(made())).read("docProps/core.xml").decode()
    assert "Bilan" not in core and "python" not in core and "2000-01-01" in core
