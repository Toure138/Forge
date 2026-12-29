"""The previews are made in the reading child, and nothing it answers is trusted (spec 028, plan P4;
FR-4, FR-23; AC-1, AC-2, AC-5)."""

import json
import multiprocessing
import os
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.ingestion import previews, reader_process
from app.ingestion.previews import InvalidPreviews, MadePreview, PreviewManifest
from app.ingestion.reader_process import (
    ReaderCrashed,
    ReaderFactory,
    ReaderFailed,
    ReaderProcess,
    decode_previews_reply,
)
from app.schemas.documents import MediaType
from app.services.storage import OriginalStore
from tests.fakes.clock import FakeClock
from tests.previews import LIMITS, jpeg, pdf, png


@pytest.fixture(autouse=True)
def no_child_survives() -> Iterator[None]:
    yield
    assert multiprocessing.active_children() == [], "a reading child survived the test"


def child(target: str = "tests.fakes.reader:create_scripted", **kwargs: Any) -> ReaderProcess:
    return ReaderProcess(
        ReaderFactory(target, kwargs or {"script": {}}),
        clock=FakeClock(datetime(2026, 12, 29, tzinfo=UTC)),
        recycle_after=50,
        idle_seconds=300,
        poll_seconds=0.05,
    )


def ask(
    process: ReaderProcess, tmp_path: Path, content: bytes, media_type: MediaType, pages: int = 1
) -> list[previews.Preview]:
    path = tmp_path / "original"
    path.write_bytes(content)
    with OriginalStore(tmp_path / "originals", tmp_path / "staging").previews_dir() as out_dir:
        manifest = process.previews(path, media_type, LIMITS, out_dir, page_count=pages)
        return previews.collect(out_dir, manifest, LIMITS)


def test_made_offline(tmp_path: Path) -> None:
    """AC-1: a real child, no connection; one that is tried is refused and counted."""
    with closing(child()) as process:
        images = ask(process, tmp_path, png(), "png")
        assert [(p.page, p.kind) for p in images] == [(1, "page"), (1, "thumbnail")]
        assert [p.page for p in ask(process, tmp_path, pdf(2), "pdf", 2)] == [1, 2]
        assert process.blocked_connections == 0
        assert len(process.spawned_pids) == 1
    with closing(child("tests.fakes.previews:scripted", behavior="connects")) as process:
        assert len(ask(process, tmp_path, jpeg(), "jpeg")) == 2
        assert process.blocked_connections == 1
    assert list((tmp_path / "staging").iterdir()) == []


def test_child_incidents(tmp_path: Path) -> None:
    """A crash or an exception costs the child, and says nothing of the document."""
    with closing(child("tests.fakes.previews:scripted", behavior="crashes")) as process:
        with pytest.raises(ReaderCrashed):
            ask(process, tmp_path, png(), "png")
        assert process.pid is None
    with closing(child("tests.fakes.previews:scripted", behavior="raises")) as process:
        with pytest.raises(ReaderFailed) as failed:
            ask(process, tmp_path, png(), "png")
        assert process.pid is None
    assert "Rapport" not in repr(failed.value) + str(failed.value.frames)
    for behavior in ("not_a_jpeg", "lies"):
        with (
            closing(child("tests.fakes.previews:scripted", behavior=behavior)) as process,
            pytest.raises(InvalidPreviews),
        ):
            ask(process, tmp_path, png(), "png")
    assert list((tmp_path / "staging").iterdir()) == []


def reply(rows: Any = None, skipped: Any = None, **changes: Any) -> bytes:
    manifest = {"previews": [[1, "page", 40, 20, 900]] if rows is None else rows}
    manifest["skipped"] = {} if skipped is None else skipped
    return json.dumps(
        {"kind": "previews", "manifest": manifest, "blocked_connections": 0} | changes
    ).encode()


def test_answer_checked(tmp_path: Path) -> None:
    """AC-2: anything but the numbers expected is refused; a path is never taken from it."""
    accepted, blocked = decode_previews_reply(reply(skipped={"too_heavy": 2}), LIMITS, 3)
    assert accepted == PreviewManifest((MadePreview(1, "page", 40, 20, 900),), {"too_heavy": 2})
    assert blocked == 0
    row = [1, "page", 40, 20, 900]
    for refused in (
        b"not json",
        reply(kind="parsed"),
        reply(manifest=None),
        reply(manifest={"previews": [], "skipped": {}, "path": "../autre"}),
        reply(blocked_connections=-1),
        reply(rows=[[*row, "../autre.jpg"]]),
        reply(rows=[[4, *row[1:]]]),  # not a page of the document
        reply(rows=[[0, *row[1:]]]),
        reply(rows=[[1, "../page", 40, 20, 900]]),
        reply(rows=[[1, "page", 1_601, 20, 900]]),
        reply(rows=[[1, "thumbnail", 321, 20, 900]]),
        reply(rows=[[1, "page", 40, 20, LIMITS.max_bytes + 1]]),
        reply(rows=[[1, "page", 40, 20, True]]),
        reply(rows=[row, row]),
        reply(skipped={"Rapport visite.pdf": 1}),
        reply(skipped={"unreadable": 4}),
    ):
        with pytest.raises(ReaderCrashed):
            decode_previews_reply(refused, LIMITS, 3)
    # The files: exactly what was announced, a JPEG from its first to its last byte.
    good = b"\xff\xd8\xff" + b"0" * 10 + b"\xff\xd9"
    manifest = PreviewManifest((MadePreview(1, "page", 40, 20, len(good)),), {})
    path = tmp_path / previews.file_name(1, "page")
    path.write_bytes(good)
    assert previews.collect(tmp_path, manifest, LIMITS)[0].content == good
    for wrong in (good[:-1], good + b"\xff\xd9", b"<html>" + good[6:], good[:-2] + b"</"):
        path.write_bytes(wrong)
        with pytest.raises(InvalidPreviews):
            previews.collect(tmp_path, manifest, LIMITS)
    path.unlink()
    with pytest.raises(InvalidPreviews):
        previews.collect(tmp_path, manifest, LIMITS)


def test_staging_purged(tmp_path: Path) -> None:
    """AC-5: what a worker stopped in the middle left is removed after an hour, not before."""
    store = OriginalStore(tmp_path / "originals", tmp_path / "staging")
    now = datetime(2026, 12, 29, 12, tzinfo=UTC)
    for name, age in (("previews-old", 61), ("previews-new", 59), ("other", 61)):
        directory = store.staging / name
        directory.mkdir(parents=True)
        (directory / previews.file_name(1, "page")).write_bytes(b"\xff\xd8\xff")
        then = (now - timedelta(minutes=age)).timestamp()
        os.utime(directory, (then, then))
    assert store.purge_staging(now) == 1
    assert sorted(p.name for p in store.staging.iterdir()) == ["other", "previews-new"]


def test_document_reading_untouched() -> None:
    """The two operations never answer for each other."""
    with pytest.raises(ReaderCrashed):
        reader_process.decode_reply(reply())
