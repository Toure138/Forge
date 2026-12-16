"""Comments and suggestions removed from the OOXML exports of Drive (spec 006, T010; plan P10;
FR-34, AC-32).

`ooxml_annotations.strip(package)` takes the bytes of a DOCX, PPTX or XLSX export (already within
the limits of the 004) and returns the same package without what a reviewer added on top of the
body: the comment parts (`word/comments*.xml`, `ppt/comments/*`, `xl/comments*.xml`, threaded
comments, `people.xml`, comment authors and persons), their relationships, their content types,
the comment anchors in the text, the content of the suggested insertions (`w:ins`, `w:moveTo`); the
suggested deletions (`w:del`, `w:moveFrom`) are restored as plain text (`w:delText` → `w:t`).
The body and its structure (headings, tables, slides, sheets) stay. A package it cannot read is a
`ReadError` of the closed list, never a raw exception.

The packages are built in memory by the test: no file of the corpus is needed.
"""

import io
import posixpath
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from xml.etree import ElementTree as ET

import pytest

from app.ingestion.ooxml_annotations import strip
from app.ingestion.reader import ReadError

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
P188 = "http://schemas.microsoft.com/office/powerpoint/2018/8/main"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
OD = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

# What a reviewer wrote: none of it may survive.
SECRETS = ("SECRET COMMENT", "Reviewer Name", "INSERTED SUGGESTION", "MOVED SUGGESTION")


def relationships(*rels: tuple[str, str, str]) -> str:
    items = "".join(
        f'<Relationship Id="{rel_id}" Type="{rel_type}" Target="{target}"/>'
        for rel_id, rel_type, target in rels
    )
    return f'{DECLARATION}<Relationships xmlns="{PKG_REL}">{items}</Relationships>'


def content_types(*parts: tuple[str, str]) -> str:
    overrides = "".join(
        f'<Override PartName="/{name}" ContentType="{content_type}"/>'
        for name, content_type in parts
    )
    return (
        f'{DECLARATION}<Types xmlns="{CT}">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f"{overrides}</Types>"
    )


def package(parts: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text.encode("utf-8"))
    return buffer.getvalue()


def read_parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


@dataclass(frozen=True)
class Sample:
    data: bytes
    removed: frozenset[str]  # the annotation parts, gone after `strip`
    kept: tuple[str, ...]  # texts of the body, still there after `strip`


# --- DOCX ------------------------------------------------------------------------------------

WORD_ROOT = f'xmlns:w="{W}" xmlns:r="{R}" xmlns:mc="{MC}" xmlns:w14="{W14}" mc:Ignorable="w14"'

