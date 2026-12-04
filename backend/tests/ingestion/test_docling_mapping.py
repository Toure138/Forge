"""The Docling reader without its models (spec 004, T037; FR-24, FR-25, R3 of the plan, P2).

Documents are built in memory with `docling-core` (no model, no PyTorch): the mapping of Docling's
items to `Block`s, the location kind of each media type (R3), `no_text`, and a conversion status
other than success. The converter's options are checked in a fresh interpreter (importing
Docling's options loads PyTorch: the test process stays light); no model is loaded there either.
The real reading is covered by the `models` tests (`tests/models/test_local_models.py`).
"""

import json
import subprocess
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import pytest
from docling_core.types.doc import (
    BoundingBox,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    Size,
    TableCell,
    TableData,
)

from app.ingestion import docling_reader
from app.ingestion.docling_reader import LOCATION_KINDS, DoclingReader, document_from_result
from app.ingestion.reader import Block, ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import MediaType

BACKEND_DIR = Path(__file__).resolve().parents[2]
LIMITS = ReadLimits(max_pages=1_000, max_uncompressed_bytes=1 << 30, max_archive_entries=10_000)


def _prov(page: int) -> ProvenanceItem:
    return ProvenanceItem(page_no=page, bbox=BoundingBox(l=0, t=0, r=1, b=1), charspan=(0, 1))


def _document(pages: int = 0) -> DoclingDocument:
    document = DoclingDocument(name="in-memory")
    for number in range(1, pages + 1):
        document.add_page(page_no=number, size=Size(width=595, height=842))
    return document


def _table(rows: list[list[str]]) -> TableData:
    cells = [
        TableCell(
            text=text,
            start_row_offset_idx=r,
            end_row_offset_idx=r + 1,
            start_col_offset_idx=c,
            end_col_offset_idx=c + 1,
            column_header=r == 0,
        )
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    ]
    return TableData(num_rows=len(rows), num_cols=len(rows[0]), table_cells=cells)


def _heading_levels() -> tuple[DoclingDocument, list[Block]]:
    document = _document(pages=1)
    document.add_title(text="Contrat de service", prov=_prov(1))
    document.add_heading(text="Résiliation", level=1, prov=_prov(1))
    document.add_heading(text="Préavis", level=2, prov=_prov(1))
    document.add_heading(text="Annexe", level=1, prov=_prov(1))
    return document, [
        Block("heading", "Contrat de service", level=1, page=1),
        Block("heading", "Résiliation", level=2, page=1),
        Block("heading", "Préavis", level=3, page=1),
        Block("heading", "Annexe", level=2, page=1),
    ]


def _paragraph() -> tuple[DoclingDocument, list[Block]]:
    document = _document(pages=1)
    document.add_text(
        label=DocItemLabel.TEXT, text="  Le préavis est de trois mois.\n", prov=_prov(1)
    )
    document.add_text(label=DocItemLabel.TEXT, text=" \n\t ", prov=_prov(1))  # nothing: skipped
    document.add_text(label=DocItemLabel.CAPTION, text="Tableau 1 : tarifs", prov=_prov(1))
    document.add_text(label=DocItemLabel.FOOTNOTE, text="Voir l'article 4.", prov=_prov(1))
    document.add_code(text="print('fictif')", prov=_prov(1))
    return document, [
        Block("paragraph", "Le préavis est de trois mois.", page=1),
        Block("paragraph", "Tableau 1 : tarifs", page=1),
        Block("paragraph", "Voir l'article 4.", page=1),
        Block("paragraph", "print('fictif')", page=1),
    ]


def _list() -> tuple[DoclingDocument, list[Block]]:
    document = _document(pages=1)
    group = document.add_list_group()
    document.add_list_item(text="premier point", parent=group, prov=_prov(1))
    document.add_list_item(text="second point", parent=group, prov=_prov(1), enumerated=True)
    document.add_list_item(text="  ", parent=group, prov=_prov(1))  # nothing: skipped
    return document, [
        Block("list_item", "premier point", page=1),
        Block("list_item", "second point", page=1),
    ]


def _table_grid() -> tuple[DoclingDocument, list[Block]]:
    document = _document(pages=1)
    document.add_table(
        data=_table([["Article", "Quantité", "Prix"], ["Stylo", " 2 ", "3 €"], ["", "", ""]]),
        prov=_prov(1),
    )
    document.add_table(data=_table([["", ""], [" ", ""]]), prov=_prov(1))  # empty: skipped
    return document, [
        Block(
            "table",
            "",
            page=1,
            rows=(("Article", "Quantité", "Prix"), ("Stylo", "2", "3 €")),
        ),
    ]


