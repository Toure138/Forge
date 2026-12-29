"""The previews of a document (spec 028, plan P3 and P4; ADR-0023, point 1): each page of a PDF or
of an image made again as a clean, bounded JPEG.

- **`make`** runs in the reading child only (no network, killed at the time limit): it is the one
  place that decodes a file given by a user. It writes `<page>-<kind>.jpg` in the directory given,
  and returns what it wrote: numbers and closed reasons, never a name, a text nor a path.
- A preview holds nothing of its original but its pixels: the image saved is built again from them
  (`Image.frombytes`), so neither a position, an author, a comment, a profile nor what follows the
  end of the file can go through.
- **`collect`** runs in the worker: it takes the files from the paths that it computes itself, and
  refuses them all if one is not the JPEG announced. It never decodes an image.
"""

import contextlib
import io
import time
import warnings
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, get_args

import pypdfium2
from PIL import ExifTags, Image

from app.schemas.documents import MediaType

PreviewKind = Literal["page", "thumbnail"]
PreviewSkip = Literal["source_too_large", "too_heavy", "unreadable", "document_limit", "time_limit"]
KINDS: Final = frozenset(get_args(PreviewKind))
SKIPS: Final = frozenset(get_args(PreviewSkip))

# The images are opened by the reader of their own type only.
_FORMATS: Final[Mapping[str, str]] = {"png": "PNG", "jpeg": "JPEG", "tiff": "TIFF"}
ILLUSTRATED: Final = frozenset({"pdf", *_FORMATS})
_QUALITIES: Final = (80, 60)
_JPEG_START: Final = b"\xff\xd8\xff"
_JPEG_END: Final = b"\xff\xd9"
_TURNS: Final = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
# What `Image.thumbnail` averages well: the other modes are converted first.
_SMOOTH: Final = frozenset({"RGB", "RGBA", "L", "CMYK", "YCbCr"})


@dataclass(frozen=True)
class PreviewLimits:
    page_max_side: int
    thumbnail_max_side: int
    max_bytes: int
    document_max_bytes: int
    max_source_pixels: int
    timeout_seconds: int

    def side(self, kind: PreviewKind) -> int:
        return self.page_max_side if kind == "page" else self.thumbnail_max_side


@dataclass(frozen=True)
class MadePreview:
    page: int
    kind: PreviewKind
    width: int
    height: int
    size: int


@dataclass(frozen=True)
class PreviewManifest:
    previews: tuple[MadePreview, ...]
    skipped: Mapping[PreviewSkip, int]


@dataclass(frozen=True)
class Preview:
    """A preview checked by the worker, ready to be stored."""

    page: int
    kind: PreviewKind
    width: int
    height: int
    content: bytes


class InvalidPreviews(Exception):
    """A file is not what the child announced: no preview of the document is kept."""


class _Skipped(Exception):
    def __init__(self, reason: PreviewSkip) -> None:
        super().__init__(reason)
        self.reason: PreviewSkip = reason


def file_name(page: int, kind: PreviewKind) -> str:
    return f"{page:05d}-{kind}.jpg"


# --- in the child ----------------------------------------------------------------------------


def make(
    path: Path,
    media_type: MediaType,
    limits: PreviewLimits,
    out_dir: Path,
    *,
    page_count: int,
    clock: Callable[[], float] = time.monotonic,
) -> PreviewManifest:
    """The previews of the document at `path`. A page that cannot be made is skipped and counted:
    the others go on."""
    if media_type not in ILLUSTRATED:
        raise ValueError(f"no preview is made of {media_type!r}")
    deadline = clock() + limits.timeout_seconds
    made: list[MadePreview] = []
    skipped: Counter[PreviewSkip] = Counter()
    total = 0
    pages = _pdf_pages if media_type == "pdf" else _image_pages
    with (
        _no_size_limit_of_pillow(),
        pages(path, media_type, limits, page_count) as (count, page_at),
    ):
        for page in range(1, count + 1):
            if clock() >= deadline:
                skipped["time_limit"] += count - page + 1
                break
            try:
                clean = page_at(page)
                files = {"page": _jpeg(clean, limits)}
                if media_type != "pdf":
                    files["thumbnail"] = _jpeg(
                        _bounded(clean.copy(), limits.thumbnail_max_side), limits
                    )
            except _Skipped as reason:
                skipped[reason.reason] += 1
                continue
            except Exception:  # whatever a hostile page makes of its decoder
                skipped["unreadable"] += 1
                continue
            weight = sum(len(content) for content, _ in files.values())
            if total + weight > limits.document_max_bytes:
                skipped["document_limit"] += count - page + 1
                break
            total += weight
            for kind in get_args(PreviewKind):
                if kind in files:
                    content, (width, height) = files[kind]
                    (out_dir / file_name(page, kind)).write_bytes(content)
                    made.append(MadePreview(page, kind, width, height, len(content)))
    return PreviewManifest(tuple(made), dict(skipped))


