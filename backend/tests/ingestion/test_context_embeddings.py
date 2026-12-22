import hashlib
from collections.abc import Sequence

from app.ingestion.reader import Block, ParsedDocument
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_drive_content import private_folder
from tests.ingestion.test_drive_sync import carole_mounts
from tests.ingestion.test_search_terms_ingestion import passages
from tests.ingestion.test_worker import Script, document_row

BODY = "Le délai est de trois mois."
CONTEXT_SETTINGS = {"embedding_input_policy": "context-v1"}


class RecordingEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.inputs: list[str] = []

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.inputs.extend(texts)
        return super().embed_documents(texts)


def section(title: str) -> ParsedDocument:
    return ParsedDocument(
        blocks=(
            Block(kind="heading", text=title, page=1, level=1),
            Block(kind="paragraph", text=BODY, page=1),
        ),
        page_count=1,
        location_kind="page",
    )


def test_contextual_upload_and_drive_keep_passage_text_and_search_terms(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    world = drive_world
    script = Script(world)
    upload = script.add(section("Résiliation"), name="Contrat Nord.pdf")
    drive_pdf = files.pdf(501)
    private_folder(world, fake_drive, {"Agreement South.pdf": drive_pdf})
    script.answers[hashlib.sha256(drive_pdf).hexdigest()] = section("Renewal")
    carole_mounts(world, world.drive.private_folder)
    embedder = RecordingEmbedder()

    run_worker_until_idle(
        world, reader=script.reader(), embedder=embedder, settings=CONTEXT_SETTINGS
    )

    assert sorted(embedder.inputs) == sorted(
        [f"Contrat Nord.pdf\nRésiliation\n\n{BODY}", f"Agreement South.pdf\nRenewal\n\n{BODY}"]
    )
    rows = passages(world)
    assert len(rows) == 2
    assert all(row["current"] is True and row["text"] == BODY for row in rows)
    assert {tuple(row["heading_path"]) for row in rows} == {("Résiliation",), ("Renewal",)}
    stored = document_row(world, upload)
    assert stored is not None and stored["embedding_input_policy"] == "context-v1"


def test_content_job_rechecks_the_name_before_publishing(kb_world: World) -> None:
    world = kb_world
    script = Script(world)
    document = script.add(section("Résiliation"), name="Avant.pdf")

    class RenameDuringFirstEmbedding(RecordingEmbedder):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            if not self.inputs:
                world.worker_execute(
                    world.acme,
                    "UPDATE documents SET name = %s, name_key = %s WHERE id = %s",
                    "Après.pdf",
                    "après.pdf",
                    document,
                )
            return super().embed_documents(texts)

    embedder = RenameDuringFirstEmbedding()
    assert (
        run_worker_until_idle(
            world, reader=script.reader(), embedder=embedder, settings=CONTEXT_SETTINGS
        )
        == 2
    )
    assert embedder.inputs == [
        f"Avant.pdf\nRésiliation\n\n{BODY}",
        f"Après.pdf\nRésiliation\n\n{BODY}",
    ]
    assert len(passages(world, document)) == 1