DOCUMENT = (
    f"{DECLARATION}<w:document {WORD_ROOT}><w:body>"
    '<w:p w14:paraId="1A2B3C4D"><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
    "<w:r><w:t>Quarterly report</w:t></w:r></w:p>"
    '<w:p><w:r><w:t xml:space="preserve">Visible body text. </w:t></w:r>'
    '<w:commentRangeStart w:id="0"/><w:r><w:t>commented words</w:t></w:r>'
    '<w:commentRangeEnd w:id="0"/>'
    '<w:r><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr><w:commentReference w:id="0"/>'
    "</w:r></w:p>"
    '<w:p><w:r><w:t xml:space="preserve">Before </w:t></w:r>'
    '<w:ins w:id="1" w:author="Reviewer Name" w:date="2026-12-01T10:00:00Z">'
    "<w:r><w:t>INSERTED SUGGESTION</w:t></w:r></w:ins>"
    '<w:del w:id="2" w:author="Reviewer Name" w:date="2026-12-01T10:00:00Z">'
    "<w:r><w:delText>DELETED ORIGINAL</w:delText></w:r></w:del>"
    '<w:r><w:t xml:space="preserve"> after.</w:t></w:r></w:p>'
    '<w:p><w:moveFromRangeStart w:id="3" w:author="Reviewer Name" w:name="move1"/>'
    '<w:moveFrom w:id="4" w:author="Reviewer Name"><w:r><w:t>MOVED ORIGINAL</w:t></w:r>'
    '</w:moveFrom><w:moveFromRangeEnd w:id="3"/></w:p>'
    '<w:p><w:moveToRangeStart w:id="5" w:author="Reviewer Name" w:name="move1"/>'
    '<w:moveTo w:id="6" w:author="Reviewer Name"><w:r><w:t>MOVED SUGGESTION</w:t></w:r>'
    '</w:moveTo><w:moveToRangeEnd w:id="5"/></w:p>'
    "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Header</w:t></w:r></w:p></w:tc></w:tr>"
    "<w:tr><w:tc><w:p><w:r><w:t>Cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    "<w:sectPr/></w:body></w:document>"
)
DOCUMENT_PARAGRAPHS = [
    ("Heading1", "Quarterly report"),
    (None, "Visible body text. commented words"),
    (None, "Before DELETED ORIGINAL after."),
    (None, "MOVED ORIGINAL"),
    (None, ""),
    (None, "Header"),
    (None, "Cell"),
]
HEADER = (
    f"{DECLARATION}<w:hdr {WORD_ROOT}><w:p>"
    '<w:del w:id="7" w:author="Reviewer Name"><w:r><w:delText>Old header</w:delText></w:r></w:del>'
    '<w:ins w:id="8" w:author="Reviewer Name"><w:r><w:t>INSERTED SUGGESTION</w:t></w:r></w:ins>'
    "</w:p></w:hdr>"
)
WORD_COMMENTS = (
    f'{DECLARATION}<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="Reviewer Name">'
    "<w:p><w:r><w:t>SECRET COMMENT</w:t></w:r></w:p></w:comment></w:comments>"
)
WORD_PEOPLE = (
    f'{DECLARATION}<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
    '<w15:person w15:author="Reviewer Name"/></w15:people>'
)
WORD_STYLES = f'{DECLARATION}<w:styles xmlns:w="{W}"><w:style w:styleId="Heading1"/></w:styles>'
WORDML = "application/vnd.openxmlformats-officedocument.wordprocessingml"


def docx(*, annotated: bool = True) -> Sample:
    parts = {
        "[Content_Types].xml": content_types(
            ("word/document.xml", f"{WORDML}.document.main+xml"),
            ("word/styles.xml", f"{WORDML}.styles+xml"),
            ("word/header1.xml", f"{WORDML}.header+xml"),
            *(
                [
                    ("word/comments.xml", f"{WORDML}.comments+xml"),
                    ("word/commentsExtended.xml", f"{WORDML}.commentsExtended+xml"),
                    ("word/commentsIds.xml", f"{WORDML}.commentsIds+xml"),
                    ("word/people.xml", f"{WORDML}.people+xml"),
                ]
                if annotated
                else []
            ),
        ),
        "_rels/.rels": relationships(("rId1", f"{OD}/officeDocument", "word/document.xml")),
        "word/document.xml": DOCUMENT if annotated else DOCUMENT_WITHOUT_ANNOTATIONS,
        "word/_rels/document.xml.rels": relationships(
            ("rId1", f"{OD}/styles", "styles.xml"),
            ("rId2", f"{OD}/header", "header1.xml"),
            *(
                [
                    ("rId3", f"{OD}/comments", "comments.xml"),
                    (
                        "rId4",
                        "http://schemas.microsoft.com/office/2011/relationships/commentsExtended",
                        "commentsExtended.xml",
                    ),
                    (
                        "rId5",
                        "http://schemas.microsoft.com/office/2016/09/relationships/commentsIds",
                        "commentsIds.xml",
                    ),
                    (
                        "rId6",
                        "http://schemas.microsoft.com/office/2011/relationships/people",
                        "people.xml",
                    ),
                ]
                if annotated
                else []
            ),
        ),
        "word/styles.xml": WORD_STYLES,
        "word/header1.xml": HEADER if annotated else HEADER_WITHOUT_ANNOTATIONS,
    }
    removed: frozenset[str] = frozenset()
    if annotated:
        parts["word/comments.xml"] = WORD_COMMENTS
        parts["word/commentsExtended.xml"] = (
            f'{DECLARATION}<w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/'
            '2012/wordml"><w15:commentEx w15:paraId="1A2B3C4D" w15:done="0"/></w15:commentsEx>'
        )
        parts["word/commentsIds.xml"] = (
            f'{DECLARATION}<w16cid:commentsIds xmlns:w16cid="http://schemas.microsoft.com/office/'
            'word/2016/wordml/cid"><w16cid:commentId w16cid:paraId="1A2B3C4D" '
            'w16cid:durableId="12345678"/></w16cid:commentsIds>'
        )
        parts["word/people.xml"] = WORD_PEOPLE
        removed = frozenset(
            {
                "word/comments.xml",
                "word/commentsExtended.xml",
                "word/commentsIds.xml",
                "word/people.xml",
            }
        )
    return Sample(
        package(parts),
        removed,
        (
            "Quarterly report",
            "Visible body text.",
            "commented words",
            "DELETED ORIGINAL",
            "MOVED ORIGINAL",
            "Header",
            "Cell",
            "Old header",
        ),
    )


