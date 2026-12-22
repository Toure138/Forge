"""The search terms written by the worker (spec 007, T009; plan P7, P8; FR-5, FR-18, FR-21).

The real worker, the fake reader, the fake embedder and, for Drive, the fake Drive. The terms of
a passage are written in the same row and the same all-or-nothing transaction as its text and
its vector (`jobs.write_result`), computed by `app_search_vector(document name, headings, text)`
only; a Drive renaming rewrites them in the renaming's transaction, without reading the file
again nor computing any vector.
"""

import asyncio
import hashlib
import threading
import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.db.context import request_transaction
from app.ingestion import jobs
from app.ingestion.reader import Block, ParsedDocument
from app.services import search
from tests.conftest import create_test_engine
from tests.corpus.drive import generate_corpus as corpus
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import DOCUMENT, DOCX, FakeDrive
from tests.fakes.reader import FakeReader, blocked, simple_document
from tests.ingestion.conftest import run_worker_until_idle, wait_until, worker_in_background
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


def found_by_words(world: World, question: str) -> set[str]:
    """The passages of « Contrats » that the words of `question` find for Eve (Drive connected),
    by the hybrid search itself (`word_rank`), before any live check."""

    async def run() -> set[str]:
        engine = create_test_engine(poolclass=NullPool)
        try:
            async with request_transaction(engine) as db:
                await db.set_user(world.eve.id, world.eve.email)
                await db.set_organization(world.acme)
                found = await search.search(
                    db,
                    world.eve.id,
                    [world.contrats.id],
                    world.embedder.embed_query(question),
                    world.embedder.model_id,
                    20,
                    query_text=question,
                    drive=search.DriveReader(world.eve.email),
                )
                return {p.text for p in found if p.word_rank is not None}
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=selector_loop_factory) as runner:
        return runner.run(run())


def test_drive_replacement_switches_both_channels_at_once(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-20, FR-21: a Drive document changes; while its new version is read (the fake reader
    blocked), a word of the old version only finds the old passages, a word of the new version
    finds nothing; once written, the reverse. Never a mixture: the terms are replaced with the
    passages, in the all-or-nothing write."""
    world = drive_world
    old, new = files.pdf(1), files.pdf(2)
    (item,) = private_folder(world, fake_drive, {"a.pdf": old})
    fake_drive.share(item.id, user=world.eve.email)
    carole_mounts(world, world.drive.private_folder)
    old_texts = ["Clause ancienne ARCHAIQUE-11.", "Second alinea ARCHAIQUE-11."]
    new_texts = ["Clause revisee MODERNE-22.", "Autre alinea MODERNE-22.", "Fin MODERNE-22."]
    run_worker_until_idle(
        world, reader=FakeReader({hashlib.sha256(old).hexdigest(): document_of(old_texts)})
    )

    def states() -> tuple[frozenset[str], frozenset[str]]:
        # One search, one snapshot: two searches could see either side of the replacement.
        found = found_by_words(world, "ARCHAIQUE-11 MODERNE-22")
        return (
            frozenset(t for t in found if "ARCHAIQUE-11" in t),
            frozenset(t for t in found if "MODERNE-22" in t),
        )

    initial = states()
    assert initial[0] and not initial[1]
    fake_drive.set_content(item.id, new)
    due_tomorrow(world)
    release = threading.Event()
    reader = FakeReader({hashlib.sha256(new).hexdigest(): blocked(release, document_of(new_texts))})
    seen = []
    with worker_in_background(world, reader=reader):
        wait_until(lambda: len(reader.calls) == 1)
        seen.append(states())
        release.set()
        wait_until(lambda: seen.append(states()) or seen[-1] != seen[0])

    assert seen[0] == initial
    assert not seen[-1][0] and seen[-1][1]
    assert all("MODERNE-22" in text for text in seen[-1][1])
    assert "".join(seen[-1][1]).count("MODERNE-22") == len(new_texts)
    assert set(seen) == {seen[0], seen[-1]}


def document_of(texts: Sequence[str]) -> ParsedDocument:
    return ParsedDocument(
        blocks=tuple(
            Block(kind="paragraph", text=text, page=page) for page, text in enumerate(texts, 1)
        ),
        page_count=len(texts),
        location_kind="page",
    )


def test_exact_words_do_not_depend_on_the_embedding_input_policy(kb_world: World) -> None:
    """Spec 011, T006 (AC-1, AC-3): the same document indexed under `raw-v1` and under
    `context-v1` gets the same text and the same exact words; only its vector changes."""
    world = kb_world
    parsed = ParsedDocument(
        blocks=(
            Block(kind="heading", text="Résiliation", page=1, level=1),
            Block(kind="paragraph", text="Le préavis CTR-2024-118 est de trois mois.", page=1),
        ),
        page_count=1,
        location_kind="page",
    )
    script = Script(world)
    raw = script.add(parsed, name="Contrat Nord.pdf", kb=world.contrats)
    run_worker_until_idle(world, reader=script.reader())
    contextual = script.add(parsed, name="Contrat Nord.pdf", kb=world.rh)
    run_worker_until_idle(
        world, reader=script.reader(), settings={"embedding_input_policy": "context-v1"}
    )

    [before] = passages(world, raw)
    [after] = passages(world, contextual)
    assert after["text"] == before["text"]
    assert after["heading_path"] == before["heading_path"]
    assert after["terms"] == before["terms"] and after["current"] and before["current"]
    assert after["embedding"] != before["embedding"]
