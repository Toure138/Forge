"""Comments and suggestions removed from the OOXML exports of Drive (spec 006, plan P10; FR-34,
AC-32).

`strip(package)` runs in the reading child, after the prechecks of the 004 (`archive_limits`), on
a DOCX, PPTX or XLSX exported from a Google native file, before Docling reads it. It returns the
same package without what reviewers added on top of the body:

- the comment parts: Word comments and their extensions, `people.xml`; PowerPoint legacy and
  modern comments, comment authors; Excel comments, threaded comments and persons. They are found
  by the type of the relationship that points to them, and by their usual names;
- the relationships to them, their own `_rels`, their `[Content_Types].xml` overrides, and the
  elements of the source part that reference a removed relationship (`p188:commentRel r:id`);
- in the Word parts: the comment anchors (`w:commentRangeStart`, `w:commentRangeEnd`,
  `w:commentReference`), the suggested insertions with their content (`w:ins`, `w:moveTo`) and the
  move range marks; the suggested deletions (`w:del`, `w:moveFrom`) are unwrapped and their text
  restored (`w:delText` → `w:t`, `w:delInstrText` → `w:instrText`): the text reads as before the
  suggestions.

Only the parts it changes are rewritten; every other part is copied as it was. The rewritten
parts keep their namespace prefixes (all declared on the root), so that `mc:Ignorable` still
names declared prefixes. A part with a document type declaration (forbidden by OPC, and the door
to entity expansion) is `dangerous_content`; any other failure is `unreadable`: a `ReadError` of
the closed list, never the library's exception. Entries are read through `zipfile`, which never
returns more than their declared size, already bounded by the prechecks. Pure: bytes in, bytes
out, no file, no network; no dependency beyond the standard library.
"""

import io
import posixpath
import re
import zipfile
from collections.abc import Callable
from typing import Final, Literal
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from xml.parsers import expat

from app.ingestion.reader import ReadError

_XML_NS: Final = "http://www.w3.org/XML/1998/namespace"
_PACKAGE_RELATIONSHIPS: Final = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT_TYPES: Final = "http://schemas.openxmlformats.org/package/2006/content-types"
# Transitional and strict namespaces.
_RELATIONSHIP_ATTRIBUTES: Final = frozenset(
    {
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "http://purl.oclc.org/ooxml/officeDocument/relationships",
    }
)
_WORD: Final = frozenset(
    {
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    }
)

# Last segment of the relationship types that point to annotations, lower case: Word
# (`comments`, `commentsExtended`, `commentsIds`, `commentsExtensible`, `people`), PowerPoint
# (`comments`, `commentAuthors`, modern `authors`) and Excel (`comments`, `threadedComment`,
# `person`), transitional, strict and Microsoft extensions alike.
_ANNOTATION_RELATIONSHIPS: Final = frozenset(
    {
        "comments",
        "commentsextended",
        "commentsids",
        "commentsextensible",
        "people",
        "commentauthors",
        "authors",
        "threadedcomment",
        "person",
    }
)
# The usual names of the same parts, lower case, in case no relationship points to them.
_ANNOTATION_PARTS: Final = re.compile(
    r"word/(comments[^/]*|people)\.xml"
    r"|ppt/comments/[^/]+|ppt/(commentauthors|authors)\.xml"
    r"|xl/comments[^/]*\.xml|xl/threadedcomments/[^/]+|xl/persons/[^/]+"
)

_WORD_DROPPED: Final = frozenset(
    {
        "commentRangeStart",
        "commentRangeEnd",
        "commentReference",
        "ins",
        "moveTo",
        "moveFromRangeStart",
        "moveFromRangeEnd",
        "moveToRangeStart",
        "moveToRangeEnd",
    }
)
_WORD_UNWRAPPED: Final = frozenset({"del", "moveFrom"})
_WORD_RENAMED: Final = {"delText": "t", "delInstrText": "instrText"}

_Action = Literal["keep", "drop", "unwrap"]


class _DocumentTypeDeclaration(Exception):
    """A part declares a document type: refused before any entity is defined or expanded."""


def strip(package: bytes) -> bytes:
    """The package without its comments and suggestions (see the module docstring)."""
    try:
        return _strip(package)
    except ReadError:
        raise
    except (_DocumentTypeDeclaration, RecursionError):
        raise ReadError("dangerous_content") from None
    except Exception:  # any unreadable package or part: a closed reason, never the library's
        raise ReadError("unreadable") from None


