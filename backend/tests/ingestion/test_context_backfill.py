"""The context refresh of the vectors (spec 011, T008 to T010; AC-3, AC-5, AC-6, AC-8).

The real worker on `forge_test` as forge_worker, the fake embedder, the operator's command
(`python -m app.ingestion.context_refresh`). A refresh recomputes the vectors of an indexed
document from its stored passages and changes nothing else: identifiers, texts, source marks and
search terms stay those of the citations. Any failure keeps the last index.
"""

import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.ingestion import context_refresh
from app.ingestion.embedder import EmbeddingUnavailable
from tests.conftest import database_url_from_env, settings_for_tests
from tests.factories import Block, IndexedDocument, World
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_search_terms_ingestion import passages

CONTEXT = {"embedding_input_policy": "context-v1"}


def command_settings(policy: str = "context-v1") -> Any:
    """The operator's settings: forge_worker, the fake embedder's model as the active one."""
    return settings_for_tests(
        database_worker_url=database_url_from_env("TEST_DATABASE_WORKER_URL"),
        embedding_model="fake-embedder",
        embedding_model_revision="1",
        embedding_input_policy=policy,
    )


def run_command(
    capsys: pytest.CaptureFixture[str], world: World, *args: str, policy: str = "context-v1"
) -> list[str]:
    code = context_refresh.main(list(args), settings=command_settings(policy), clock=world.clock)
    captured = capsys.readouterr()
    assert code == 0 and captured.err == ""
    return captured.out.splitlines()


def counters(lines: Sequence[str]) -> dict[str, int]:
    """The counter lines of the command, by label."""
    found = {}
    for line in lines:
        label, sep, value = line.rpartition(" : ")
        if sep and value.isdigit():
            found[label] = int(value)
    return found


def document_state(world: World, document: uuid.UUID) -> tuple[str, bool]:
    [row] = world.worker_query(
        world.acme,
        "SELECT embedding_input_policy, embedding_context_stale FROM documents WHERE id = %s",
        document,
    )
    return row["embedding_input_policy"], row["embedding_context_stale"]


