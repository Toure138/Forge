"""The backfill of the search terms by the worker (spec 007, T017, T018; plan P9, « Rattrapage »;
FR-18, FR-19, FR-20; AC-18, AC-19).

The passages written before migration 0008 have no terms. A test builds them as they are after
the upgrade of a real installation: the world is indexed at `head`, the database goes down to
0007 (the column of the terms disappears; identifiers, texts and vectors stay, the columns of
0007), then up again: every passage is without terms and `search_backfill` holds the count of
each organization, as the migration computed it.

The real worker then backfills them, batch by batch, when it has no content to index and no Drive
folder to synchronize: it reads no original, asks Google nothing, computes no vector (the
embedding service may be stopped) and changes no identifier nor vector. The operator follows it
with `python -m app.ingestion.search_backfill status` (identifiers and counters only).
"""

import asyncio
import hashlib
import logging
import shutil
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.aio import selector_loop_factory
from app.ingestion import search_backfill
from tests.api.test_conversation_persistence import answered, open_citation
from tests.api.test_rag_agent import CLAUDE, rag_run
from tests.conftest import create_test_worker_engine, database_url_from_env, settings_for_tests
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle, worker_session
from tests.ingestion.test_drive_content import private_folder
from tests.ingestion.test_drive_sync import carole_mounts
from tests.ingestion.test_worker import Script, status_of

BATCH_OF_TWO = {"search_backfill_batch_size": 2}


def back_from_0007(migrated_db: AlembicConfig) -> None:
    """The database down to 0007 and up again: every passage loses its terms, as a passage
    written before 0008; the upgrade counts them per organization."""
    try:
        alembic_command.downgrade(migrated_db, "0007")
    finally:
        alembic_command.upgrade(migrated_db, "head")


def passages(world: World, org: uuid.UUID) -> list[dict[str, Any]]:
    """The passages of `org`, as the worker reads them: identifier, vector, terms, and whether
    the terms are those the SQL function gives for the document's current name, headings, text."""
    return world.worker_query(
        org,
        "SELECT c.id, c.document_id, c.embedding::text AS embedding,"
        " c.search_vector IS NULL AS pending,"
        " c.search_vector = app_search_vector(d.name, c.heading_path, c.text) AS current"
        " FROM chunks c JOIN documents d ON d.organization_id = c.organization_id"
        " AND d.id = c.document_id WHERE c.organization_id = %s ORDER BY c.id",
        org,
    )


def state(world: World, org: uuid.UUID) -> list[tuple[int, datetime | None]]:
    rows = world.worker_query(
        org,
        "SELECT remaining, completed_at FROM search_backfill WHERE organization_id = %s",
        org,
    )
    return [(row["remaining"], row["completed_at"]) for row in rows]


def found_by(world: World, org: uuid.UUID, question: str) -> int:
    """How many passages of `org` the words of `question` find (as the API, `forge_app`)."""
    rows = world.query(
        org,
        "SELECT count(*) AS n FROM chunks"
        " WHERE organization_id = %s AND search_vector @@ app_search_query(%s)",
        org,
        question,
    )
    return int(rows[0]["n"])