DOCUMENT_WITHOUT_ANNOTATIONS = (
    f"{DECLARATION}<w:document {WORD_ROOT}><w:body>"
    '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Quarterly report</w:t></w:r>'
    '</w:p><w:p><w:r><w:t xml:space="preserve">Visible body text. </w:t></w:r></w:p>'
    "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Header</w:t></w:r></w:p></w:tc></w:tr>"
    "<w:tr><w:tc><w:p><w:r><w:t>Cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    "<w:sectPr/></w:body></w:document>"
)
HEADER_WITHOUT_ANNOTATIONS = (
    f"{DECLARATION}<w:hdr {WORD_ROOT}><w:p><w:r><w:t>Old header</w:t></w:r></w:p></w:hdr>"
)


# --- PPTX ------------------------------------------------------------------------------------

PRESENTATIONML = "application/vnd.openxmlformats-officedocument.presentationml"


def pptx() -> Sample:
    slide = (
        f'{DECLARATION}<p:sld xmlns:a="{A}" xmlns:p="{P}" xmlns:r="{R}" xmlns:p188="{P188}">'
        "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Slide body</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld>"
        '<p:extLst><p:ext uri="{6950BFC3-D8DA-4A85-94F7-54DA5524770B}">'
        '<p188:commentRel r:id="rId3"/></p:ext></p:extLst></p:sld>'
    )
    legacy_comments = (
        f'{DECLARATION}<p:cmLst xmlns:p="{P}"><p:cm authorId="0" idx="1">'
        "<p:text>SECRET COMMENT</p:text></p:cm></p:cmLst>"
    )
    modern_comments = (
        f'{DECLARATION}<p188:cmLst xmlns:a="{A}" xmlns:p188="{P188}"><p188:cm id="{{1}}">'
        "<p188:txBody><a:p><a:r><a:t>SECRET COMMENT</a:t></a:r></a:p></p188:txBody></p188:cm>"
        "</p188:cmLst>"
    )
    parts = {
        "[Content_Types].xml": content_types(
            ("ppt/presentation.xml", f"{PRESENTATIONML}.presentation.main+xml"),
            ("ppt/slides/slide1.xml", f"{PRESENTATIONML}.slide+xml"),
            ("ppt/comments/comment1.xml", f"{PRESENTATIONML}.comments+xml"),
            (
                "ppt/comments/modernComment_100_1A2B.xml",
                "application/vnd.ms-powerpoint.comments+xml",
            ),
            ("ppt/commentAuthors.xml", f"{PRESENTATIONML}.commentAuthors+xml"),
            ("ppt/authors.xml", "application/vnd.ms-powerpoint.authors+xml"),
        ),
        "_rels/.rels": relationships(("rId1", f"{OD}/officeDocument", "ppt/presentation.xml")),
        "ppt/presentation.xml": (
            f'{DECLARATION}<p:presentation xmlns:p="{P}" xmlns:r="{R}">'
            '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst></p:presentation>'
        ),
        "ppt/_rels/presentation.xml.rels": relationships(
            ("rId2", f"{OD}/slide", "slides/slide1.xml"),
            ("rId3", f"{OD}/commentAuthors", "commentAuthors.xml"),
            (
                "rId4",
                "http://schemas.microsoft.com/office/2018/10/relationships/authors",
                "authors.xml",
            ),
        ),
        "ppt/slides/slide1.xml": slide,
        "ppt/slides/_rels/slide1.xml.rels": relationships(
            ("rId2", f"{OD}/comments", "../comments/comment1.xml"),
            (
                "rId3",
                "http://schemas.microsoft.com/office/2018/10/relationships/comments",
                "../comments/modernComment_100_1A2B.xml",
            ),
        ),
        "ppt/comments/comment1.xml": legacy_comments,
        "ppt/comments/modernComment_100_1A2B.xml": modern_comments,
        "ppt/commentAuthors.xml": (
            f'{DECLARATION}<p:cmAuthorLst xmlns:p="{P}"><p:cmAuthor id="0" name="Reviewer Name" '
            'initials="RN" lastIdx="1" clrIdx="0"/></p:cmAuthorLst>'
        ),
        "ppt/authors.xml": (
            f'{DECLARATION}<p188:authorLst xmlns:p188="{P188}"><p188:author id="{{1}}" '
            'name="Reviewer Name" initials="RN" userId="reviewer" providerId="None"/>'
            "</p188:authorLst>"
        ),
    }
    return Sample(
        package(parts),
        frozenset(
            {
                "ppt/comments/comment1.xml",
                "ppt/comments/modernComment_100_1A2B.xml",
                "ppt/commentAuthors.xml",
                "ppt/authors.xml",
            }
        ),
        ("Slide body",),
    )