def jobs_of(world: World, org: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    rows = world.worker_query(
        org, "SELECT document_id, kind FROM ingestion_jobs ORDER BY document_id"
    )
    return [(row["document_id"], row["kind"]) for row in rows]


def contract(world: World, name: str, body: str) -> IndexedDocument:
    return world.indexed_document(
        world.contrats,
        [Block(body, heading_path=("Résiliation",), page=1)],
        name=name,
    )


def queue_context(world: World, document: uuid.UUID) -> None:
    """A context job for `document`, as the command writes it."""
    world.worker_execute(
        world.acme,
        "INSERT INTO ingestion_jobs (id, organization_id, document_id, attempts, created_at, kind)"
        " VALUES (gen_random_uuid(), %s, %s, 0, %s, 'context')",
        world.acme,
        document,
        world.now,
    )


class RecordingEmbedder(FakeEmbedder):
    def __init__(self, fail_on: str | None = None, malformed_on: str | None = None) -> None:
        super().__init__()
        self.inputs: list[str] = []
        self.fail_on = fail_on
        self.malformed_on = malformed_on

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if self.fail_on and any(self.fail_on in text for text in texts):
            raise EmbeddingUnavailable()
        vectors = super().embed_documents(texts)
        if self.malformed_on and any(self.malformed_on in text for text in texts):
            vectors[0][0] = float("nan")
        self.inputs.extend(texts)
        return vectors


def test_command_counts_and_enqueues_one_organization(
    kb_world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """T008 (AC-5, AC-6, AC-8): counters of ONE organization, without any name; a bounded,
    replayable enqueue that keeps an existing job; the passages of another embedding model are
    left to a full ingestion; the same command goes back to `raw-v1`."""
    world = kb_world
    first = contract(world, "Bail SECRET-NORD.pdf", "Préavis TEMOIN-UN.")
    second = contract(world, "Bail SECRET-SUD.pdf", "Préavis TEMOIN-DEUX.")
    busy = contract(world, "Bail SECRET-EST.pdf", "Préavis TEMOIN-TROIS.")
    other_model = world.indexed_document(
        world.contrats, ["Préavis TEMOIN-QUATRE."], embedder=FakeEmbedder(model_id="ancien@0")
    )
    world.indexed_document(world.ventes, ["Tarif TEMOIN-CINQ."], name="Tarif SECRET.pdf")
    world.worker_execute(
        world.acme,
        "INSERT INTO ingestion_jobs (id, organization_id, document_id, attempts, created_at)"
        " VALUES (gen_random_uuid(), %s, %s, 0, %s)",
        world.acme,
        busy.id,
        world.now,
    )
    org = str(world.acme)

    before = counters(run_command(capsys, world, "status", "--organization", org))
    assert before == {
        "Documents indexés en raw-v1": 4,
        "Documents indexés en context-v1": 0,
        "Reprises à faire": 2,
        "Reprises en file": 0,
        "Reprises en cours": 0,
        "Documents à réingérer (autre modèle d'embeddings)": 1,
    }

    once = run_command(capsys, world, "enqueue", "--organization", org, "--limit", "1")
    assert once[0] == "Reprises mises en file : 1"
    twice = run_command(capsys, world, "enqueue", "--organization", org, "--limit", "5")
    assert twice[0] == "Reprises mises en file : 1"
    again = run_command(capsys, world, "enqueue", "--organization", org, "--limit", "5")
    assert again[0] == "Reprises mises en file : 0"
    queued = dict(jobs_of(world, world.acme))
    assert queued == {
        first.id: "context",
        second.id: "context",
        busy.id: "content",
    }
    assert other_model.id not in queued
    assert jobs_of(world, world.globex) == []
    assert counters(again)["Reprises en file"] == 2

    world.worker_execute(world.acme, "DELETE FROM ingestion_jobs WHERE document_id = %s", busy.id)
    embedder = RecordingEmbedder()
    run_worker_until_idle(world, reader=FakeReader({}), embedder=embedder, settings=CONTEXT)
    after = counters(run_command(capsys, world, "status", "--organization", org))
    assert after["Documents indexés en context-v1"] == 2
    assert after["Reprises à faire"] == 1  # the third contract, freed of its content job
    assert document_state(world, first.id) == ("context-v1", False)

    back = counters(run_command(capsys, world, "status", "--organization", org, policy="raw-v1"))
    assert back["Reprises à faire"] == 2  # the two contextual documents
    output = "\n".join(before.keys()) + "\n".join(once + twice + again)
    for secret in ("SECRET", "TEMOIN", "Bail", "Acme", "Contrats"):
        assert secret not in output, secret


def test_refresh_keeps_passages_citations_and_terms(kb_world: World) -> None:
    """T009 (AC-3, AC-6): the vectors are recomputed from the stored passages, with the document's
    context; identifiers, texts, source marks and search terms do not move."""
    world = kb_world
    document = contract(world, "Bail Nord.pdf", "Le préavis CTR-2024-118 est de trois mois.")
    before = passages(world, document.id)
    queue_context(world, document.id)
    embedder = RecordingEmbedder()

    assert run_worker_until_idle(world, reader=FakeReader({}), embedder=embedder, settings=CONTEXT)

    after = passages(world, document.id)
    assert embedder.inputs == [
        "Bail Nord.pdf\nRésiliation\n\nLe préavis CTR-2024-118 est de trois mois."
    ]
    assert [row["id"] for row in after] == list(document.chunks)
    for old, new in zip(before, after, strict=True):
        assert (new["id"], new["text"], new["heading_path"]) == (
            old["id"],
            old["text"],
            old["heading_path"],
        )
        assert new["terms"] == old["terms"] and new["current"]
        assert new["embedding"] != old["embedding"]
    assert document_state(world, document.id) == ("context-v1", False)
    assert jobs_of(world, world.acme) == []


def test_failures_keep_the_last_index(kb_world: World) -> None:
    """T010 (AC-3, AC-6): a refresh that fails on one of two documents publishes the other; a
    failed or invalid computation keeps the last vectors and policy; beyond the attempts the
    document is marked to refresh again, never in error; a later refresh succeeds with the same
    passages."""
    world = kb_world
    good = contract(world, "Bail Nord.pdf", "Préavis de trois mois.")
    broken = contract(world, "Bail Sud.pdf", "Préavis PANNE de deux mois.")
    invalid = contract(world, "Bail Est.pdf", "Préavis INVALIDE d'un mois.")
    originals = {doc.id: passages(world, doc.id) for doc in (good, broken, invalid)}
    for doc in (good, broken, invalid):
        queue_context(world, doc.id)

    run_worker_until_idle(
        world,
        reader=FakeReader({}),
        embedder=RecordingEmbedder(fail_on="PANNE", malformed_on="INVALIDE"),
        settings={**CONTEXT, "ingestion_max_attempts": 2},
    )

    assert document_state(world, good.id) == ("context-v1", False)
    for doc in (broken, invalid):
        assert document_state(world, doc.id) == ("raw-v1", True)
        assert passages(world, doc.id) == originals[doc.id]
        [row] = world.worker_query(world.acme, "SELECT status FROM documents WHERE id = %s", doc.id)
        assert row["status"] == "indexed"
    assert jobs_of(world, world.acme) == []

    for doc in (broken, invalid):
        queue_context(world, doc.id)
    run_worker_until_idle(
        world, reader=FakeReader({}), embedder=RecordingEmbedder(), settings=CONTEXT
    )
    for doc in (broken, invalid):
        assert document_state(world, doc.id) == ("context-v1", False)
        assert [row["id"] for row in passages(world, doc.id)] == list(doc.chunks)


def test_a_renaming_or_a_lost_lease_publishes_nothing_stale(kb_world: World) -> None:
    """T009, T010 (AC-6): a document renamed while its vectors are computed gets them again with
    its new name; a lease taken away during the computation publishes nothing."""
    world = kb_world
    renamed = contract(world, "Avant.pdf", "Préavis de trois mois.")
    taken = contract(world, "Repris.pdf", "Préavis REPRIS de deux mois.")
    original = passages(world, taken.id)
    queue_context(world, renamed.id)

    class RenameOnce(RecordingEmbedder):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            if not self.inputs:
                world.worker_execute(
                    world.acme,
                    "UPDATE documents SET name = 'Après.pdf', name_key = 'après.pdf' WHERE id = %s",
                    renamed.id,
                )
            return super().embed_documents(texts)

    embedder = RenameOnce()
    run_worker_until_idle(world, reader=FakeReader({}), embedder=embedder, settings=CONTEXT)
    assert [text.split("\n")[0] for text in embedder.inputs] == ["Avant.pdf", "Après.pdf"]
    assert document_state(world, renamed.id) == ("context-v1", False)

    queue_context(world, taken.id)

    class StealLease(RecordingEmbedder):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            world.worker_execute(
                world.acme,
                "UPDATE ingestion_jobs SET lease_token = gen_random_uuid() WHERE document_id = %s",
                taken.id,
            )
            return super().embed_documents(texts)

    run_worker_until_idle(
        world, reader=FakeReader({}), embedder=StealLease(), settings=CONTEXT, max_jobs=1
    )
    assert document_state(world, taken.id) == ("raw-v1", False)
    assert passages(world, taken.id) == original
