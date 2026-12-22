"""The real reader: Docling, in the reading child only (spec 004, FR-24, FR-25; plan « Lecteur
Docling », P2, P7, R3; T001 settings; T037).

`create` is the production factory (`worker.DOCLING_READER`,
`"app.ingestion.docling_reader:create"`) that the reading child imports after its offline variables
and its network guard (`reader_process`), with `{"artifacts_path": <LOCAL_MODELS_DIR>/docling}`. It
lowers the child's priority, keeps PyTorch to 2 threads and builds the `DocumentConverter` **once
per child**:

- the formats of FR-15 only (PDF, images, DOCX, PPTX, XLSX, Markdown and plain text, CSV, HTML);
- models from the local artifacts folder only; remote services, external plugins, picture
  classification and description, code and formula enrichment, chart extraction: off; no page,
  picture or table image kept; no backend fetches anything (remote or local);
- OCR by RapidOCR on PyTorch (the `standard` extra has no `onnxruntime`), TableFormer `FAST`,
  batches of 1, 2 threads on the CPU, priority below normal: measured in T001 (5 bis), a question
  waits at most ≈ 3.4 s while a document is read.

Building the converter loads no model: Docling initializes a pipeline at the first document of its
format. A conversion gets the bytes of the original, named `<document_id><extension>` (Docling's
logs never see the user's file name), and the platform limits. A status other than success, or a
document Docling cannot load, is `unreadable`; nothing with text is `no_text`.

The mapping (`to_parsed`) needs `docling-core` only (no model, no PyTorch): Docling itself is
imported in `create` and `read` only, so importing this module loads neither.
"""

import ctypes
import os
import sys
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

from docling_core.types.doc import (
    DoclingDocument,
    ListItem,
    NodeItem,
    SectionHeaderItem,
    TableItem,
    TextItem,
    TitleItem,
)

from app.ingestion.reader import Block, ParsedDocument, ReadError, ReadLimits
from app.schemas.documents import MediaType
from app.schemas.search import LocationKind

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter

THREADS: Final = 2
BATCH_SIZE: Final = 1
BELOW_NORMAL_PRIORITY_CLASS: Final = 0x4000  # Windows
NICENESS: Final = 10  # elsewhere