# --- XLSX ------------------------------------------------------------------------------------

SPREADSHEETML = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def xlsx() -> Sample:
    parts = {
        "[Content_Types].xml": content_types(
            ("xl/workbook.xml", f"{SPREADSHEETML}.sheet.main+xml"),
            ("xl/worksheets/sheet1.xml", f"{SPREADSHEETML}.worksheet+xml"),
            ("xl/comments1.xml", f"{SPREADSHEETML}.comments+xml"),
            (
                "xl/threadedComments/threadedComment1.xml",
                "application/vnd.ms-excel.threadedcomments+xml",
            ),
            ("xl/persons/person.xml", "application/vnd.ms-excel.person+xml"),
        ),
        "_rels/.rels": relationships(("rId1", f"{OD}/officeDocument", "xl/workbook.xml")),
        "xl/workbook.xml": (
            f'{DECLARATION}<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
            '<sheet name="Budget" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": relationships(
            ("rId1", f"{OD}/worksheet", "worksheets/sheet1.xml"),
            (
                "rId2",
                "http://schemas.microsoft.com/office/2017/10/relationships/person",
                "persons/person.xml",
            ),
        ),
        "xl/worksheets/sheet1.xml": (
            f'{DECLARATION}<worksheet xmlns="{S}" xmlns:r="{R}"><sheetData><row r="1">'
            '<c r="A1" t="inlineStr"><is><t>Cell body</t></is></c></row></sheetData></worksheet>'
        ),
        "xl/worksheets/_rels/sheet1.xml.rels": relationships(
            ("rId1", f"{OD}/comments", "../comments1.xml"),
            (
                "rId2",
                "http://schemas.microsoft.com/office/2017/10/relationships/threadedComment",
                "../threadedComments/threadedComment1.xml",
            ),
        ),
        "xl/comments1.xml": (
            f'{DECLARATION}<comments xmlns="{S}"><authors><author>Reviewer Name</author></authors>'
            '<commentList><comment ref="A1" authorId="0"><text><r><t>SECRET COMMENT</t></r>'
            "</text></comment></commentList></comments>"
        ),
        "xl/threadedComments/threadedComment1.xml": (
            f'{DECLARATION}<ThreadedComments xmlns="http://schemas.microsoft.com/office/'
            'spreadsheetml/2018/threadedcomments"><threadedComment ref="A1" id="{1}" '
            'personId="{2}"><text>SECRET COMMENT</text></threadedComment></ThreadedComments>'
        ),
        "xl/persons/person.xml": (
            f'{DECLARATION}<personList xmlns="http://schemas.microsoft.com/office/spreadsheetml/'
            '2018/threadedcomments"><person displayName="Reviewer Name" id="{2}" '
            'userId="reviewer" providerId="None"/></personList>'
        ),
    }
    return Sample(
        package(parts),
        frozenset(
            {
                "xl/comments1.xml",
                "xl/threadedComments/threadedComment1.xml",
                "xl/persons/person.xml",
            }
        ),
        ("Cell body", "Budget"),
    )