def _page_numbers() -> tuple[DoclingDocument, list[Block]]:
    document = _document(pages=3)
    document.add_heading(text="Page un", level=1, prov=_prov(1))
    document.add_text(label=DocItemLabel.TEXT, text="Sur la page trois.", prov=_prov(3))
    document.add_text(label=DocItemLabel.TEXT, text="Sans provenance.")
    return document, [
        Block("heading", "Page un", level=2, page=1),
        Block("paragraph", "Sur la page trois.", page=3),
        Block("paragraph", "Sans provenance."),
    ]


CASES: dict[str, Callable[[], tuple[DoclingDocument, list[Block]]]] = {
    "heading_levels": _heading_levels,
    "paragraph": _paragraph,
    "list": _list,
    "table_grid": _table_grid,
    "page_numbers": _page_numbers,
}


@pytest.mark.parametrize("case", list(CASES))
def test_items_to_blocks(case: str) -> None:
    """FR-24, P8: titles and section headers become headings (a title is level 1, a section header
    of level n is level n + 1), text items paragraphs, list items list items, a table its grid
    (cells stripped, empty rows dropped); the page is the first provenance's page. Empty items
    are dropped. PDF here: pages count (R3)."""
    document, expected = CASES[case]()
    parsed = docling_reader.to_parsed(document, "pdf")
    assert list(parsed.blocks) == expected
    assert parsed.location_kind == "page"
    assert parsed.page_count == len(document.pages)


R3 = {
    "pdf": "page",
    "png": "page",
    "jpeg": "page",
    "tiff": "page",
    "pptx": "slide",
    "xlsx": "sheet",
    "docx": "none",
    "txt": "none",
    "md": "none",
    "csv": "none",
    "html": "none",
}


@pytest.mark.parametrize("media_type", get_args(MediaType))
def test_location_kind_per_media_type(media_type: MediaType) -> None:
    """R3: PDF and images give the page, PPTX the slide, XLSX the sheet; DOCX, TXT, Markdown, CSV
    and HTML have no pages: no page on any block, `page_count` 0 (stored as NULL), even if Docling
    gives a provenance."""
    assert set(LOCATION_KINDS) == set(get_args(MediaType))
    assert LOCATION_KINDS[media_type] == R3[media_type]
    document = _document(pages=2)
    document.add_text(label=DocItemLabel.TEXT, text="Sur la deuxième.", prov=_prov(2))
    parsed = docling_reader.to_parsed(document, media_type)
    assert parsed.location_kind == R3[media_type]
    if R3[media_type] == "none":
        assert parsed.blocks == (Block("paragraph", "Sur la deuxième."),)
        assert parsed.page_count == 0
    else:
        assert parsed.blocks == (Block("paragraph", "Sur la deuxième.", page=2),)
        assert parsed.page_count == 2


def test_page_count_covers_every_block_page() -> None:
    """A provenance beyond the document's page list still fits in `page_count` (a sheet or slide
    that Docling did not list as a page)."""
    document = _document(pages=1)
    document.add_text(label=DocItemLabel.TEXT, text="Feuille trois.", prov=_prov(3))
    parsed = docling_reader.to_parsed(document, "xlsx")
    assert parsed.page_count == 3
    assert parsed.blocks[0].page == 3


def _no_text_documents() -> dict[str, DoclingDocument]:
    empty = _document(pages=1)
    blank = _document(pages=1)
    blank.add_text(label=DocItemLabel.TEXT, text="  \n ", prov=_prov(1))
    blank.add_title(text="\t", prov=_prov(1))
    blank.add_table(data=_table([["", ""], ["", " "]]), prov=_prov(1))
    blank.add_picture(prov=_prov(1))
    return {"empty": empty, "blank": blank}


@pytest.mark.parametrize("name", ["empty", "blank"])
def test_no_text_gives_no_text_reason(name: str) -> None:
    """AC-31 (blank scan): nothing with text (no item, or only blanks, an empty table, a picture)
    is `no_text`, whatever the format."""
    document = _no_text_documents()[name]
    for media_type in ("pdf", "png", "docx", "xlsx"):
        with pytest.raises(ReadError) as caught:
            docling_reader.to_parsed(document, media_type)
        assert caught.value.reason == "no_text"
        assert caught.value.args == ("no_text",)


def _text_document() -> DoclingDocument:
    document = _document(pages=1)
    document.add_text(label=DocItemLabel.TEXT, text="Du texte.", prov=_prov(1))
    return document


