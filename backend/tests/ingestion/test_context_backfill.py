"""The context refresh of the vectors (spec 011, T008 to T010; AC-3, AC-5, AC-6, AC-8).

The real worker on `forge_test` as forge_worker, the fake embedder, the operator's command
(`python -m app.ingestion.context_refresh`). A refresh recomputes the vectors of an indexed
document from its stored passages and changes nothing else: identifiers, texts, source marks and
search terms stay those of the citations. Any failure keeps the last index.
"""

import hashlib
import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.ingestion import context_refresh
from app.ingestion.embedder import EmbeddingUnavailable
from app.ingestion.reader import Block as ParsedBlock
from app.ingestion.reader import ParsedDocument
from tests.api.test_drive_mounts import set_base_role
from tests.conftest import database_url_from_env, settings_for_tests
from tests.factories import Block, IndexedDocument, World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_drive_content import private_folder
from tests.ingestion.test_drive_suspension import RETENTION, eve_mounts_her_notes
from tests.ingestion.test_drive_sync import carole_mounts, due_tomorrow, read_contents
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


def test_operator_path_to_the_context_and_back(
    kb_world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """T019 (AC-6, AC-8): the path of the README, there and back: `enqueue`, the worker, `status`
    down to zero; then `raw-v1` again by the same commands. The identifiers, the texts and the
    source marks never move, and the first vectors come back."""
    world = kb_world
    document = contract(world, "Bail Nord.pdf", "Le préavis CTR-2024-118 est de trois mois.")
    contract(world, "Bail Sud.pdf", "Le loyer est payable d'avance.")
    first = passages(world, document.id)
    org = str(world.acme)
    seen = {}
    for policy in ("context-v1", "raw-v1"):
        queued = run_command(capsys, world, "enqueue", "--organization", org, policy=policy)
        assert queued[0] == "Reprises mises en file : 2"
        settings = {"embedding_input_policy": policy}
        run_worker_until_idle(world, reader=FakeReader({}), settings=settings)
        left = counters(run_command(capsys, world, "status", "--organization", org, policy=policy))
        assert left[f"Documents indexés en {policy}"] == 2
        assert {left[f"Reprises {state}"] for state in ("à faire", "en file", "en cours")} == {0}
        seen[policy] = passages(world, document.id)
    for rows in seen.values():
        assert [(r["id"], r["text"], r["heading_path"]) for r in rows] == [
            (r["id"], r["text"], r["heading_path"]) for r in first
        ]
    assert seen["context-v1"][0]["embedding"] != first[0]["embedding"]
    assert seen["raw-v1"][0]["embedding"] == first[0]["embedding"]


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


def test_drive_renaming_marks_the_context_and_the_refresh_takes_the_new_name(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """T011 (AC-4): a Drive file indexed with its context, then renamed: the synchronization
    marks it to refresh (its terms already follow); the refresh computes its vectors with the new
    name from the stored passages, without reading the file again."""
    world = drive_world
    content = files.pdf(7)
    (item,) = private_folder(world, fake_drive, {"Rapport ZORGLUB.pdf": content})
    carole_mounts(world, world.drive.private_folder)
    reader = FakeReader({hashlib.sha256(content).hexdigest(): simple_document("Texte fictif.")})
    run_worker_until_idle(world, reader=reader, settings=CONTEXT)
    [document] = [row["id"] for row in world.worker_query(world.acme, "SELECT id FROM documents")]
    before = passages(world, document)
    assert document_state(world, document) == ("context-v1", False)

    fake_drive.rename(item.id, "Rapport KRAKATOA.pdf")
    due_tomorrow(world)
    run_worker_until_idle(world, reader=FakeReader({}), settings=CONTEXT)
    assert document_state(world, document) == ("context-v1", True)

    fake_drive.clear_requests()
    queue_context(world, document)
    embedder = RecordingEmbedder()
    run_worker_until_idle(world, reader=FakeReader({}), embedder=embedder, settings=CONTEXT)

    assert embedder.inputs == ["Rapport KRAKATOA.pdf\n\nTexte fictif."]
    assert document_state(world, document) == ("context-v1", False)
    after = passages(world, document)
    assert [(r["id"], r["text"]) for r in after] == [(r["id"], r["text"]) for r in before]
    assert after[0]["current"] and "krakatoa" in after[0]["terms"]
    assert read_contents(fake_drive) == []


def test_refresh_of_a_drive_document_waits_when_its_holder_lost_the_rights(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """T011 (AC-5): the holder may no longer write to the base: the mount is suspended as in spec
    006, the refresh waits until the purge date, nothing is computed nor published."""
    world = drive_world
    mount, indexed, _ = eve_mounts_her_notes(world)
    before = passages(world, indexed.document_id)
    set_base_role(world, world.contrats, world.eve, "reader")
    world.worker_execute(
        world.acme, "DELETE FROM ingestion_jobs WHERE organization_id = %s", world.acme
    )
    queue_context(world, indexed.document_id)
    embedder = RecordingEmbedder()

    run_worker_until_idle(
        world, reader=FakeReader({}), embedder=embedder, settings=CONTEXT, max_jobs=1
    )

    row = world.mounts(world.acme)[mount.id]
    assert (row["state"], row["suspension_reason"]) == ("suspended", "holder_not_editor")
    [job] = world.worker_query(
        world.acme,
        "SELECT kind, available_at FROM ingestion_jobs WHERE document_id = %s",
        indexed.document_id,
    )
    assert (job["kind"], job["available_at"]) == ("context", world.now + RETENTION)
    assert embedder.inputs == []
    assert document_state(world, indexed.document_id) == ("raw-v1", False)
    assert passages(world, indexed.document_id) == before


def test_refresh_waits_while_google_fails(drive_world: World, fake_drive: FakeDrive) -> None:
    """Review of 2026-12-22 (P1), T022: Google does not answer when the holder's access is checked:
    the whole mount is delayed and no attempt is counted, as for a content; once Google is back,
    the refresh is done without the operator."""
    world = drive_world
    mount, indexed, _ = eve_mounts_her_notes(world)
    before = passages(world, indexed.document_id)
    world.worker_execute(
        world.acme, "DELETE FROM ingestion_jobs WHERE organization_id = %s", world.acme
    )
    queue_context(world, indexed.document_id)
    embedder = RecordingEmbedder()
    fake_drive.fail("server_error")

    def job() -> Any:
        [row] = world.worker_query(
            world.acme,
            "SELECT attempts, available_at FROM ingestion_jobs WHERE document_id = %s",
            indexed.document_id,
        )
        return row

    for failures in (1, 2, 3, 4):  # more than the attempts allowed
        run_worker_until_idle(world, reader=FakeReader({}), embedder=embedder, settings=CONTEXT)
        assert job()["attempts"] == 0
        assert job()["available_at"] > world.now
        assert world.mounts(world.acme)[mount.id]["delay_count"] == failures
        world.clock.advance(seconds=(job()["available_at"] - world.now).total_seconds())
    assert embedder.inputs == []
    assert passages(world, indexed.document_id) == before

    fake_drive.clear_faults()
    run_worker_until_idle(  # the refresh only, not the synchronization due since
        world, reader=FakeReader({}), embedder=embedder, settings=CONTEXT, max_jobs=1
    )
    assert document_state(world, indexed.document_id) == ("context-v1", False)
    assert indexed.document_id not in {document for document, _ in jobs_of(world, world.acme)}
    assert world.mounts(world.acme)[mount.id]["delay_count"] == 0


def headed(title: str, body: str) -> ParsedDocument:
    return ParsedDocument(
        blocks=(
            ParsedBlock(kind="heading", text=title, page=1, level=1),
            ParsedBlock(kind="paragraph", text=body, page=1),
        ),
        page_count=1,
        location_kind="page",
    )


def test_a_new_drive_version_promotes_the_refresh_to_a_content_job(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """T012 (AC-4, AC-6): a new version of the Drive file arrives while its context refresh
    computes: the synchronization turns the job into a content job and takes its lease back; the
    late refresh publishes nothing, and the content job indexes the new name and headings."""
    world = drive_world
    old, new = files.pdf(11), files.pdf(12)
    (item,) = private_folder(world, fake_drive, {"Note ANCIENNE.pdf": old})
    carole_mounts(world, world.drive.private_folder)
    reader = FakeReader(
        {
            hashlib.sha256(old).hexdigest(): headed("Chapitre ancien", "Texte de la note."),
            hashlib.sha256(new).hexdigest(): headed("Chapitre nouveau", "Texte de la note."),
        }
    )
    run_worker_until_idle(world, reader=reader)  # indexed with the historical input
    [document] = [row["id"] for row in world.worker_query(world.acme, "SELECT id FROM documents")]
    queue_context(world, document)

    class NewVersionDuringRefresh(RecordingEmbedder):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            if not self.inputs:
                fake_drive.rename(item.id, "Note NOUVELLE.pdf")
                fake_drive.set_content(item.id, new)
                world.execute(
                    world.acme, "UPDATE drive_mounts SET sync_requested_at = %s", world.now
                )
                assert world.sync(**CONTEXT) == 1
                [job] = world.worker_query(
                    world.acme, "SELECT kind, lease_token FROM ingestion_jobs"
                )
                assert (job["kind"], job["lease_token"]) == ("content", None)
            return super().embed_documents(texts)

    embedder = NewVersionDuringRefresh()
    run_worker_until_idle(world, reader=reader, embedder=embedder, settings=CONTEXT)

    assert embedder.inputs == [
        "Note ANCIENNE.pdf\nChapitre ancien\n\nTexte de la note.",
        "Note NOUVELLE.pdf\nChapitre nouveau\n\nTexte de la note.",
    ]
    [row] = passages(world, document)
    assert row["heading_path"] == ["Chapitre nouveau"] and row["current"]
    assert document_state(world, document) == ("context-v1", False)
    assert jobs_of(world, world.acme) == []