SAMPLES: dict[str, Callable[[], Sample]] = {"docx": docx, "pptx": pptx, "xlsx": xlsx}


def rels_of(part: str) -> str:
    directory, name = posixpath.split(part)
    return posixpath.join(directory, "_rels", f"{name}.rels")


def source_of(rels: str) -> str:
    directory, name = posixpath.split(rels)
    return posixpath.join(posixpath.dirname(directory), name.removesuffix(".rels"))


def assert_consistent(parts: dict[str, bytes]) -> None:
    """Every relationship, content type and `r:` reference points to something that exists."""
    names = {name.lower() for name in parts}
    types = ET.fromstring(parts["[Content_Types].xml"])
    for override in types.iter(f"{{{CT}}}Override"):
        assert override.get("PartName", "").lstrip("/").lower() in names
    for name, data in parts.items():
        if not name.endswith(".rels"):
            continue
        source = source_of(name)
        assert source == "" or source.lower() in names, name
        ids = set()
        for rel in ET.fromstring(data).iter(f"{{{PKG_REL}}}Relationship"):
            ids.add(rel.get("Id"))
            target = posixpath.normpath(
                posixpath.join(posixpath.dirname(source), rel.get("Target", ""))
            )
            assert target.lower() in names, (name, target)
        if source:
            for element in ET.fromstring(parts[source]).iter():
                for key, value in element.attrib.items():
                    if key.startswith(f"{{{R}}}"):
                        assert value in ids, (source, element.tag, value)


@pytest.mark.parametrize("kind", list(SAMPLES))
def test_comments_and_suggestions_are_removed(kind: str) -> None:
    sample = SAMPLES[kind]()
    before = read_parts(sample.data)
    assert sample.removed <= set(before)
    assert any(secret.encode() in data for secret in SECRETS for data in before.values())

    after = read_parts(strip(sample.data))

    # The annotation parts, their own relationships and their content types are gone.
    assert not sample.removed & set(after)
    assert not {rels_of(part) for part in sample.removed} & set(after)
    assert_consistent(after)
    # Nothing a reviewer wrote survives anywhere in the package: comments, authors, insertions.
    for name, data in after.items():
        for secret in SECRETS:
            assert secret.encode() not in data, (name, secret)
    # No anchor nor revision mark is left in the body.
    for name, data in after.items():
        for marker in (
            b"commentRangeStart",
            b"commentRangeEnd",
            b"commentReference",
            b"commentRel",
            b"<w:ins",
            b"<w:del ",
            b"delText",
            b"<w:moveTo",
            b"<w:moveFrom",
        ):
            assert marker not in data, (name, marker)
    # The body is still there, suggested deletions restored as plain text.
    everything = b"".join(after.values())
    for text in sample.kept:
        assert text.encode() in everything, text