@pytest.mark.parametrize("status", ["failure", "partial_success", "skipped", "pending", "started"])
def test_non_success_status_is_unreadable(status: str) -> None:
    """Plan « Lecteur Docling »: a conversion status other than success is `unreadable`, even when
    Docling produced some text (a partial reading is never indexed); success gives the blocks.
    Docling's `ConversionStatus` is a `str` enum: its values compare equal to these strings."""
    with pytest.raises(ReadError) as caught:
        document_from_result(SimpleNamespace(status=status, document=_text_document()), "pdf")
    assert caught.value.reason == "unreadable"
    parsed = document_from_result(
        SimpleNamespace(status="success", document=_text_document()), "pdf"
    )
    assert parsed == ParsedDocument(
        blocks=(Block("paragraph", "Du texte.", page=1),), page_count=1, location_kind="page"
    )


class RecordingConverter:
    """Stands for Docling's `DocumentConverter`: records what `convert` receives."""

    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def convert(self, source: Any, **options: Any) -> Any:
        self.calls.append({"name": source.name, "data": source.stream.read(), **options})
        if self.error is not None:
            raise self.error
        return self.result


def test_reader_sends_only_the_id_and_the_limits(tmp_path: Path) -> None:
    """FR-25, P3: Docling sees `<document_id><extension>` (never the user's file name) and the
    bytes of the original, read once (the original is not held open during the conversion); the
    platform limits are passed on; errors are not raised by Docling but returned as a status."""
    original = tmp_path / "0b5c1a3e-5f0b-4c43-9d0e-2f1f6a1d7c11"
    original.write_bytes(b"PK fictitious bytes")
    converter = RecordingConverter(SimpleNamespace(status="success", document=_text_document()))
    parsed = DoclingReader(converter).read(original, "docx", LIMITS)
    assert parsed.blocks == (Block("paragraph", "Du texte."),)
    assert parsed.location_kind == "none"
    (call,) = converter.calls
    assert call == {
        "name": "0b5c1a3e-5f0b-4c43-9d0e-2f1f6a1d7c11.docx",
        "data": b"PK fictitious bytes",
        "raises_on_error": False,
        "max_num_pages": LIMITS.max_pages,
        "max_zip_expanded_size": LIMITS.max_uncompressed_bytes,
        "max_zip_member_count": LIMITS.max_archive_entries,
    }


@pytest.mark.parametrize(
    ("media_type", "extension"),
    [
        ("pdf", ".pdf"),
        ("png", ".png"),
        ("jpeg", ".jpg"),
        ("tiff", ".tif"),
        ("docx", ".docx"),
        ("pptx", ".pptx"),
        ("xlsx", ".xlsx"),
        ("txt", ".txt"),
        ("md", ".md"),
        ("csv", ".csv"),
        ("html", ".html"),
    ],
)
def test_stream_extension_per_media_type(
    tmp_path: Path, media_type: MediaType, extension: str
) -> None:
    original = tmp_path / "doc-id"
    original.write_bytes(b"x")
    converter = RecordingConverter(SimpleNamespace(status="success", document=_text_document()))
    DoclingReader(converter).read(original, media_type, LIMITS)
    assert converter.calls[0]["name"] == f"doc-id{extension}"


def test_docling_conversion_error_is_unreadable(tmp_path: Path) -> None:
    """A document Docling cannot load (its `ConversionError`, e.g. a corrupt package) is
    `unreadable`; any other exception goes up (the worker retries it, then `internal_error`)."""
    from docling.exceptions import ConversionError, DocumentLoadError

    original = tmp_path / "doc-id"
    original.write_bytes(b"x")
    for error in (ConversionError("corrupt: Document fictif"), DocumentLoadError("bad bytes")):
        with pytest.raises(ReadError) as caught:
            DoclingReader(RecordingConverter(error=error)).read(original, "docx", LIMITS)
        assert caught.value.args == ("unreadable",)
        assert caught.value.__cause__ is None and caught.value.__suppress_context__
    with pytest.raises(MemoryError):
        DoclingReader(RecordingConverter(error=MemoryError())).read(original, "docx", LIMITS)


