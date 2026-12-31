"""The reader of a file read at once (spec 047, T002; AC-1, AC-2, AC-4)."""

import asyncio
import io
from collections.abc import Callable
from pathlib import Path

import docx
import openpyxl
import pptx
import pytest
from pptx.util import Inches

from app.ingestion.light_reader import LightReader
from app.ingestion.reader import ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import MediaType
from app.services.immediate_reading import ImmediateReading, InPlace, ReadNow, child
from tests.conftest import settings_for_tests
from tests.fakes import files
from tests.fakes.clock import FakeClock
from tests.fakes.encrypted_pdf import encrypted_pdf

LIMITS = ReadLimits(max_pages=50, max_uncompressed_bytes=1 << 28, max_archive_entries=1_000)
Read = Callable[[bytes, MediaType], ParsedDocument]


@pytest.fixture
def read(tmp_path: Path) -> Read:
    def reading(content: bytes, media_type: MediaType) -> ParsedDocument:
        path = tmp_path / "file"
        path.write_bytes(content)
        return InPlace().read(path, media_type, LIMITS)

    return reading


def words(document: ParsedDocument) -> str:
    return "\n".join([b.text for b in document.blocks] + [str(b.rows) for b in document.blocks])


def workbook(rows: list[list[object]], **sheets: list[list[object]]) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Ventes"
    for row in rows:
        sheet.append(row)
    for name, others in sheets.items():
        other = book.create_sheet(name)
        for row in others:
            other.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_text_and_markdown(read: Read) -> None:
    found = read("# Bail\n\nPréavis de trois mois.\n\n- un\n- deux\n".encode(), "md")
    assert [(b.kind, b.level) for b in found.blocks] == [
        ("heading", 1),
        ("paragraph", None),
        ("list_item", None),
        ("list_item", None),
    ]
    # A file saved by an old Windows program.
    assert "Préavis" in words(read("Préavis".encode("cp1252"), "txt"))


@pytest.mark.parametrize("separator", [";", ","])
def test_a_row_keeps_its_number_in_a_csv(read: Read, separator: str) -> None:
    lines = [["Client", "Montant"], ["Awa", "12500"], ["Koffi", "7500"]]
    content = "\n".join(separator.join(line) for line in lines).encode()
    [table] = [b for b in read(content, "csv").blocks if b.kind == "table"]
    assert table.rows == (
        ("Ligne (titres : 1)", "Client", "Montant"),
        ("2", "Awa", "12500"),
        ("3", "Koffi", "7500"),
    )


def test_each_sheet_and_its_row_numbers(read: Read) -> None:
    found = read(workbook([["Client"], ["Awa"], [], ["Koffi"]], Stock=[["Riz"], [3]]), "xlsx")
    assert found.location_kind == "sheet" and found.page_count == 2
    tables = [b for b in found.blocks if b.kind == "table"]
    assert [row[0] for row in tables[0].rows] == ["Ligne (titres : 1)", "2", "4"]
    assert [b.text for b in found.blocks if b.kind == "heading"] == ["Ventes", "Stock"]


def test_a_formula_is_never_computed(read: Read) -> None:
    """Only its saved result counts: this one was never saved by a spreadsheet program."""
    found = read(workbook([["Client", "Total"], ["Awa", "=1200+34"]]), "xlsx")
    assert "1234" not in words(found)


def test_a_page_without_its_scripts(read: Read) -> None:
    content = (
        "<html><head><title>x</title></head><body><h2>Tarifs</h2><p>Riz : <b>500</b> F</p>"
        "<script>steal('secret')</script><style>p{}</style><table><tr><th>A</th></tr>"
        "<tr><td>1</td></tr></table></body></html>"
    )
    found = read(content.encode(), "html")
    assert [b.kind for b in found.blocks] == ["heading", "paragraph", "table"]
    assert "Riz : 500 F" in words(found)
    assert "steal" not in words(found) and "p{}" not in words(found)


def test_word_and_powerpoint(read: Read) -> None:
    document = docx.Document()
    document.add_heading("Contrat", 1)
    document.add_paragraph("Préavis de trois mois.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Loyer", "90 000"
    out = io.BytesIO()
    document.save(out)
    found = read(out.getvalue(), "docx")
    assert [b.kind for b in found.blocks] == ["heading", "paragraph", "table"]
    assert found.blocks[2].rows == (("Loyer", "90 000"),)

    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    assert slide.shapes.title is not None
    slide.shapes.title.text = "Bilan"
    box = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(3), Inches(1))
    box.text_frame.text = "Ventes en hausse"
    out = io.BytesIO()
    deck.save(out)
    found = read(out.getvalue(), "pptx")
    assert [(b.text, b.page) for b in found.blocks] == [("Bilan", 1), ("Ventes en hausse", 1)]


def test_a_pdf_page_by_page(read: Read) -> None:
    found = read(files.pdf(pages=3), "pdf")
    assert found.location_kind == "page" and found.page_count == 3
    assert {b.page for b in found.blocks} == {1, 2, 3}


@pytest.mark.parametrize(
    ("content", "media_type", "reason"),
    [
        (b"  \n ", "txt", "no_text"),
        (b"a\0b", "txt", "unreadable"),
        (b"<html><body><script>x</script></body></html>", "html", "no_text"),
        (b"%PDF-1.7 broken", "pdf", "unreadable"),
        (encrypted_pdf(), "pdf", "password_protected"),
        (files.pdf(pages=51), "pdf", "too_long"),
        (files.zip_archive(), "docx", "unreadable"),
    ],
)
def test_what_is_not_read(read: Read, content: bytes, media_type: MediaType, reason: str) -> None:
    with pytest.raises(ReadError) as refused:
        read(content, media_type)
    assert refused.value.reason == reason


def test_an_image_has_no_text(tmp_path: Path) -> None:
    path = files.write_sample(tmp_path, "png")
    with pytest.raises(ReadError) as refused:
        LightReader().read(path, "png", LIMITS)
    assert refused.value.reason == "no_text"


def test_deep_page_does_not_overflow(read: Read) -> None:
    deep = "<div>" * 5_000 + "fond" + "</div>" * 5_000
    try:
        assert "fond" in words(read(deep.encode(), "html"))
    except ReadError as refused:  # what the parser gives up on is a refusal, never a crash
        assert refused.reason in ("no_text", "unreadable")


def test_in_its_real_child_process(tmp_path: Path) -> None:
    """As the installation does: the isolated child, its time limit, its refusals; then no process
    is left."""
    settings = settings_for_tests()
    reader = child(settings, FakeClock())
    path = tmp_path / "ventes.csv"
    path.write_bytes(b"Client;Montant\nAwa;12500\n")
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7 broken")
    photo = tmp_path / "photo.png"
    photo.write_bytes(files.png())
    out_dir = tmp_path / "photo"
    out_dir.mkdir()

    async def both() -> ReadNow:
        reading = ImmediateReading(reader, settings)
        try:
            with pytest.raises(ReadError) as refused:
                await reading.read(broken, "pdf")
            assert refused.value.reason == "unreadable"
            # Spec 048 (AC-9): the photo is made again there too, never in the API.
            assert (await reading.photo(photo, "png", out_dir)).startswith(b"\xff\xd8\xff")
            return await reading.read(path, "csv")
        finally:
            await reading.close()

    found = asyncio.run(both())
    assert "12500" in found.passages[0].text