# Plan R3: what `Block.page` counts, per format. DOCX, TXT, Markdown, CSV and HTML have no pages.
LOCATION_KINDS: Final[dict[MediaType, LocationKind]] = {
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

# The extension Docling sees (it guesses the format from the extension and the first bytes).
EXTENSIONS: Final[dict[MediaType, str]] = {
    "pdf": ".pdf",
    "png": ".png",
    "jpeg": ".jpg",
    "tiff": ".tif",
    "docx": ".docx",
    "pptx": ".pptx",
    "xlsx": ".xlsx",
    "txt": ".txt",
    "md": ".md",
    "csv": ".csv",
    "html": ".html",
}

SUCCESS: Final = "success"  # docling's `ConversionStatus.SUCCESS` (a `str` enum)


class Converter(Protocol):
    """What the reader needs of Docling's `DocumentConverter` (a stand-in in the tests)."""

    def convert(
        self,
        source: Any,
        *,
        raises_on_error: bool,
        max_num_pages: int,
        max_zip_expanded_size: int,
        max_zip_member_count: int,
    ) -> Any: ...


# --- Docling's items → blocks (docling-core only) -------------------------------------------


def _page(item: NodeItem, location_kind: LocationKind) -> int | None:
    if location_kind == "none":
        return None
    provenance = getattr(item, "prov", None) or []
    return provenance[0].page_no if provenance else None


def _block(item: NodeItem, location_kind: LocationKind) -> Block | None:
    """One block for an item of the body, or None (pictures, forms, key-value areas, groups, and
    anything without text)."""
    page = _page(item, location_kind)
    if isinstance(item, TableItem):
        rows = tuple(
            cells
            for cells in (tuple(cell.text.strip() for cell in row) for row in item.data.grid)
            if any(cells)
        )
        return Block("table", "", page=page, rows=rows) if rows else None
    if not isinstance(item, TextItem):
        return None
    text = item.text.strip()
    if not text:
        return None
    if isinstance(item, TitleItem):
        return Block("heading", text, level=1, page=page)
    if isinstance(item, SectionHeaderItem):
        return Block("heading", text, level=item.level + 1, page=page)  # below the title
    if isinstance(item, ListItem):
        return Block("list_item", text, page=page)
    return Block("paragraph", text, page=page)  # text, caption, footnote, code, formula…


def to_parsed(document: DoclingDocument, media_type: MediaType) -> ParsedDocument:
    """The blocks of the document's body, in reading order (FR-24, P8). Pages count for PDF and
    images, slides for PPTX, sheets for XLSX; the other formats have none (R3). Raises
    `ReadError("no_text")` when nothing has text (a blank scan, AC-31)."""
    location_kind = LOCATION_KINDS[media_type]
    blocks = tuple(
        block
        for item, _ in document.iterate_items()
        if (block := _block(item, location_kind)) is not None
    )
    if not blocks:
        raise ReadError("no_text")
    page_count = 0
    if location_kind != "none":
        page_count = max([len(document.pages), *(b.page for b in blocks if b.page is not None)])
    return ParsedDocument(blocks=blocks, page_count=page_count, location_kind=location_kind)


def document_from_result(result: Any, media_type: MediaType) -> ParsedDocument:
    """A conversion result of Docling: anything but a success (failure, partial success, skipped)
    is `unreadable`: a partial reading is never indexed."""
    if result.status != SUCCESS:
        raise ReadError("unreadable")
    return to_parsed(result.document, media_type)


# --- the reader --------------------------------------------------------------------------------


class DoclingReader:
    """Implements `app.ingestion.reader.DocumentReader` with one Docling converter."""

    def __init__(self, converter: Converter) -> None:
        self.converter = converter

    def read(self, path: Path, media_type: MediaType, limits: ReadLimits) -> ParsedDocument:
        from docling.exceptions import ConversionError
        from docling_core.types.io import DocumentStream

        # Read at once: the original is not held open (locked, under Windows) while Docling works.
        source = DocumentStream(
            name=f"{path.name}{EXTENSIONS[media_type]}", stream=BytesIO(path.read_bytes())
        )
        try:
            result = self.converter.convert(
                source,
                raises_on_error=False,
                max_num_pages=limits.max_pages,
                max_zip_expanded_size=limits.max_uncompressed_bytes,
                max_zip_member_count=limits.max_archive_entries,
            )
        except ConversionError:  # the document could not be loaded (corrupt): never its message
            raise ReadError("unreadable") from None
        return document_from_result(result, media_type)


# --- the production factory (reading child only) ----------------------------------------------


def _lower_priority() -> None:
    """The child yields the processor to the API and the embedding service (T001, 5 bis). A
    failure is ignored: the priority is a tuning, the reading goes on without it."""
    if sys.platform == "win32":
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # own prototypes, not windll's
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel32.SetPriorityClass.restype = wintypes.BOOL
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
    else:
        os.nice(NICENESS)


def build_converter(artifacts_path: Path) -> "DocumentConverter":
    """Docling's converter with the options of the plan and of T001 (see the module docstring).
    No model is loaded here."""
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.backend_options import (
        CsvBackendOptions,
        HTMLBackendOptions,
        MarkdownBackendOptions,
        MsExcelBackendOptions,
        MsPowerpointBackendOptions,
        MsWordBackendOptions,
    )
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        ConvertPipelineOptions,
        PdfPipelineOptions,
        RapidOcrOptions,
        TableFormerMode,
        TableStructureOptions,
    )
    from docling.document_converter import (
        CsvFormatOption,
        DocumentConverter,
        ExcelFormatOption,
        FormatOption,
        HTMLFormatOption,
        ImageFormatOption,
        MarkdownFormatOption,
        PdfFormatOption,
        PowerpointFormatOption,
        WordFormatOption,
    )

    common: dict[str, Any] = {
        "artifacts_path": artifacts_path,
        "enable_remote_services": False,
        "allow_external_plugins": False,
        "do_picture_classification": False,
        "do_picture_description": False,
        "do_chart_extraction": False,
        "accelerator_options": AcceleratorOptions(device="cpu", num_threads=THREADS),
    }
    paginated = PdfPipelineOptions(
        **common,
        do_ocr=True,
        ocr_options=RapidOcrOptions(backend="torch"),
        do_table_structure=True,
        table_structure_options=TableStructureOptions(mode=TableFormerMode.FAST),
        do_code_enrichment=False,
        do_formula_enrichment=False,
        generate_page_images=False,
        generate_picture_images=False,
        generate_table_images=False,
        layout_batch_size=BATCH_SIZE,
        ocr_batch_size=BATCH_SIZE,
        table_batch_size=BATCH_SIZE,
    )
    no_fetch: dict[str, Any] = {"enable_remote_fetch": False, "enable_local_fetch": False}
    format_options: dict[InputFormat, FormatOption] = {
        InputFormat.PDF: PdfFormatOption(pipeline_options=paginated),
        InputFormat.IMAGE: ImageFormatOption(pipeline_options=paginated),
        InputFormat.DOCX: WordFormatOption(
            pipeline_options=ConvertPipelineOptions(**common),
            backend_options=MsWordBackendOptions(**no_fetch),
        ),
        InputFormat.PPTX: PowerpointFormatOption(
            pipeline_options=ConvertPipelineOptions(**common),
            backend_options=MsPowerpointBackendOptions(**no_fetch),
        ),
        InputFormat.XLSX: ExcelFormatOption(
            pipeline_options=ConvertPipelineOptions(**common),
            backend_options=MsExcelBackendOptions(**no_fetch),
        ),
        InputFormat.MD: MarkdownFormatOption(  # Markdown and plain text
            pipeline_options=ConvertPipelineOptions(**common),
            backend_options=MarkdownBackendOptions(**no_fetch, fetch_images=False),
        ),
        InputFormat.CSV: CsvFormatOption(
            pipeline_options=ConvertPipelineOptions(**common),
            backend_options=CsvBackendOptions(**no_fetch),
        ),
        InputFormat.HTML: HTMLFormatOption(  # parsed, never rendered
            pipeline_options=ConvertPipelineOptions(**common),
            backend_options=HTMLBackendOptions(**no_fetch, fetch_images=False, render_page=False),
        ),
    }
    return DocumentConverter(allowed_formats=list(format_options), format_options=format_options)


def create(artifacts_path: str) -> DoclingReader:
    """The production factory, called once in each reading child (after its network guard)."""
    _lower_priority()
    import torch

    torch.set_num_threads(THREADS)
    return DoclingReader(build_converter(Path(artifacts_path)))
