"""The exports of Google's native files, read by the real local models (spec 006, T071; AC-33,
FR-32; plan P9, P10, U5, U6).

Marked `models`: skipped unless `RUN_MODELS=1`, never in `check.ps1`. Run it alone, with the user's
agreement, no Ollama model loaded and ≈ 4 GiB of memory available (bge-m3 in the embedding service
and the Docling child are loaded together, as in production):

    $env:RUN_MODELS=1; uv run pytest -m models tests/models/test_drive_exports.py

Google is the fake Drive: it serves the fictitious exports of `tests/corpus/drive/` (a document
with a table, a presentation of three slides, a spreadsheet of two sheets), each with the comments
and suggestions of a reviewer, and the scan of `tests/corpus/` as an ordinary file, so that the OCR
reads something too (an export has no image). The worker is the one of production: the export
brought with the holder's token, its annotations removed, Docling in the reading child, bge-m3
behind `EmbeddingClient`. Whether the real Google exports the same way is for the live test (AC-74).

`check_exports` takes the stored passages only: it knows nothing of the models.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from app.ingestion.embedder import expected_model_id
from tests.corpus import generate_corpus as base_corpus
from tests.corpus.drive import generate_corpus as corpus
from tests.factories import Mount, World
from tests.fakes.drive import (
    DOCUMENT,
    DOCX,
    PPTX,
    PRESENTATION,
    SPREADSHEET,
    XLSX,
    DriveItem,
    FakeDrive,
)
from tests.models.test_local_models import (
    api_embedder,
    docling_worker,
    embedding_service,
    load_bge_m3,
    models_settings,
    search,
    table_line,
)

pytestmark = pytest.mark.models

FOLDER = "Exports natifs"
# (file of the corpus, native type, export asked for)
EXPORTS = (
    (corpus.BADGES_DOCX, DOCUMENT, DOCX),
    (corpus.SLIDES_PPTX, PRESENTATION, PPTX),
    (corpus.TARIFFS_XLSX, SPREADSHEET, XLSX),
)
# What the reviewer wrote, never indexed (FR-34); what a suggestion deletes is still there.
ANNOTATIONS = (
    corpus.DOCX_COMMENT,
    corpus.PPTX_COMMENT,
    corpus.XLSX_COMMENT,
    corpus.SUGGESTED_INSERTION,
)

Passages = Mapping[str, Sequence[Mapping[str, Any]]]  # corpus file -> its passages, in order


def add_exports(drive: FakeDrive, owner: str) -> tuple[DriveItem, dict[str, DriveItem]]:
    """A folder of `owner` with the three native files: the folder, and each file by its name in
    the corpus."""
    folder = drive.add_folder(FOLDER, owner=owner)
    files = {
        name: drive.add_file(
            corpus.DRIVE_NAMES[name],
            parent=folder.id,
            mime_type=native,
            exports={export: corpus.read(name)},
        )
        for name, native, export in EXPORTS
    }
    return folder, files


def documents_of(world: World, mount: Mount, files: Mapping[str, DriveItem]) -> dict[str, Any]:
    """(status, error reason, pages) of the document of each file; None without a document."""
    rows = world.worker_query(
        world.acme,
        "SELECT i.file_id, d.status, d.error_reason, d.page_count FROM drive_items i"
        " LEFT JOIN documents d ON d.drive_item_id = i.id"
        " WHERE i.mount_id = %s AND i.kind = 'file'",
        mount.id,
    )
    found = {r["file_id"]: (r["status"], r["error_reason"], r["page_count"]) for r in rows}
    assert len(found) == len(files)
    return {name: found[item.id] for name, item in files.items()}


def passages_of(
    world: World, mount: Mount, files: Mapping[str, DriveItem]
) -> dict[str, list[dict[str, Any]]]:
    rows = world.worker_query(
        world.acme,
        "SELECT i.file_id, c.id, c.text, c.heading_path, c.page_start, c.page_end,"
        " c.location_kind, c.embedding_model FROM chunks c"
        " JOIN documents d ON d.id = c.document_id JOIN drive_items i ON i.id = d.drive_item_id"
        " WHERE i.mount_id = %s ORDER BY i.file_id, c.ordinal",
        mount.id,
    )
    return {
        name: [row for row in rows if row["file_id"] == item.id] for name, item in files.items()
    }


def holding(passages: Sequence[Mapping[str, Any]], text: str) -> Mapping[str, Any]:
    """The first passage that holds `text`."""
    found = [passage for passage in passages if text in passage["text"]]
    assert found, (text, [passage["text"] for passage in passages])
    return found[0]


def check_table(
    passages: Sequence[Mapping[str, Any]], header: Sequence[object], rows: Sequence[Sequence[Any]]
) -> list[Mapping[str, Any]]:
    """Every row is whole, in a passage where the header comes before it; returns those passages."""
    first = table_line([str(cell) for cell in header])
    found = []
    for row in rows:
        line = table_line([str(cell) for cell in row])
        passage = holding(passages, line)
        lines = passage["text"].splitlines()
        assert first in lines and lines.index(first) < lines.index(line), passage["text"]
        found.append(passage)
    return found


def check_exports(found: Passages) -> None:
    """AC-33 on the stored passages: the rows of the tables keep their header, both sheets and
    the three slides are there, every passage has its address, no annotation is indexed."""
    # The document: no page; the address is the titles.
    badges = found[corpus.BADGES_DOCX]
    for passage in badges:
        assert passage["location_kind"] == "none" and passage["page_start"] is None, passage
        assert passage["heading_path"], passage
    for passage in check_table(badges, corpus.BADGES_HEADER, corpus.BADGES_ROWS):
        assert passage["heading_path"][-1] == "Délais de remise", passage
    lost = holding(badges, "Un badge perdu est signalé à l'accueil")
    assert lost["heading_path"][-1] == "Perte d'un badge", lost
    assert corpus.SUGGESTED_DELETION in " ".join(passage["text"] for passage in badges)

    # The presentation: the slide, and its title.
    slides = found[corpus.SLIDES_PPTX]
    assert {passage["location_kind"] for passage in slides} == {"slide"}
    for number, (title, bullets) in enumerate(corpus.SLIDES, 1):
        for bullet in bullets:
            passage = holding(slides, bullet)
            assert passage["page_start"] == passage["page_end"] == number, passage
            assert title in passage["heading_path"], passage

    # The spreadsheet: both sheets. Two small ones may share a passage (« sheets 1 to 2 »: the
    # chunker of spec 004 groups the blocks of a section), each table still under its header.
    tariffs = found[corpus.TARIFFS_XLSX]
    assert {passage["location_kind"] for passage in tariffs} == {"sheet"}
    for number, table in enumerate((corpus.TARIFFS, corpus.DISCOUNTS), 1):
        for passage in check_table(tariffs, table[0], table[1:]):
            assert passage["page_start"] <= number <= passage["page_end"] <= 2, passage

    everything = "\n".join(passage["text"] for passages in found.values() for passage in passages)
    assert [text for text in ANNOTATIONS if text in everything] == []


def test_exported_natives_are_indexed_with_structure(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-33 (FR-32): the fictitious exports served by the fake Drive, read by the real Docling,
    OCR and bge-m3: each file is « indexed »; the rows of the tables keep their header; both sheets
    are there; every passage has its address, in the search too. Nothing tries to reach the
    network, and each file was asked for once, in its OOXML format."""
    world = drive_world
    settings = models_settings()
    folder, files = add_exports(fake_drive, world.carole.email)
    scan = fake_drive.add_file(
        "Contrat scanné.pdf",
        parent=folder.id,
        content=(base_corpus.CORPUS_DIR / base_corpus.SCANNED_PDF).read_bytes(),
    )
    everything = {**files, base_corpus.SCANNED_PDF: scan}
    world.connect_drive(world.carole)
    mount = world.mount(world.contrats, folder, world.carole)

    with embedding_service(load_bge_m3(settings)) as service:
        with docling_worker(world, service) as session:
            session.until_idle()
            child = session.worker.reader_process
            assert child is not None
            assert (child.blocked_connections, len(child.spawned_pids)) == (0, 1)

        assert documents_of(world, mount, everything) == {
            corpus.BADGES_DOCX: ("indexed", None, None),
            corpus.SLIDES_PPTX: ("indexed", None, len(corpus.SLIDES)),
            corpus.TARIFFS_XLSX: ("indexed", None, len(corpus.TARIFF_SHEETS)),
            base_corpus.SCANNED_PDF: ("indexed", None, 1),
        }
        found = passages_of(world, mount, everything)
        check_exports({name: found[name] for name in files})
        assert holding(found[base_corpus.SCANNED_PDF], base_corpus.SCAN_REFERENCE)
        stored = {str(p["id"]): p for passages in found.values() for p in passages}
        assert {p["embedding_model"] for p in stored.values()} == {expected_model_id(settings)}

        # The same addresses reach the person, with the path of the file in the folder.
        carole = world.client_as(
            world.carole, world.acme, settings=service, embedder=api_embedder(service)
        )
        hits = search(carole, world.contrats, "Quel est le délai pour un badge perdu ?", limit=20)
        assert {hit["document_name"] for hit in hits} == {item.name for item in everything.values()}
        for hit in hits:
            passage = stored[hit["chunk_id"]]
            assert hit["address"] == {
                key: passage[key]
                for key in ("location_kind", "page_start", "page_end", "heading_path")
            }
            assert hit["drive_path"] == [FOLDER]

    asked = [
        (r.file_id, r.params.get("mimeType"))
        for r in fake_drive.requests
        if r.operation in ("files.export", "files.media")
    ]
    exports = [(files[name].id, export) for name, _, export in EXPORTS]
    assert sorted(asked, key=str) == sorted([*exports, (scan.id, None)], key=str)
