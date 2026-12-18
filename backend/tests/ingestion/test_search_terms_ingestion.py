"""The search terms written by the worker (spec 007, T009; plan P7, P8; FR-5, FR-18, FR-21).

The real worker, the fake reader, the fake embedder and, for Drive, the fake Drive. The terms of
a passage are written in the same row and the same all-or-nothing transaction as its text and
its vector (`jobs.write_result`), computed by `app_search_vector(document name, headings, text)`
only; a Drive renaming rewrites them in the renaming's transaction, without reading the file
again nor computing any vector.
"""

import hashlib
import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.ingestion import jobs
from app.ingestion.reader import Block, ParsedDocument
from tests.corpus.drive import generate_corpus as corpus
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import DOCUMENT, DOCX, FakeDrive
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_drive_content import cleaned, private_folder
from tests.ingestion.test_drive_sync import carole_mounts, due_tomorrow, read_contents
from tests.ingestion.test_worker import Script, status_of


def passages(world: World, document: uuid.UUID | None = None) -> list[dict[str, Any]]:
    """Acme's passages (of `document`), with their terms and the terms the SQL function gives for
    their document's CURRENT name, headings and text; read by the worker."""
    return world.worker_query(
        world.acme,
        "SELECT c.id, c.text, c.heading_path, c.embedding::text AS embedding,"
        " tsvector_to_array(c.search_vector) AS terms,"
        " c.search_vector = app_search_vector(d.name, c.heading_path, c.text) AS current"
        " FROM chunks c JOIN documents d ON d.organization_id = c.organization_id"
        " AND d.id = c.document_id"
        " WHERE c.organization_id = %s AND (%s::uuid IS NULL OR c.document_id = %s)"
        " ORDER BY c.document_id, c.ordinal",
        world.acme,
        document,
        document,
    )


def found_by(world: World, question: str) -> int:
    """How many of Acme's passages the words of `question` find (as the API, `forge_app`)."""
    rows = world.query(
        world.acme,
        "SELECT count(*) AS n FROM chunks"
        " WHERE organization_id = %s AND search_vector @@ app_search_query(%s)",
        world.acme,
        question,
    )
    return int(rows[0]["n"])


def test_written_passages_carry_their_terms(kb_world: World) -> None:
    """FR-5, FR-21, P8: an uploaded document indexed by the real worker: every passage carries
    its terms, those of its document's name (without extension) and its headings included, as
    the SQL function gives them; the words of each find it."""
    world = kb_world
    script = Script(world)
    parsed = ParsedDocument(
        blocks=(
            Block(kind="heading", text="Objectifs", page=1, level=1),
            Block(kind="paragraph", text="Le préavis de résiliation est de trois mois.", page=1),
            Block(kind="heading", text="Annexe", page=2, level=1),
            Block(kind="paragraph", text="La grille tarifaire est jointe.", page=2),
        ),
        page_count=2,
        location_kind="page",
    )
    document = script.add(parsed, name="Projet Phare CTR-2024-118.pdf")

    assert run_worker_until_idle(world, reader=script.reader()) == 1

    assert status_of(world, document) == ("indexed", None)
    rows = passages(world, document)
    assert len(rows) >= 1
    for row in rows:
        assert row["current"] is True
        assert {"phare", "ctr-2024-118", "ctr", "2024", "118"} <= set(row["terms"])
        assert "pdf" not in row["terms"]
    assert any({"objectif", "preav"} <= set(row["terms"]) for row in rows)
    assert found_by(world, "Quels sont les objectifs du projet Phare ?") == len(rows)
    assert found_by(world, "ctr-2024-118") == len(rows)


@pytest.mark.parametrize("failure", ["interrupted_write", "deleted_meanwhile"])
def test_failed_write_leaves_no_search_terms(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """AC-20 (FR-21, FR-29 of 004): the write fails after the vectors were computed (interrupted
    after part of the passages, or the document deleted meanwhile): no passage, hence no term,
    is left; the words of the document find nothing."""
    world = kb_world
    script = Script(world)
    document = script.add(simple_document("Clause ZORGLUB-77 du contrat fictif."))
    real_insert, real_write = jobs._insert_chunks, jobs.write_result

    async def interrupted(connection: Any, rows: Sequence[Any]) -> None:
        await real_insert(connection, rows)
        raise RuntimeError("interrupted write")

    async def deleted_first(engine: Any, job: jobs.ClaimedJob, *args: Any, **kwargs: Any) -> Any:
        world.execute(
            world.acme,
            "DELETE FROM documents WHERE organization_id = %s AND id = %s",
            world.acme,
            document,
        )
        return await real_write(engine, job, *args, **kwargs)

    if failure == "interrupted_write":
        monkeypatch.setattr(jobs, "_insert_chunks", interrupted)
    else:
        monkeypatch.setattr(jobs, "write_result", deleted_first)

    run_worker_until_idle(world, reader=script.reader(), max_jobs=1)

    assert passages(world) == []
    assert found_by(world, "ZORGLUB-77") == 0
    expected = ("processing", None) if failure == "interrupted_write" else None
    assert status_of(world, document) == expected


def test_renamed_drive_document_terms_follow(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-5, FR-21, P8: a Drive file renamed: at the next synchronization, its passages carry the
    terms of the new name and no longer those of the old one, in the renaming's transaction;
    nothing is read again, no vector computed, no passage replaced."""
    world = drive_world
    content = files.pdf(1)
    (item,) = private_folder(world, fake_drive, {"Rapport ZORGLUB.pdf": content})
    carole_mounts(world, world.drive.private_folder)
    reader = FakeReader({hashlib.sha256(content).hexdigest(): simple_document("Texte fictif.")})
    run_worker_until_idle(world, reader=reader)
    before = passages(world)
    assert len(before) == 1 and "zorglub" in before[0]["terms"]

    fake_drive.rename(item.id, "Rapport KRAKATOA.pdf")
    due_tomorrow(world)
    fake_drive.clear_requests()
    renaming = FakeReader({})
    run_worker_until_idle(world, reader=renaming)

    after = passages(world)
    assert [(r["id"], r["text"], r["embedding"]) for r in after] == [
        (r["id"], r["text"], r["embedding"]) for r in before
    ]
    assert after[0]["current"] is True
    assert "krakatoa" in after[0]["terms"] and "zorglub" not in after[0]["terms"]
    assert (read_contents(fake_drive), renaming.calls) == ([], [])
    assert found_by(world, "ZORGLUB") == 0
    assert found_by(world, "krakatoa") == 1


def test_drive_comment_word_finds_nothing(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-6 (FR-5, FR-34 of 006): a word found only in a comment of a Drive document is in no
    passage's terms: the reader is given the export without its comments, and the terms come
    from the stored name, headings and text only."""
    world, package = drive_world, corpus.read(corpus.BADGES_DOCX)
    fake_drive.add_file(
        "Procédure badges",
        parent=world.drive.private_folder.id,
        mime_type=DOCUMENT,
        exports={DOCX: package},
    )
    carole_mounts(world, world.drive.private_folder)
    body = simple_document("Les badges sont remis à l'accueil.")
    run_worker_until_idle(world, reader=FakeReader({cleaned(package): body}))

    assert corpus.DOCX_COMMENT.startswith("COMMENTAIRE-DRIVE-FICTIF")
    assert len(passages(world)) == 1
    assert found_by(world, "badges") == 1
    assert found_by(world, "COMMENTAIRE-DRIVE-FICTIF") == 0
    assert found_by(world, "commentaire juridique") == 0