def paragraphs(document: bytes) -> list[tuple[str | None, str]]:
    root = ET.fromstring(document)
    result = []
    for paragraph in root.iter(f"{{{W}}}p"):
        style = paragraph.find(f"{{{W}}}pPr/{{{W}}}pStyle")
        text = "".join(t.text or "" for t in paragraph.iter(f"{{{W}}}t"))
        result.append((None if style is None else style.get(f"{{{W}}}val"), text))
    return result


def test_body_text_and_structure_are_kept() -> None:
    after = read_parts(strip(docx().data))
    document = after["word/document.xml"]
    # Headings, paragraphs and tables keep their order, their style and their text.
    assert paragraphs(document) == DOCUMENT_PARAGRAPHS
    root = ET.fromstring(document)
    assert len(root.findall(f".//{{{W}}}tbl/{{{W}}}tr")) == 2
    # The prefixes, the markup-compatibility declarations and `xml:space` are preserved: Word
    # and the readers still recognise the part.
    assert document.startswith(b"<?xml")
    assert b"<w:document " in document
    assert f'xmlns:w14="{W14}"'.encode() in document
    assert b'mc:Ignorable="w14"' in document
    assert b'w14:paraId="1A2B3C4D"' in document
    assert b'<w:t xml:space="preserve">Visible body text. </w:t>' in document
    assert paragraphs(after["word/header1.xml"]) == [(None, "Old header")]
    # The parts that carry no annotation are untouched.
    before = read_parts(docx().data)
    assert after["word/styles.xml"] == before["word/styles.xml"]
    assert after["_rels/.rels"] == before["_rels/.rels"]
    # A package without any annotation comes back with the same parts, byte for byte.
    clean = docx(annotated=False)
    assert read_parts(strip(clean.data)) == read_parts(clean.data)
    for kind in ("pptx", "xlsx"):
        parts = read_parts(strip(SAMPLES[kind]().data))
        body = next(name for name in parts if name.endswith(("slide1.xml", "sheet1.xml")))
        assert ET.fromstring(parts[body]).tag in (f"{{{P}}}sld", f"{{{S}}}worksheet")


def replace_part(sample: Sample, name: str, text: str) -> bytes:
    parts = {key: value.decode() for key, value in read_parts(sample.data).items()}
    parts[name] = text
    return package(parts)


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        pytest.param(lambda: b"not a zip package", "unreadable", id="pas_un_paquet"),
        pytest.param(lambda: b"PK\x03\x04" + b"\x00" * 40, "unreadable", id="paquet_tronque"),
        pytest.param(
            lambda: package({"word/document.xml": DOCUMENT}), "unreadable", id="sans_content_types"
        ),
        pytest.param(
            lambda: replace_part(docx(), "word/document.xml", f"{DECLARATION}<w:document"),
            "unreadable",
            id="xml_invalide",
        ),
        pytest.param(
            lambda: replace_part(
                docx(),
                "word/document.xml",
                f'{DECLARATION}<!DOCTYPE d [<!ENTITY a "aaaaaaaaaa">]>'
                f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p>'
                "</w:body></w:document>",
            ),
            "dangerous_content",
            id="dtd",
        ),
        pytest.param(
            lambda: replace_part(
                docx(),
                "word/_rels/document.xml.rels",
                f'{DECLARATION}<!DOCTYPE r SYSTEM "http://example.invalid/r.dtd">'
                f'<Relationships xmlns="{PKG_REL}"/>',
            ),
            "dangerous_content",
            id="dtd_externe",
        ),
    ],
)
def test_invalid_package_is_a_read_error(make: Callable[[], bytes], reason: str) -> None:
    with pytest.raises(ReadError) as caught:
        strip(make())
    assert caught.value.reason == reason
    # A closed reason, never the library's exception: nothing is chained.
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None or caught.value.__suppress_context__
