"""Storage of the originals (spec 004, T017; FR-19, FR-22, D5, plan P3 and « Dépôt et contrôles »).

`ORIGINALS_DIR/<organization_id>/<document_id>`: identifiers only, never a name chosen by the user;
uploads land in `STAGING_DIR` and are renamed atomically. Every file of these tests is in
`tmp_path`.
"""

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.services import storage
from app.services.storage import OriginalStore
from tests.conftest import settings_for_tests
from tests.fakes.clock import FakeClock

windows_only = pytest.mark.skipif(
    sys.platform != "win32", reason="an open file blocks its deletion on Windows only"
)


@pytest.fixture
def store(tmp_path: Path) -> OriginalStore:
    return OriginalStore(tmp_path / "originals", tmp_path / "staging")


def _put(store: OriginalStore, org: UUID, doc: UUID, content: bytes = b"original") -> Path:
    staging = store.new_staging_path()
    staging.write_bytes(content)
    return store.put_from_staging(staging, org, doc)


def test_path_for_uses_ids_only_and_stays_under_root(store: OriginalStore, tmp_path: Path) -> None:
    org, doc = uuid4(), uuid4()
    path = store.path_for(org, doc)
    root = (tmp_path / "originals").resolve()
    assert path == root / str(org) / str(doc)
    assert path.resolve().is_relative_to(root)
    assert not path.exists()  # computing a path writes nothing
    # A name chosen by a user can never reach the disk path: identifiers are UUIDs, nothing else.
    for hostile in ("../../config.pdf", "..", "<img src=x onerror=alert(1)>.pdf", str(doc)):
        with pytest.raises(TypeError):
            store.path_for(org, hostile)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            store.path_for(hostile, doc)  # type: ignore[arg-type]


def test_org_directories_are_separate(store: OriginalStore, tmp_path: Path) -> None:
    acme, globex, doc = uuid4(), uuid4(), uuid4()
    _put(store, acme, doc, b"acme")
    assert store.exists(acme, doc)
    assert not store.exists(globex, doc)  # same document id, other organization: nothing
    with store.open(acme, doc) as original:
        assert original.read() == b"acme"
    with pytest.raises(FileNotFoundError):
        store.open(globex, doc)
    files = sorted(
        p.relative_to(tmp_path / "originals") for p in (tmp_path / "originals").rglob("*")
    )
    assert files == [Path(str(acme)), Path(str(acme)) / str(doc)]


def test_new_staging_path_is_random_inside_staging(store: OriginalStore, tmp_path: Path) -> None:
    first, second = store.new_staging_path(), store.new_staging_path()
    assert first != second
    assert first.parent == second.parent == (tmp_path / "staging").resolve()
    assert first.parent.is_dir()
    assert not first.exists()


def test_put_from_staging_is_atomic_rename(store: OriginalStore, tmp_path: Path) -> None:
    org, doc = uuid4(), uuid4()
    staging = store.new_staging_path()
    staging.write_bytes(b"%PDF-1.4 fictif")
    file_id = os.stat(staging).st_ino
    target = store.put_from_staging(staging, org, doc)
    assert target == store.path_for(org, doc)
    assert not staging.exists()
    assert target.read_bytes() == b"%PDF-1.4 fictif"
    assert os.stat(target).st_ino == file_id  # the same file, renamed: never a copy
    assert list((tmp_path / "staging").iterdir()) == []


def test_put_from_staging_refuses_an_existing_original(store: OriginalStore) -> None:
    org, doc = uuid4(), uuid4()
    _put(store, org, doc, b"first")
    staging = store.new_staging_path()
    staging.write_bytes(b"second")
    with pytest.raises(FileExistsError):
        store.put_from_staging(staging, org, doc)
    with store.open(org, doc) as original:
        assert original.read() == b"first"


