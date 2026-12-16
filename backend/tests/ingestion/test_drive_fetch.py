"""Package fingerprint of a native Drive export (spec 006, T011; plan P9, précision 10; FR-19,
AC-19; RP4).

A Google native file has no checksum: when its `modifiedTime` changes, the export is downloaded
and `package_fingerprint(path, max_entries=…)` compared with the one of the indexed content; equal,
nothing is read nor embedded again. It is the SHA-256 of the names, CRC-32 and sizes of the entries
of the central directory, without `docProps/` (whose `core.xml` carries dates that change on
every export). It reads the central directory only, like the upload checks of the 004: no entry
is ever opened nor decompressed.
"""

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from app.ingestion.drive_fetch import package_fingerprint
from app.ingestion.reader import ReadError

MAX_ENTRIES = 50

BODY = {
    "[Content_Types].xml": b"<Types/>",
    "_rels/.rels": b"<Relationships/>",
    "word/document.xml": b"<w:document>Quarterly report</w:document>",
    "word/styles.xml": b"<w:styles/>",
}
PROPERTIES = {
    "docProps/core.xml": b"<cp:coreProperties><dcterms:modified>2026-12-01T10:00:00Z"
    b"</dcterms:modified></cp:coreProperties>",
    "docProps/app.xml": b"<Properties><TotalTime>1</TotalTime></Properties>",
}


def write_package(
    path: Path,
    parts: dict[str, bytes],
    *,
    compression: int = zipfile.ZIP_DEFLATED,
) -> Path:
    with zipfile.ZipFile(path, "w", compression) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return path


def fingerprint(path: Path) -> str:
    return package_fingerprint(path, max_entries=MAX_ENTRIES)


def test_package_fingerprint_ignores_docprops(tmp_path: Path) -> None:
    first = fingerprint(write_package(tmp_path / "a.docx", {**BODY, **PROPERTIES}))
    assert len(first) == 64
    assert int(first, 16) >= 0  # hexadecimal SHA-256
    # Another export of the same document: other dates, other properties, another case.
    later = {
        "docProps/core.xml": b"<cp:coreProperties><dcterms:modified>2026-12-16T09:30:00Z"
        b"</dcterms:modified></cp:coreProperties>",
        "DocProps/custom.xml": b"<Properties><property>new</property></Properties>",
    }
    assert fingerprint(write_package(tmp_path / "b.docx", {**BODY, **later})) == first
    assert fingerprint(write_package(tmp_path / "c.docx", BODY)) == first
    # Neither the order of the entries nor their compression changes it: only what they hold.
    reordered = dict(reversed(list({**BODY, **PROPERTIES}.items())))
    assert fingerprint(write_package(tmp_path / "d.docx", reordered)) == first
    stored = write_package(tmp_path / "e.docx", BODY, compression=zipfile.ZIP_STORED)
    assert fingerprint(stored) == first


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            lambda parts: {
                **{k: v for k, v in parts.items() if k != "word/styles.xml"},
                "word/style.xml": parts["word/styles.xml"],
            },
            id="nom",
        ),
        # Same size, other content: only the CRC-32 differs.
        pytest.param(
            lambda parts: {
                **parts,
                "word/document.xml": b"<w:document>Quarterly rePort</w:document>",
            },
            id="crc",
        ),
        pytest.param(
            lambda parts: {**parts, "word/styles.xml": b"<w:styles></w:styles>"},
            id="taille",
        ),
        pytest.param(
            lambda parts: {**parts, "word/media/image1.png": b"\x89PNG"},
            id="entree_ajoutee",
        ),
        pytest.param(
            lambda parts: {k: v for k, v in parts.items() if k != "word/styles.xml"},
            id="entree_retiree",
        ),
    ],
)
def test_package_fingerprint_changes_with_any_other_part(tmp_path: Path, change: Any) -> None:
    original = fingerprint(write_package(tmp_path / "a.docx", {**BODY, **PROPERTIES}))
    changed = change({**BODY, **PROPERTIES})
    assert fingerprint(write_package(tmp_path / "b.docx", changed)) != original


def test_package_fingerprint_reads_only_the_central_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_package(tmp_path / "a.docx", {**BODY, **PROPERTIES})
    expected = fingerprint(path)

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("an entry was opened")

    monkeypatch.setattr(zipfile.ZipFile, "open", refuse)
    monkeypatch.setattr(zipfile.ZipFile, "read", refuse)
    assert fingerprint(path) == expected


def test_package_fingerprint_refuses_what_the_prechecks_refuse(tmp_path: Path) -> None:
    not_a_package = tmp_path / "a.docx"
    not_a_package.write_bytes(b"not a zip package")
    with pytest.raises(ReadError) as caught:
        fingerprint(not_a_package)
    assert caught.value.reason == "unreadable"

    with pytest.raises(ReadError) as caught:
        fingerprint(tmp_path / "missing.docx")
    assert caught.value.reason == "unreadable"

    many = {f"word/part{n}.xml": b"<x/>" for n in range(MAX_ENTRIES + 1)}
    with pytest.raises(ReadError) as caught:
        fingerprint(write_package(tmp_path / "b.docx", many))
    assert caught.value.reason == "dangerous_content"

    truncated = tmp_path / "c.docx"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", b"<w:document/>")
    truncated.write_bytes(buffer.getvalue()[:-30])
    with pytest.raises(ReadError) as caught:
        fingerprint(truncated)
    assert caught.value.reason == "unreadable"