OPTIONS_PROBE = textwrap.dedent(
    """
    import json, os, sys
    from pathlib import Path
    from app.ingestion import docling_reader

    reader = docling_reader.create(artifacts_path=sys.argv[1])
    converter = reader.converter
    from docling.datamodel.base_models import InputFormat
    import torch

    def dump(options):
        return None if options is None else options.model_dump(mode="json")

    formats = {}
    for fmt, option in converter.format_to_options.items():
        ocr = getattr(option.pipeline_options, "ocr_options", None)
        formats[fmt.value] = {
            "pipeline": dump(option.pipeline_options),
            "backend_options": dump(option.backend_options),
            "ocr_engine": None if ocr is None else type(ocr).__name__,
            "ocr": dump(ocr),
            # Typed as a base class in the pipeline options: dumped on its own.
            "table": dump(getattr(option.pipeline_options, "table_structure_options", None)),
        }
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetPriorityClass.argtypes = (wintypes.HANDLE,)
        kernel32.GetPriorityClass.restype = wintypes.DWORD
        priority = kernel32.GetPriorityClass(kernel32.GetCurrentProcess())
    else:
        priority = os.nice(0)
    print(json.dumps({
        "allowed": sorted(f.value for f in converter.allowed_formats),
        "formats": formats,
        "initialized_pipelines": len(converter.initialized_pipelines),
        "torch_threads": torch.get_num_threads(),
        "priority": priority,
        "models_loaded": sorted(
            m for m in sys.modules if m.startswith(("sentence_transformers",))
        ),
    }))
    """
)

FR15_FORMATS = ["csv", "docx", "html", "image", "md", "pdf", "pptx", "xlsx"]
BELOW_NORMAL_PRIORITY_CLASS = 0x4000


@pytest.fixture(scope="module")
def converter_options(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The production factory (`create`) run in a fresh interpreter, with an artifacts folder that
    holds nothing: building the converter loads no model (pipelines are initialized at the first
    conversion), so nothing is read from it and nothing is downloaded."""
    artifacts = tmp_path_factory.mktemp("artifacts")
    completed = subprocess.run(
        [sys.executable, "-c", OPTIONS_PROBE, str(artifacts)],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    result: dict[str, Any] = json.loads(completed.stdout.strip().splitlines()[-1])
    result["artifacts"] = str(artifacts)
    return result


def test_converter_options_are_offline_and_minimal(converter_options: dict[str, Any]) -> None:
    """Plan « Lecteur Docling » and its T001 settings: the formats of FR-15 only; remote services
    and external plugins off; every enrichment off (pictures, code, formulas, charts); OCR by
    RapidOCR on PyTorch; TableFormer FAST; batches of 1; 2 threads on the CPU; the local artifacts
    folder; nothing fetched by any backend; the child at a lower priority; no model loaded."""
    options = converter_options
    artifacts = options["artifacts"]
    assert options["allowed"] == FR15_FORMATS
    assert sorted(options["formats"]) == FR15_FORMATS
    assert options["initialized_pipelines"] == 0
    assert options["models_loaded"] == []
    assert options["torch_threads"] == 2
    if sys.platform == "win32":
        assert options["priority"] == BELOW_NORMAL_PRIORITY_CLASS
    else:
        assert options["priority"] > 0

    for fmt, option in options["formats"].items():
        pipeline = option["pipeline"]
        assert pipeline is not None, fmt
        assert pipeline["enable_remote_services"] is False, fmt
        assert pipeline["allow_external_plugins"] is False, fmt
        assert Path(pipeline["artifacts_path"]) == Path(artifacts), fmt
        assert pipeline["do_picture_classification"] is False, fmt
        assert pipeline["do_picture_description"] is False, fmt
        assert pipeline["do_chart_extraction"] is False, fmt
        assert pipeline["accelerator_options"]["device"] == "cpu", fmt
        assert pipeline["accelerator_options"]["num_threads"] == 2, fmt
        backend = option["backend_options"]
        if fmt not in ("pdf", "image"):
            assert backend is not None, fmt
            assert backend["enable_remote_fetch"] is False, fmt
            assert backend["enable_local_fetch"] is False, fmt
            assert backend.get("fetch_images", False) is False, fmt
            assert backend.get("render_page", False) is False, fmt

    for fmt in ("pdf", "image"):
        pipeline = options["formats"][fmt]["pipeline"]
        assert pipeline["do_ocr"] is True
        assert options["formats"][fmt]["ocr_engine"] == "RapidOcrOptions"
        assert options["formats"][fmt]["ocr"]["backend"] == "torch"
        assert pipeline["do_table_structure"] is True
        assert options["formats"][fmt]["table"]["mode"] == "fast"
        assert pipeline["do_code_enrichment"] is False
        assert pipeline["do_formula_enrichment"] is False
        assert pipeline["generate_picture_images"] is False
        assert pipeline["generate_page_images"] is False
        assert pipeline["generate_table_images"] is False
        assert pipeline["layout_batch_size"] == 1
        assert pipeline["ocr_batch_size"] == 1
        assert pipeline["table_batch_size"] == 1