def test_put_from_staging_only_moves_staging_files(store: OriginalStore, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.pdf"
    outside.write_bytes(b"x")
    with pytest.raises(ValueError, match="staging"):
        store.put_from_staging(outside, uuid4(), uuid4())
    assert outside.exists()


def test_delete_removes_the_original(store: OriginalStore) -> None:
    org, doc = uuid4(), uuid4()
    _put(store, org, doc)
    assert store.delete(org, doc) == "deleted"
    assert not store.exists(org, doc)
    assert store.delete(org, doc) == "missing"


@windows_only
def test_delete_retries_then_reports_locked_file(store: OriginalStore) -> None:
    """A file kept open (by the reading child) cannot be deleted on Windows: three attempts 200 ms
    apart, then `locked`, without an unhandled exception; deleted once it is closed."""
    org, doc = uuid4(), uuid4()
    _put(store, org, doc)
    pauses: list[float] = []
    locked_store = OriginalStore(store.root, store.staging, sleep=pauses.append)
    with store.open(org, doc):
        assert locked_store.delete(org, doc) == "locked"
        assert store.exists(org, doc)
    assert pauses == [0.2, 0.2]  # 3 attempts, 2 pauses
    assert locked_store.delete(org, doc) == "deleted"
    assert not store.exists(org, doc)


@windows_only
def test_delete_succeeds_when_the_file_is_released_between_attempts(store: OriginalStore) -> None:
    org, doc = uuid4(), uuid4()
    _put(store, org, doc)
    handle = store.open(org, doc)
    pauses: list[float] = []

    def release(seconds: float) -> None:
        pauses.append(seconds)
        handle.close()

    assert OriginalStore(store.root, store.staging, sleep=release).delete(org, doc) == "deleted"
    assert pauses == [0.2]
    assert not store.exists(org, doc)


def test_delete_reports_a_persistent_permission_error(
    store: OriginalStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same retry logic on every platform (simulated lock)."""
    org, doc = uuid4(), uuid4()
    _put(store, org, doc)
    attempts: list[Path] = []

    def refuse(path: Path, *args: object, **kwargs: object) -> None:
        attempts.append(path)
        raise PermissionError(13, "in use")

    monkeypatch.setattr(storage.Path, "unlink", refuse)
    pauses: list[float] = []
    assert OriginalStore(store.root, store.staging, sleep=pauses.append).delete(org, doc) == (
        "locked"
    )
    assert len(attempts) == 3
    assert pauses == [0.2, 0.2]


def _age(path: Path, at: datetime) -> None:
    os.utime(path, (at.timestamp(), at.timestamp()))


def test_staging_purge_removes_files_older_than_one_hour(store: OriginalStore) -> None:
    clock = FakeClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    now = clock.now()
    old, edge, recent = (store.new_staging_path() for _ in range(3))
    for path, age in (
        (old, timedelta(hours=1, seconds=1)),
        (edge, timedelta(hours=1)),
        (recent, timedelta(minutes=5)),
    ):
        path.write_bytes(b"partial upload")
        _age(path, now - age)
    subdir = store.staging / "not-a-file"
    subdir.mkdir()
    _age(subdir, now - timedelta(days=2))

    assert store.purge_staging(now) == 1
    assert not old.exists()
    assert edge.exists() and recent.exists() and subdir.exists()  # "more than one hour" only

    clock.advance(minutes=56)
    assert store.purge_staging(clock.now()) == 2  # by the injected clock, not the system's
    assert not edge.exists() and not recent.exists()


def test_staging_purge_without_staging_directory(tmp_path: Path) -> None:
    store = OriginalStore(tmp_path / "originals", tmp_path / "missing")
    assert store.purge_staging(datetime(2026, 12, 4, tzinfo=UTC)) == 0


def test_staging_purge_needs_an_aware_instant(store: OriginalStore) -> None:
    with pytest.raises(ValueError, match="timezone"):
        store.purge_staging(datetime(2026, 12, 4, 12, 0))


def test_from_settings_uses_the_configured_directories(tmp_path: Path) -> None:
    settings = settings_for_tests(originals_dir=tmp_path / "o", staging_dir=tmp_path / "s")
    store = OriginalStore.from_settings(settings)
    assert store.root == (tmp_path / "o").resolve()
    assert store.staging == (tmp_path / "s").resolve()
