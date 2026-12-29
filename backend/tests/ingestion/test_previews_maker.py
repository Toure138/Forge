"""Making the previews (spec 028, plan P3; FR-1, FR-2, FR-5, FR-6; AC-1, AC-2, AC-3)."""

import dataclasses
import io
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.ingestion import previews
from app.ingestion.previews import PreviewManifest
from tests.previews import (
    LIMITS,
    SCRIPT,
    SECRET,
    animated_png,
    encoded,
    jpeg,
    pdf,
    picture,
    png,
    talkative_jpeg,
    tiff,
)


def made(
    tmp_path: Path,
    content: bytes,
    media_type: Any,
    *,
    pages: int = 1,
    clock: Any = None,
    **lower: Any,
) -> tuple[PreviewManifest, dict[tuple[int, str], bytes]]:
    path = tmp_path / "original"
    path.write_bytes(content)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    for old in out.iterdir():
        old.unlink()
    manifest = previews.make(
        path, media_type, dataclasses.replace(LIMITS, **lower), out, page_count=pages,
        **({} if clock is None else {"clock": clock}),
    )  # fmt: skip
    files = {
        (p.page, p.kind): (out / previews.file_name(p.page, p.kind)).read_bytes()
        for p in manifest.previews
    }
    assert len(files) == len(list(out.iterdir()))
    return manifest, files


def opened(content: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(content), formats=["JPEG"])
    image.load()
    return image


def colour(image: Image.Image, x: float, y: float) -> str:
    pixel = image.getpixel((int(image.width * x), int(image.height * y)))
    assert isinstance(pixel, tuple)
    return ["red", "green", "blue"][pixel.index(max(pixel))]


def test_formats(tmp_path: Path) -> None:
    """AC-1: every page of a PDF, a page and a thumbnail of every image, nothing for the others."""
    manifest, files = made(tmp_path, pdf(3), "pdf", pages=3)
    assert list(files) == [(1, "page"), (2, "page"), (3, "page")]
    assert not manifest.skipped
    assert opened(files[1, "page"]).size == (1_131, 1_600)

    _, files = made(tmp_path, tiff(((4_000, 2_000), (200, 400))), "tiff", pages=2)
    sizes = {place: opened(content).size for place, content in files.items()}
    assert sizes == {
        (1, "page"): (1_600, 800),
        (1, "thumbnail"): (320, 160),
        (2, "page"): (200, 400),  # never enlarged
        (2, "thumbnail"): (160, 320),
    }
    for content, media_type in ((png(), "png"), (jpeg(), "jpeg")):
        manifest, files = made(tmp_path, content, media_type)
        assert list(files) == [(1, "page"), (1, "thumbnail")]
        assert colour(opened(files[1, "page"]), 0.25, 0.5) == "red"
        assert [(p.width, p.height) for p in manifest.previews] == [(400, 200), (320, 160)]
    for other in ("docx", "text"):
        with pytest.raises(ValueError):
            made(tmp_path, png(), other)
    # The reader of its own type only, whatever the file holds.
    assert made(tmp_path, png(), "jpeg")[0].skipped == {"unreadable": 1}


def test_modes(tmp_path: Path) -> None:
    """What is transparent is white; greys, palettes and inks give a picture too."""
    clear = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    _, files = made(tmp_path, encoded(clear, "PNG"), "png")
    assert opened(files[1, "page"]).getpixel((5, 5)) == (255, 255, 255)
    for mode in ("P", "L", "1", "LA"):
        assert made(tmp_path, encoded(picture(mode=mode), "PNG"), "png")[1]
    assert made(tmp_path, encoded(picture(mode="CMYK"), "JPEG"), "jpeg")[1]
    deep = Image.new("I;16", (40, 20), 128 * 256)
    _, files = made(tmp_path, encoded(deep, "PNG"), "png")
    grey = opened(files[1, "page"]).getpixel((5, 5))
    assert isinstance(grey, tuple) and 120 <= grey[0] <= 136


def test_trapped_images(tmp_path: Path) -> None:
    """AC-2: nothing but the pixels goes through, the right way up, one image."""
    trapped = {
        "png": png() + SCRIPT,
        "jpeg": talkative_jpeg() + SCRIPT,
    }
    for media_type, content in trapped.items():
        _, files = made(tmp_path, content, media_type)
        assert len(files) == 2
        for file in files.values():
            assert file.startswith(b"\xff\xd8\xff") and file.endswith(b"\xff\xd9")
            image = opened(file)
            assert not image.getexif()
            assert set(image.info) <= {"jfif", "jfif_version", "jfif_unit", "jfif_density"}
            for secret in (SECRET.encode(), b"script", b"Exif", b"ICC", b"http"):
                assert secret not in file
    turned = opened(made(tmp_path, talkative_jpeg(), "jpeg")[1][1, "page"])
    assert turned.size == (200, 400)
    assert (colour(turned, 0.5, 0.1), colour(turned, 0.5, 0.9)) == ("red", "blue")

    _, files = made(tmp_path, animated_png(), "png", pages=2)
    assert list(files) == [(1, "page"), (1, "thumbnail")]
    assert colour(opened(files[1, "page"]), 0.1, 0.5) == "red"
    assert SECRET.encode() not in files[1, "page"]


def huge_png() -> bytes:
    """The header of a picture of 101 million pixels, on a few bytes."""

    def chunk(name: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
        )

    header = struct.pack(">IIBBBBB", 10_100, 10_000, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0"))
        + chunk(b"IEND", b"")
    )  # fmt: skip


def test_bounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-3: too large, too heavy, too long or damaged: a page is skipped, for its closed reason."""
    with monkeypatch.context() as patched:
        patched.setattr(Image.Image, "load", lambda self: pytest.fail("decoded"))
        assert made(tmp_path, huge_png(), "png")[0].skipped == {"source_too_large": 1}

    # A page too large does not take the others.
    manifest, files = made(tmp_path, tiff(((400, 300), (40, 30))), "tiff", pages=2,
                           max_source_pixels=10_000)  # fmt: skip
    assert manifest.skipped == {"source_too_large": 1}
    assert list(files) == [(2, "page"), (2, "thumbnail")]

    assert made(tmp_path, jpeg(), "jpeg", max_bytes=500)[0].skipped == {"too_heavy": 1}

    one = sum(p.size for p in made(tmp_path, pdf(1), "pdf")[0].previews)
    manifest, files = made(tmp_path, pdf(4), "pdf", pages=4, document_max_bytes=2 * one)
    assert (len(files), manifest.skipped) == (2, {"document_limit": 2})

    now = iter((0.0, 10.0, 119.0, 120.0))
    manifest, files = made(tmp_path, pdf(4), "pdf", pages=4, clock=lambda: next(now))
    assert (len(files), manifest.skipped) == (2, {"time_limit": 2})

    for content, media_type in ((png()[:60], "png"), (b"%PDF-1.7", "pdf"), (b"", "tiff")):
        assert made(tmp_path, content, media_type)[0].skipped == {"unreadable": 1}
    # The second image of a cut TIFF is lost, the first one is there.
    whole = tiff(((40, 20), (40, 20)))
    manifest, files = made(tmp_path, whole, "tiff", pages=3)
    assert (len(files), manifest.skipped) == (4, {"unreadable": 1})
