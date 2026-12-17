"""The documents of a mounted Drive folder, seen from the platform (spec 006, T034; FR-49)."""

import pytest

from app.ingestion.reader import ReadError
from tests.factories import World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_drive_content import kept_files, sha256, states
from tests.ingestion.test_drive_sync import carole_mounts, documents_of


@pytest.mark.parametrize("case", ["indexe", "en_erreur"])
def test_no_copy_of_drive_files_remains(
    drive_world: World, fake_drive: FakeDrive, case: str
) -> None:
    """AC-48: once the file is read, or refused by the reader, no copy of it is left anywhere on
    the platform, and its original cannot be downloaded."""
    world, folder = drive_world, drive_world.drive.private_folder
    content = files.pdf(1)
    item = fake_drive.add_file("Note.pdf", parent=folder.id, content=content)
    mount = carole_mounts(world, folder)
    answer = simple_document() if case == "indexe" else ReadError("password_protected")

    run_worker_until_idle(world, reader=FakeReader({sha256(content): answer}))

    expected = ("indexed", None) if case == "indexe" else ("error", "password_protected")
    assert states(world, mount) == {item.id: expected}
    assert kept_files(world) == []
    carole = world.client_as(world.carole, world.acme)
    document = documents_of(world, mount)[item.id]["id"]
    original = f"/api/knowledge-bases/{world.contrats.id}/documents/{document}/original"
    assert carole.get(original).status_code == 404
