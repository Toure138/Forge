"""A file that is not what it should be is not given (spec 036, T007 and T008; FR-9, FR-10; AC-5,
AC-6)."""

import io
import re
import time
import zipfile
from collections.abc import Callable

import pytest

from app.result_files import slides, word
from app.result_files.check import FileRefused, check_slides, check_word
from app.result_files.layout import slides_of
from tests.result_files.results import LONG, charts, content

DOCUMENT, SLIDE = "word/document.xml", "ppt/slides/slide2.xml"
RELATION = '<Relationship Id="x" Type="t" Target="{target}" {mode}/></Relationships>'


def changed(data: bytes, part: str, change: Callable[[str], str] | None, new: str = "") -> bytes:
    """The same file with one part changed, or one more."""
    source, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            held = source.read(name)
            if name == part and change is not None:
                after = change(held.decode())
                assert after != held.decode(), part
                held = after.encode()
            target.writestr(name, held)
        if change is None:
            target.writestr(part, new)
    return out.getvalue()


def relation(target: str, mode: str = "") -> Callable[[str], str]:
    return lambda xml: xml.replace("</Relationships>", RELATION.format(target=target, mode=mode))


WORD_FAULTS: dict[str, tuple[str, Callable[[str], str] | None]] = {
    "a word is missing": (DOCUMENT, lambda xml: xml.replace("nettement", "")),
    "a part is twice": (DOCUMENT, lambda xml: re.sub(r"(<w:p>.*?</w:p>)", r"\1\1", xml, count=1)),
    "macro": ("word/vbaProject.bin", None),
    "object": ("word/embeddings/oleObject1.bin", None),
    "remote picture": ("word/_rels/document.xml.rels", relation("https://loin.test/x.png")),
    "outside": ("word/_rels/document.xml.rels", relation("x", 'TargetMode="External"')),
    "link": (DOCUMENT, lambda xml: xml.replace("<w:p>", "<w:p><w:hyperlink/>", 1)),
    "hidden text": (DOCUMENT, lambda xml: xml.replace("<w:rPr>", "<w:rPr><w:vanish/>", 1)),
    "field": (DOCUMENT, lambda xml: xml.replace("<w:p>", "<w:p><w:fldSimple/>", 1)),
    "properties": (
        "docProps/core.xml",
        lambda xml: re.sub(r"<dc:title/>|<dc:title></dc:title>", "<dc:title>x</dc:title>", xml),
    ),
}


@pytest.mark.parametrize("fault", WORD_FAULTS)
def test_a_word_file_that_was_changed_is_refused(fault: str) -> None:
    given = content()
    data, said = word.write(given, charts()), word.texts(given, charts())
    check_word(data, said, confidential=None)
    with pytest.raises(FileRefused):
        check_word(changed(data, *WORD_FAULTS[fault]), said, confidential=None)
    with pytest.raises(FileRefused):  # « Confidentiel » is missing
        check_word(data, said, confidential=word.CONFIDENTIAL)


SLIDE_FAULTS: dict[str, tuple[str, Callable[[str], str] | None]] = {
    "a word is missing": (SLIDE, lambda xml: xml.replace("nettement", "")),
    "hidden slide": (SLIDE, lambda xml: xml.replace("<p:sld ", '<p:sld show="0" ', 1)),
    "hidden shape": (SLIDE, lambda xml: xml.replace("<p:cNvPr ", '<p:cNvPr hidden="1" ', 1)),
    "link": (SLIDE, lambda xml: xml.replace("</a:rPr>", "<a:hlinkClick/></a:rPr>", 1)),
    "animation": (SLIDE, lambda xml: xml.replace("</p:sld>", "<p:timing/></p:sld>")),
    "one more slide": ("ppt/slides/slide99.xml", None),
    "a slide less": (
        "ppt/presentation.xml",
        lambda xml: re.sub(r"<p:sldId [^>]*/>", "", xml, count=1),
    ),
    "embedded": ("ppt/embeddings/a.xlsx", None),
}


@pytest.mark.parametrize("fault", SLIDE_FAULTS)
def test_a_presentation_that_was_changed_is_refused(fault: str) -> None:
    given = content()
    found = slides_of(given, charts())
    data, said = slides.write(given, found), slides.texts(given, found)
    with pytest.raises(FileRefused):
        check_slides(changed(data, *SLIDE_FAULTS[fault]), said)


def test_a_long_file_is_made_in_a_few_seconds() -> None:
    """Thirty pages, then as many slides as there may be."""
    paragraph = "Une phrase de rapport, avec sa source, et quelques mots de plus [1]. " * 7
    long = "\n\n".join(f"## Partie {n}\n\n{paragraph}\n\n{paragraph}" for n in range(30))
    started = time.perf_counter()
    given = content(f"{long}\n\n{LONG}")
    data = word.write(given, [])
    check_word(data, word.texts(given, []), confidential=None)
    deck = content(LONG)
    found = slides_of(deck, [])
    check_slides(slides.write(deck, found), slides.texts(deck, found))
    assert time.perf_counter() - started < 10