_Pages = tuple[int, Callable[[int], Image.Image]]


@contextlib.contextmanager
def _no_size_limit_of_pillow() -> Iterator[None]:
    """Pillow refuses a whole file for the size of its first image. `_image_pages` checks the size
    of each one in its header, before anything is decoded."""
    before = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # they may quote the file
            yield
    finally:
        Image.MAX_IMAGE_PIXELS = before


def _failing(reason: PreviewSkip) -> Callable[[int], Image.Image]:
    def page_at(_: int) -> Image.Image:
        raise _Skipped(reason)

    return page_at


@contextlib.contextmanager
def _pdf_pages(
    path: Path, media_type: MediaType, limits: PreviewLimits, page_count: int
) -> Iterator[_Pages]:
    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError:
        yield page_count, _failing("unreadable")
        return

    def page_at(number: int) -> Image.Image:
        page = document[number - 1]
        try:
            scale = limits.page_max_side / max(page.get_size())
            rendered = page.render(scale=scale, may_draw_forms=False)
            return _clean(_bounded(rendered.to_pil(), limits.page_max_side))
        finally:
            page.close()

    try:
        yield min(page_count, len(document)), page_at
    finally:
        document.close()


@contextlib.contextmanager
def _image_pages(
    path: Path, media_type: MediaType, limits: PreviewLimits, page_count: int
) -> Iterator[_Pages]:
    try:
        image = Image.open(path, formats=[_FORMATS[media_type]])
    except Exception:
        yield page_count, _failing("unreadable")
        return

    def page_at(number: int) -> Image.Image:
        image.seek(number - 1)
        width, height = image.size
        if width * height > limits.max_source_pixels:
            raise _Skipped("source_too_large")
        side = limits.page_max_side
        image.draft("RGB", (side, side))  # a JPEG is decoded at a smaller scale; nothing for others
        image.load()
        turn = _TURNS.get(image.getexif().get(ExifTags.Base.Orientation, 1))
        seen = _bounded(_flat(image), side)
        return _clean(seen if turn is None else seen.transpose(turn))

    with image:
        # An animated PNG shows its first image.
        yield (page_count if media_type == "tiff" else 1), page_at


def _flat(image: Image.Image) -> Image.Image:
    """`image` in colours, what is transparent on white. A copy: `image` may have other pages."""
    if image.has_transparency_data:
        seen = image.convert("RGBA")
        white = Image.new("RGB", seen.size, "white")
        white.paste(seen, mask=seen.getchannel("A"))
        return white
    if image.mode.startswith("I;16"):  # 65 536 greys, that a direct conversion would cut
        return image.convert("I").point(lambda grey: grey / 256).convert("L").convert("RGB")
    return image.copy() if image.mode in _SMOOTH else image.convert("RGB")


def _bounded(image: Image.Image, side: int) -> Image.Image:
    image.thumbnail((side, side), Image.Resampling.LANCZOS)
    return image


def _clean(image: Image.Image) -> Image.Image:
    """Its pixels, and nothing else that its file held."""
    pixels = image.convert("RGB")
    return Image.frombytes("RGB", pixels.size, pixels.tobytes())


def _jpeg(image: Image.Image, limits: PreviewLimits) -> tuple[bytes, tuple[int, int]]:
    for quality in _QUALITIES:
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality, optimize=True)
        if out.tell() <= limits.max_bytes:
            return out.getvalue(), image.size
    raise _Skipped("too_heavy")


# --- in the worker ---------------------------------------------------------------------------


def collect(out_dir: Path, manifest: PreviewManifest, limits: PreviewLimits) -> list[Preview]:
    """The files that the child announced, read from the paths computed here."""
    previews = []
    for made in manifest.previews:
        path = out_dir / file_name(made.page, made.kind)
        try:
            if path.is_symlink() or path.stat().st_size != made.size:
                raise InvalidPreviews
            content = path.read_bytes()
        except OSError:
            raise InvalidPreviews from None
        if (
            len(content) != made.size
            or made.size > limits.max_bytes
            or max(made.width, made.height) > limits.side(made.kind)
            or not content.startswith(_JPEG_START)
            or not content.endswith(_JPEG_END)
        ):
            raise InvalidPreviews
        previews.append(Preview(made.page, made.kind, made.width, made.height, content))
    return previews