def _strip(package: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        infos = source.infolist()
        by_name = {info.filename.lower(): info for info in infos}
        if "[content_types].xml" not in by_name:
            raise ReadError("unreadable")

        def parse(name: str) -> tuple[ET.Element, list[tuple[str, str]]]:
            return _parse(source.read(by_name[name]))

        relationships = {name: parse(name) for name in by_name if name.endswith(".rels")}

        # 1. The annotation parts, by relationship type and by name, and their own `_rels`.
        removed = {name for name in by_name if _ANNOTATION_PARTS.fullmatch(name)}
        for rels, (root, _) in relationships.items():
            origin = _source_of(rels)
            for relationship in _relationships(root):
                if _is_annotation(relationship):
                    removed.add(_target_of(origin, relationship))
        removed |= {_rels_of(name) for name in removed}
        removed &= by_name.keys()

        rewritten: dict[str, bytes] = {}
        removed_ids: dict[str, set[str]] = {}

        # 2. The relationships to them.
        for rels, (root, declarations) in relationships.items():
            if rels in removed:
                continue
            origin = _source_of(rels)
            ids: set[str] = set()

            def action(element: ET.Element, origin: str = origin, ids: set[str] = ids) -> _Action:
                if element.tag != f"{{{_PACKAGE_RELATIONSHIPS}}}Relationship":
                    return "keep"
                if _is_annotation(element) or _target_of(origin, element) in removed:
                    ids.add(element.get("Id", ""))
                    return "drop"
                return "keep"

            if _rewrite(root, action):
                rewritten[rels] = _serialize(root, declarations)
                removed_ids[origin] = ids

        # 3. Their content types.
        types, declarations = parse("[content_types].xml")

        def drop_override(element: ET.Element) -> _Action:
            if element.tag == f"{{{_CONTENT_TYPES}}}Override":
                part = unquote(element.get("PartName", "")).lstrip("/").lower()
                if part in removed:
                    return "drop"
            return "keep"

        if _rewrite(types, drop_override):
            rewritten["[content_types].xml"] = _serialize(types, declarations)

        # 4. The references to removed relationships, and the anchors and revisions of Word.
        for name in by_name:
            if name in removed or name in rewritten or not name.endswith(".xml"):
                continue
            ids = removed_ids.get(name, set())
            word = name.startswith("word/")
            if not ids and not word:
                continue
            root, declarations = parse(name)
            changed = False
            if ids:
                changed |= _rewrite(root, _references(ids))
            if word:
                changed |= _rewrite(root, _word_revision)
            if changed:
                rewritten[name] = _serialize(root, declarations)

        # 5. The new package: the same entries, in the same order, minus the removed ones.
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
            for info in infos:
                key = info.filename.lower()
                if key in removed:
                    continue
                data = rewritten[key] if key in rewritten else source.read(info)
                entry = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                target.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
        return output.getvalue()


# --- Parts and relationships ------------------------------------------------------------------


def _relationships(root: ET.Element) -> list[ET.Element]:
    return [child for child in root if child.tag == f"{{{_PACKAGE_RELATIONSHIPS}}}Relationship"]


def _is_annotation(relationship: ET.Element) -> bool:
    kind = relationship.get("Type", "").rstrip("/").rsplit("/", 1)[-1].lower()
    return kind in _ANNOTATION_RELATIONSHIPS


def _source_of(rels: str) -> str:
    """`word/_rels/document.xml.rels` → `word/document.xml`; `_rels/.rels` → `` (the package)."""
    directory, name = posixpath.split(rels)
    return posixpath.join(posixpath.dirname(directory), name.removesuffix(".rels"))


def _rels_of(part: str) -> str:
    directory, name = posixpath.split(part)
    return posixpath.join(directory, "_rels", f"{name}.rels")


def _target_of(origin: str, relationship: ET.Element) -> str:
    """The part a relationship points to, lower case (OPC names ignore case); an external
    target (a URL) is never a part of the package."""
    if relationship.get("TargetMode") == "External":
        return ""
    target = unquote(relationship.get("Target", ""))
    if target.startswith("/"):
        path = target[1:]
    else:
        path = posixpath.join(posixpath.dirname(origin), target)
    return posixpath.normpath(path).lower()


def _references(ids: set[str]) -> Callable[[ET.Element], _Action]:
    def action(element: ET.Element) -> _Action:
        for key, value in element.attrib.items():
            if _namespace(key) in _RELATIONSHIP_ATTRIBUTES and value in ids:
                return "drop"
        return "keep"

    return action


def _word_revision(element: ET.Element) -> _Action:
    namespace = _namespace(element.tag)
    if namespace not in _WORD:
        return "keep"
    local = element.tag.rsplit("}", 1)[-1]
    if local in _WORD_DROPPED:
        return "drop"
    if local in _WORD_UNWRAPPED:
        return "unwrap"
    renamed = _WORD_RENAMED.get(local)
    if renamed is not None:
        element.tag = f"{{{namespace}}}{renamed}"
    return "keep"


def _namespace(name: str) -> str:
    return name[1:].split("}", 1)[0] if name.startswith("{") else ""


# --- Tree rewriting ---------------------------------------------------------------------------


def _rewrite(parent: ET.Element, action: Callable[[ET.Element], _Action]) -> bool:
    """Apply `action` to every descendant, depth first: drop it (its tail text stays), unwrap it
    (its children take its place) or keep it. Whether anything changed."""
    changed = False
    children: list[ET.Element] = []
    for child in list(parent):
        tag = child.tag
        decision = action(child)
        changed |= child.tag != tag
        if decision == "drop":
            _append_text(parent, children, child.tail)
            changed = True
            continue
        changed |= _rewrite(child, action)
        if decision == "unwrap":
            _append_text(parent, children, child.text)
            children.extend(child)
            _append_text(parent, children, child.tail)
            changed = True
            continue
        children.append(child)
    if changed:
        parent[:] = children
    return changed


def _append_text(parent: ET.Element, children: list[ET.Element], text: str | None) -> None:
    if not text:
        return
    if children:
        children[-1].tail = (children[-1].tail or "") + text
    else:
        parent.text = (parent.text or "") + text


# --- Parsing and serialisation ----------------------------------------------------------------


def _parse(data: bytes) -> tuple[ET.Element, list[tuple[str, str]]]:
    """A part as an `ElementTree`, with the namespace declarations in document order. Expat is
    driven directly: it reports the prefixes (which `ElementTree` forgets) and lets a document
    type declaration be refused before anything in it is read."""
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    declarations: list[tuple[str, str]] = []
    stack: list[ET.Element] = []
    roots: list[ET.Element] = []
    closed: list[ET.Element | None] = [None]  # the last element closed in the current one

    def refuse(*_: object) -> None:
        raise _DocumentTypeDeclaration

    def declare(prefix: str | None, uri: str) -> None:
        declarations.append((prefix or "", uri))

    def start(name: str, attributes: dict[str, str]) -> None:
        element = ET.Element(_clark(name), {_clark(k): v for k, v in attributes.items()})
        if stack:
            stack[-1].append(element)
        else:
            roots.append(element)
        stack.append(element)
        closed[0] = None

    def end(_: str) -> None:
        closed[0] = stack.pop()

    def characters(text: str) -> None:
        if not stack:
            return
        last = closed[0]
        if last is not None:
            last.tail = (last.tail or "") + text
        else:
            stack[-1].text = (stack[-1].text or "") + text

    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.StartNamespaceDeclHandler = declare
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters
    parser.Parse(data, True)
    if len(roots) != 1:
        raise ValueError("not one root element")
    return roots[0], declarations


def _clark(name: str) -> str:
    """`uri local` (expat) → `{uri}local` (ElementTree)."""
    uri, separator, local = name.partition(" ")
    return f"{{{uri}}}{local}" if separator else name


def _serialize(root: ET.Element, declarations: list[tuple[str, str]]) -> bytes:
    """The part back to UTF-8, with its original prefixes, all declared on the root."""
    element_prefixes: dict[str, str] = {}
    attribute_prefixes: dict[str, str] = {}
    used: set[str] = set()
    for prefix, uri in declarations:
        if prefix in used:
            continue  # the same prefix bound again to another namespace deeper: renamed below
        if uri not in element_prefixes:
            element_prefixes[uri] = prefix
            used.add(prefix)
        if prefix and uri not in attribute_prefixes:
            attribute_prefixes[uri] = prefix
            used.add(prefix)

    def new_prefix() -> str:
        number = 0
        while f"ns{number}" in used:
            number += 1
        used.add(f"ns{number}")
        return f"ns{number}"

    def qualified(name: str, attribute: bool) -> str:
        if not name.startswith("{"):
            return name
        uri, local = name[1:].split("}", 1)
        if uri == _XML_NS:
            return f"xml:{local}"
        prefixes = attribute_prefixes if attribute else element_prefixes
        prefix = prefixes.get(uri)
        if prefix is None:
            prefix = attribute_prefixes.get(uri) or new_prefix()
            prefixes[uri] = prefix
            if not attribute and uri not in attribute_prefixes:
                attribute_prefixes[uri] = prefix
        return f"{prefix}:{local}" if prefix else local

    body: list[str] = []

    def write(element: ET.Element) -> None:
        tag = qualified(element.tag, attribute=False)
        body.append(f"<{tag}")
        for key, value in element.attrib.items():
            body.append(f' {qualified(key, attribute=True)}="{_escape_attribute(value)}"')
        if len(element) or element.text:
            body.append(">")
            if element.text:
                body.append(_escape_text(element.text))
            for child in element:
                write(child)
            body.append(f"</{tag}>")
        else:
            body.append("/>")
        if element.tail:
            body.append(_escape_text(element.tail))

    write(root)
    bindings = {
        (prefix, uri)
        for mapping in (element_prefixes, attribute_prefixes)
        for uri, prefix in mapping.items()
    }
    xmlns = "".join(
        f' xmlns="{_escape_attribute(uri)}"'
        if not prefix
        else f' xmlns:{prefix}="{_escape_attribute(uri)}"'
        for prefix, uri in sorted(bindings, key=lambda binding: _order(binding, declarations))
    )
    opening = body[0]
    body[0] = opening + xmlns
    header = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    return (header + "".join(body)).encode("utf-8")


def _order(binding: tuple[str, str], declarations: list[tuple[str, str]]) -> tuple[int, str]:
    """Declarations in their original order, the generated ones after."""
    try:
        return declarations.index(binding), binding[0]
    except ValueError:
        return len(declarations), binding[0]


def _escape_text(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _escape_attribute(value: str) -> str:
    return (
        _escape_text(value)
        .replace('"', "&quot;")
        .replace("\t", "&#9;")
        .replace("\n", "&#10;")
        .replace("\r", "&#13;")
    )
