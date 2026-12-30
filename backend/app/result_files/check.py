"""Before a file is given, it is opened again and compared (spec 036, plan P6; FR-9, FR-10).

Read with `zipfile` and `lxml` alone, not with the libraries that wrote it. Every paragraph must be
there once, in order, and nothing else; only the parts that Forge writes exist, and nothing in them
can act, load something from elsewhere, or hide. The smallest doubt refuses the whole file.
"""

import io
import posixpath
import re
import zipfile
from collections.abc import Iterator, Sequence
from typing import Any, Final

from lxml import etree

MAX_BYTES: Final = 20 * 1024 * 1024
_W: Final = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A: Final = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P: Final = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_R: Final = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

_COMMON: Final = r"\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core)\.xml"
_WORD_PARTS: Final = re.compile(
    rf"{_COMMON}|word/(?:document|styles|numbering|settings|webSettings|fontTable|footer1|header1)"
    r"\.xml|word/theme/theme1\.xml|word/_rels/document\.xml\.rels|word/media/image[0-9]+\.png"
)
_SLIDES_PARTS: Final = re.compile(
    rf"{_COMMON}|ppt/(?:presentation|presProps|viewProps|tableStyles)\.xml"
    r"|ppt/_rels/presentation\.xml\.rels|ppt/theme/theme1\.xml|ppt/media/image[0-9]+\.png"
    r"|ppt/slides/(?:_rels/)?slide[0-9]+\.xml(?:\.rels)?"
    r"|ppt/slideMasters/(?:_rels/)?slideMaster1\.xml(?:\.rels)?"
    r"|ppt/slideLayouts/(?:_rels/)?slideLayout[0-9]+\.xml(?:\.rels)?"
)
# What acts, loads, moves or hides, in what a file shows.
_FORBIDDEN: Final = frozenset(
    {
        *("hyperlink", "hlinkClick", "hlinkHover", "hlinkMouseOver", "object", "oleObj", "control"),
        *("altChunk", "instrText", "fldChar", "vanish", "webHidden", "specVanish", "sdt"),
        *("timing", "transition", "videoFile", "audioFile", "wavAudioFile", "contentPart"),
        *("ins", "del", "commentReference", "script", "attachedTemplate"),
    }
)
_PARSER: Final = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)


class FileRefused(Exception):
    """The file is not what it should be: it is not given."""


def check_word(data: bytes, expected: Sequence[str], *, confidential: str | None) -> None:
    with _opened(data, _WORD_PARTS) as archive:
        body = _shown(archive, "word/document.xml")
        said = [text for text in _paragraphs(body, f"{_W}p") if text.strip()]
        if said != list(expected):
            raise FileRefused("texts")
        footer, header = _shown(archive, "word/footer1.xml"), []
        if "word/header1.xml" in archive.namelist():
            header = list(_paragraphs(_shown(archive, "word/header1.xml"), f"{_W}p"))
        if [text for text in header if text] != ([confidential] if confidential else []):
            raise FileRefused("header")
        fields = [one.get(f"{_W}instr") for one in footer.iter(f"{_W}fldSimple")]
        if fields != ["PAGE"] or any(_paragraphs(footer, f"{_W}p")):
            raise FileRefused("footer")
        if any(True for _ in body.iter(f"{_W}fldSimple")):
            raise FileRefused("field")


def check_slides(data: bytes, expected: Sequence[Sequence[str]]) -> None:
    with _opened(data, _SLIDES_PARTS) as archive:
        deck = _tree(archive, "ppt/presentation.xml")
        targets = {
            one.get("Id"): posixpath.normpath(posixpath.join("ppt", one.get("Target")))
            for one in _tree(archive, "ppt/_rels/presentation.xml.rels")
        }
        slides = [targets.get(one.get(_R), "") for one in deck.iter(f"{_P}sldId")]
        written = {n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)}
        if len(slides) != len(set(slides)) or set(slides) != written:
            raise FileRefused("slides")
        said = []
        for name in slides:
            slide = _shown(archive, name)
            if slide.get("show") not in (None, "1"):
                raise FileRefused("hidden slide")
            said.append([text for text in _paragraphs(slide, f"{_A}p") if text.strip()])
        if said != [list(texts) for texts in expected]:
            raise FileRefused("texts")


def _opened(data: bytes, parts: re.Pattern[str]) -> zipfile.ZipFile:
    if len(data) > MAX_BYTES:
        raise FileRefused("size")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise FileRefused("archive") from None
    names = archive.namelist()
    if len(names) != len(set(names)) or not all(parts.fullmatch(name) for name in names):
        raise FileRefused("part")
    for name in names:
        if name.endswith(".rels"):
            for one in _tree(archive, name):
                if one.get("TargetMode") not in (None, "Internal") or ":" in one.get("Target", ""):
                    raise FileRefused("relation")
    core = _tree(archive, "docProps/core.xml")
    if any(_filled(one) for one in core if etree.QName(one).localname not in _DATES):
        raise FileRefused("properties")
    return archive


_DATES: Final = frozenset({"created", "modified", "revision"})


def _filled(element: Any) -> bool:
    return bool("".join(element.itertext()).strip())


def _tree(archive: zipfile.ZipFile, name: str) -> Any:
    try:
        return etree.fromstring(archive.read(name), _PARSER)
    except (KeyError, etree.XMLSyntaxError, zipfile.BadZipFile):
        raise FileRefused("part") from None


def _shown(archive: zipfile.ZipFile, name: str) -> Any:
    root = _tree(archive, name)
    for element in root.iter(etree.Element):
        if etree.QName(element).localname in _FORBIDDEN or element.get("hidden") == "1":
            raise FileRefused("content")
    return root


def _paragraphs(root: Any, tag: str) -> Iterator[str]:
    """The text of each paragraph, as written: tabs and line ends included."""
    breaks = {f"{_W}t": None, f"{_A}t": None, f"{_W}tab": "\t", f"{_W}br": "\n", f"{_A}br": "\n"}
    for paragraph in root.iter(tag):
        yield "".join(
            (one.text or "") if breaks[one.tag] is None else str(breaks[one.tag])
            for one in paragraph.iter(*breaks)
        )