def identity(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [(row["id"], row["document_id"], row["embedding"]) for row in rows]


# --- T017: the backfill by the worker ---------------------------------------------------------


def test_backfill_after_upgrade_reads_nothing_and_keeps_ids(
    drive_world: World,
    fake_drive: FakeDrive,
    migrated_db: AlembicConfig,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-18 (FR-18): an uploaded document and a Drive document of Acme, a document of Globex,
    indexed before 0008, and a citation of Carole. After the upgrade, with the originals removed
    from the store and the embedding service stopped, the worker gives every passage its terms
    (the document's name included): the words find them; nothing was read, Google was asked
    nothing, no identifier nor vector changed; the earlier citation still opens. The log of the
    backfill holds identifiers and counters only."""
    world = drive_world
    script = Script(world)
    uploaded = script.add(
        simple_document("Le préavis ZORGLUB-77 est de trois mois."), name="Contrat Quetzal.pdf"
    )
    content = files.pdf(1)
    private_folder(world, fake_drive, {"Rapport KRAKATOA.pdf": content})
    script.answers[hashlib.sha256(content).hexdigest()] = simple_document("Note TLALOC-12.")
    carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=script.reader())
    assert status_of(world, uploaded) == ("indexed", None)
    assert len(passages(world, world.acme)) == 2
    world.indexed_document(world.ventes, ["Tarif GLOBEXIEN-5 fictif."], name="Tarifs.pdf")

    acme_before, globex_before = passages(world, world.acme), passages(world, world.globex)
    cited = next(row for row in acme_before if row["document_id"] == uploaded)
    models = FakeModels(by_model={CLAUDE: [f"Trois mois [{cited['id'].hex[:8]}]."]})
    carole = world.client_as(world.carole, world.acme, models=models)
    thread_id, message_id, citations = answered(rag_run(carole, [world.contrats]))
    assert [c["chunk_id"] for c in citations] == [str(cited["id"])]

    back_from_0007(migrated_db)

    assert all(row["pending"] for row in passages(world, world.acme))
    assert state(world, world.acme) == [(2, None)]
    assert state(world, world.globex) == [(1, None)]
    assert found_by(world, world.acme, "ZORGLUB-77") == 0
    shutil.rmtree(world.store.root)
    fake_drive.clear_requests()
    world.clock.advance(hours=1)
    reader = FakeReader({})

    caplog.set_level(logging.DEBUG)
    with worker_session(
        world, reader=reader, embedder=FakeEmbedder(available=False), settings=BATCH_OF_TWO
    ) as session:
        assert session.until_idle() == 2  # one batch per organization
        assert session.process_one() is False

    acme_after, globex_after = passages(world, world.acme), passages(world, world.globex)
    assert identity(acme_after) == identity(acme_before)
    assert identity(globex_after) == identity(globex_before)
    assert all(row["current"] for row in acme_after + globex_after)
    assert state(world, world.acme) == [(0, world.now)]
    assert state(world, world.globex) == [(0, world.now)]
    for words in ("ZORGLUB-77", "Quetzal", "KRAKATOA", "TLALOC-12"):
        assert found_by(world, world.acme, words) == 1, words
    assert found_by(world, world.globex, "GLOBEXIEN-5") == 1
    assert (reader.calls, fake_drive.requests) == ([], [])

    opened = open_citation(carole, thread_id, message_id, 1)
    assert opened.status_code == 200, opened.text
    text = "Le préavis ZORGLUB-77 est de trois mois."
    assert opened.json() == {
        "status": "available",
        "citation": citations[0] | {"text": text},
        "preview": {"status": "unavailable", "label": "page", "page": 1, "image": None},
    }

    logged = "\n".join(r.getMessage() for r in caplog.records if r.name == "forge.ingestion")
    assert (
        f"search_terms_batch organization_id={world.acme} duration_ms=0 chunks=2 remaining=0"
        in logged
    )
    assert f"search_terms_done organization_id={world.globex}" in logged
    everything = "\n".join(r.getMessage() for r in caplog.records).lower()
    for secret in ("zorglub", "quetzal", "krakatoa", "tlaloc", "globexien", "préavis", "tarif"):
        assert secret not in everything, secret


def test_search_works_during_backfill(kb_world: World, migrated_db: AlembicConfig) -> None:
    """AC-19 (FR-19): batches of 2; between two batches, a search answers, and a passage not yet
    backfilled is found by the sense."""
    world = kb_world
    texts = [f"Clause {name} du contrat fictif." for name in ("alpha", "beta", "gamma", "delta")]
    document = world.indexed_document(world.contrats, texts, name="Contrat.pdf")
    back_from_0007(migrated_db)
    eve = world.client_as(world.eve, world.acme)

    with worker_session(world, reader=FakeReader({}), settings=BATCH_OF_TWO) as session:
        assert session.process_one() is True
        rows = passages(world, world.acme)
        assert [row["pending"] for row in rows] == [False, False, True, True]
        assert state(world, world.acme) == [(2, None)]
        pending = rows[2]["id"]
        text = texts[document.chunks.index(pending)]

        response = eve.post(
            "/api/knowledge-bases/search",
            json={"query": text, "knowledge_base_ids": [str(world.contrats.id)]},
        )

        assert response.status_code == 200, response.text
        hits = {hit["chunk_id"]: hit["text"] for hit in response.json()["hits"]}
        assert hits[str(pending)] == text
        assert hits.keys() == {str(c) for c in document.chunks}

        assert session.until_idle() == 1
    assert state(world, world.acme) == [(0, world.now)]


def test_interrupted_backfill_resumes_without_duplicates(
    kb_world: World, migrated_db: AlembicConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-19 (FR-19): the worker stops in the middle of a batch (nothing of it is kept), then is
    started again, twice: the backfill ends with every passage once, with its terms, none
    missing nor doubled, and its end dated by the injected clock; an upload waiting meanwhile is
    indexed before the next batch."""
    world = kb_world
    texts = [f"Article {n} du reglement fictif." for n in range(5)]
    legacy = world.indexed_document(world.contrats, texts, name="Reglement.pdf")
    back_from_0007(migrated_db)
    real_recount = search_backfill._recount
    interrupted: list[bool] = []

    async def stopped(*args: Any, **kwargs: Any) -> int:
        if not interrupted:
            interrupted.append(True)
            raise RuntimeError("worker stopped in the middle of a batch")
        return await real_recount(*args, **kwargs)

    with worker_session(world, reader=FakeReader({}), settings=BATCH_OF_TWO) as session:
        assert session.process_one() is True
        monkeypatch.setattr(search_backfill, "_recount", stopped)
        with pytest.raises(RuntimeError, match="middle of a batch"):
            session.process_one()
    assert [row["pending"] for row in passages(world, world.acme)].count(True) == 3
    assert state(world, world.acme) == [(3, None)]

    script = Script(world)
    upload = script.add(simple_document("Avenant ORNITHORYNQUE-3."), name="Avenant.pdf")
    world.clock.advance(hours=2)
    with worker_session(world, reader=script.reader(), settings=BATCH_OF_TWO) as session:
        assert session.process_one() is True  # the upload first
        assert status_of(world, upload) == ("indexed", None)
        assert state(world, world.acme) == [(3, None)]
        assert session.until_idle() == 2
    with worker_session(world, reader=FakeReader({}), settings=BATCH_OF_TWO) as session:
        assert session.process_one() is False

    rows = passages(world, world.acme)
    legacy_rows = [row for row in rows if row["document_id"] == legacy.id]
    assert sorted(row["id"] for row in legacy_rows) == sorted(legacy.chunks)
    assert len(rows) == len({row["id"] for row in rows}) == len(texts) + 1
    assert all(row["current"] for row in rows)
    assert state(world, world.acme) == [(0, world.now)]
    assert found_by(world, world.acme, "reglement") == len(texts)


def test_concurrent_batches_record_zero_after_the_last_passages(
    kb_world: World, migrated_db: AlembicConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two workers fill disjoint batches and the last one records a completed backfill."""
    world = kb_world
    texts = [f"Article {n} du reglement fictif." for n in range(4)]
    world.indexed_document(world.contrats, texts)
    back_from_0007(migrated_db)
    real_fill = search_backfill._fill

    async def run_two_batches() -> list[search_backfill.Batch]:
        engine = create_test_worker_engine()
        both_filled = asyncio.Barrier(2)

        async def fill_together(
            connection: AsyncConnection, organization_id: uuid.UUID, batch_size: int
        ) -> int:
            filled = await real_fill(connection, organization_id, batch_size)
            await both_filled.wait()
            return filled

        monkeypatch.setattr(search_backfill, "_fill", fill_together)
        try:
            async with asyncio.timeout(10):
                return await asyncio.gather(
                    search_backfill.run_batch(engine, world.acme, batch_size=2, clock=world.clock),
                    search_backfill.run_batch(engine, world.acme, batch_size=2, clock=world.clock),
                )
        finally:
            await engine.dispose()

    batches = asyncio.run(run_two_batches(), loop_factory=selector_loop_factory)
    assert sorted(batch.backfilled for batch in batches) == [2, 2]
    assert sorted(batch.remaining for batch in batches) == [0, 2]
    assert state(world, world.acme) == [(0, world.now)]


# --- T018: the operator's status command --------------------------------------------------------


def status_lines(capsys: pytest.CaptureFixture[str], settings: Any) -> list[str]:
    assert search_backfill.main(["status"], settings=settings) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    return captured.out.splitlines()


def test_operator_status_counts_without_names(
    kb_world: World, migrated_db: AlembicConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    """AC-19, FR-20: `python -m app.ingestion.search_backfill status`, as `forge_worker` (the
    API's role may not read the state): one line per organization (identifier, passages left,
    end date or « en cours »), then the total, down to zero; never a name nor a text; exit
    code 0."""
    world = kb_world
    world.indexed_document(
        world.contrats, ["Texte TEMOIN-ALPHA.", "Texte TEMOIN-BETA."], name="Nom SECRET.pdf"
    )
    world.indexed_document(world.ventes, ["Texte TEMOIN-GAMMA."], name="Tarif SECRET.pdf")
    back_from_0007(migrated_db)
    settings = settings_for_tests(
        database_worker_url=database_url_from_env("TEST_DATABASE_WORKER_URL")
    )
    first, second = sorted([(world.acme, 2), (world.globex, 1)], key=lambda pair: str(pair[0]))

    before = status_lines(capsys, settings)

    assert before == [
        f"{first[0]}  restants : {first[1]}  en cours",
        f"{second[0]}  restants : {second[1]}  en cours",
        "Total restant : 3",
    ]

    world.clock.advance(hours=1)
    run_worker_until_idle(world, reader=FakeReader({}))
    after = status_lines(capsys, settings)

    done = world.now.astimezone(UTC).isoformat(timespec="seconds")
    assert after == [
        f"{first[0]}  restants : 0  terminé le {done}",
        f"{second[0]}  restants : 0  terminé le {done}",
        "Total restant : 0",
    ]
    output = "\n".join(before + after)
    for secret in ("SECRET", "TEMOIN", "Texte", "Acme", "Globex", "Contrats", "Ventes"):
        assert secret not in output, secret


def test_operator_status_needs_the_worker_url(capsys: pytest.CaptureFixture[str]) -> None:
    """The command runs as `forge_worker` only: without `DATABASE_WORKER_URL`, an explicit
    message and exit code 1 (never the API's role, which may not read the state)."""
    assert search_backfill.main(["status"], settings=settings_for_tests()) == 1
    assert "DATABASE_WORKER_URL" in capsys.readouterr().err
