"""Citations of the RAG agent, checked without any model (spec 004; plan P12, « Vérification des
citations », R5, R6, RP10; FR-44, FR-45, AC-42, AC-52, AC-53).

A passage given to the model has a short id: the first 8 hexadecimal characters of its chunk's
UUID. The model cites it in square brackets, `[a1b2c3d4]`. A marker is a bracketed text of at
most 40 characters on one line; it is a candidate citation when it has the form of a short id
(case ignored) or of a number of 1 to 3 digits (a frequent form with models). Since T049, a
marker may also hold a LIST of such candidates separated by commas (and blanks),
`[a1b2c3d4, e5f6a7b8]`: each element is checked on its own, with exactly the same rules, and the
bounds (40 characters, one line) apply to the whole pair of brackets. Any other bracketed text
(« [sic] », the text of a Markdown link, a list with one element that is not a candidate or an
empty element) is left as text, whole (RP10).

`verify_citations` is pure (no model, no database; the graph asks the database which passages are
still citable, and passes the answer in):

1. a draft that starts with `[NOT_FOUND]` (blanks and case ignored) is the model saying it does
   not find the answer: the marker and every candidate are removed, the text is kept as is,
   outcome `not_found` (R6);
2. otherwise a candidate is kept only if it is the short id of ONE passage provided for this
   question (two provided passages with the same short id: removed, never a guess) and that
   passage is still citable (it exists, its document is `indexed`, its base is readable: AC-42);
   every other candidate is removed and counted, each time it appears (AC-52);
3. the kept citations are renumbered `[1]`, `[2]`… in order of first appearance (a passage cited
   twice keeps its number); a list comes out as one marker per kept citation, `[1][2]` (the form
   of consecutive single markers: one pattern for the interface), each passage once per list, and
   disappears with the blanks before it when none of its elements is kept;
4. no citation kept: outcome `no_source` and an empty answer (the interface shows « Je n'ai pas
   trouvé de source vérifiable pour répondre à cette question », FR-45); else `answered`.

In a code or a formula (`zones.read_zones`; spec 025, FR-22), brackets are part of it: a number, an
invented id, any other text stays, and is not counted. Only a marker that holds the short id of a
provided passage is a citation: it leaves the code, and its number is written just after it, on a
line of its own for a block, which is closed first if it was not.

What is shown keeps one rule: every number in brackets outside of the codes and of the formulas was
written here, since the interface makes a button of it. The answer is read again to check it; in
doubt, the draft is checked without any zone, as if it held no code. A marker that the removal of
another one puts together (`[[7]1]`) is removed too.
"""

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal
from uuid import UUID

from app.agents.rag.zones import Zone, end_of_line, read_zones
from app.schemas.search import Citation, PassageAddress

if TYPE_CHECKING:  # a plain dataclass; its module needs the database, this one must not
    from app.services.search import Passage

MAX_MARKER_LENGTH: Final = 40
NOT_FOUND: Final = "[NOT_FOUND]"
ABOUT: Final = "[ABOUT]"  # spec 061: the question is about the assistant, which Forge introduces

# A marker, with the blanks before it on the same line (removed with a removed marker).
# Never tried from the middle of blanks: a long line of them would take minutes.
_MARKER: Final = re.compile(rf"(?<![ \t])[ \t]*\[([^\[\]\r\n]{{1,{MAX_MARKER_LENGTH}}})\]")
_SHORT_ID: Final = re.compile(r"[0-9a-f]{8}", re.IGNORECASE)
# With its zeros: `[0001]` would be read as 1.
_NUMBER: Final = re.compile(r"0*[0-9]{1,3}")
# Between the elements of a list of candidates: a comma, with blanks around it or not.
_LIST_SEPARATOR: Final = re.compile(r"[ \t]*,[ \t]*")
# What a removed marker had just before and just after it, in the same pair of brackets.
_OPENED: Final = re.compile(rf"\[([^\[\]\r\n]{{0,{MAX_MARKER_LENGTH}}})\Z")
_CLOSED: Final = re.compile(rf"([^\[\]\r\n]{{0,{MAX_MARKER_LENGTH}}})\]")

Outcome = Literal["answered", "not_found", "no_source"]


@dataclass(frozen=True)
class VerifiedAnswer:
    """The answer to show, its outcome, its citations (numbered from 1) and the number of
    candidate citations removed."""

    answer: str
    outcome: Outcome
    citations: list[Citation]
    citations_removed: int

    @property
    def citations_kept(self) -> int:
        return len(self.citations)


def short_id(chunk_id: UUID) -> str:
    """The id a passage is shown and cited with: 8 hexadecimal characters of its UUID."""
    return chunk_id.hex[:8]


def _is_single_candidate(element: str) -> bool:
    return bool(_SHORT_ID.fullmatch(element) or _NUMBER.fullmatch(element))


def candidates(label: str) -> list[str]:
    """The candidate citations of the text between brackets, in order (repeats kept): one for a
    single candidate, several for a list of them separated by commas; none when any element is
    not a candidate (the whole marker is then ordinary text)."""
    elements = _LIST_SEPARATOR.split(label)
    if all(_is_single_candidate(element) for element in elements):
        return elements
    return []


def is_candidate(label: str) -> bool:
    """Whether the text between brackets has the form of a citation (or of a list of them)."""
    return bool(candidates(label))


def number_marker(n: int) -> str:
    """How the server writes the number of a source: the interface makes a button of it."""
    return f"[{n}]"


def strip_citation_markers(text: str) -> str:
    """`text` without its candidate citations (and the blanks just before them): the past
    answers sent back to the model carry no marker, which could point to another passage. Their
    codes and their formulas stay as they are."""
    return _checked(text, {}, ()).answer


def _not_found_body(draft: str) -> str | None:
    """The text after `[NOT_FOUND]` when the draft starts with it, else None."""
    body = draft.lstrip()
    if body[: len(NOT_FOUND)].upper() == NOT_FOUND:
        return body[len(NOT_FOUND) :]
    return None


def asks_about(draft: str) -> bool:
    """The model says that the question is about the assistant (spec 061)."""
    return draft.lstrip()[: len(ABOUT)].upper() == ABOUT


def _by_short_id(provided: Sequence["Passage"]) -> dict[str, "Passage"]:
    """The provided passages by short id; a short id shared by two of them maps to nothing."""
    found: dict[str, Passage] = {}
    shared: set[str] = set()
    for passage in provided:
        key = short_id(passage.chunk_id)
        if key in found and found[key].chunk_id != passage.chunk_id:
            shared.add(key)
        found.setdefault(key, passage)
    return {key: passage for key, passage in found.items() if key not in shared}


def cited_chunk_ids(draft: str, provided: Sequence["Passage"]) -> list[UUID]:
    """The provided passages that `draft` cites, once each, in order of first appearance: what
    the graph asks the database about (`still_citable`). None for a `[NOT_FOUND]` draft."""
    if _not_found_body(draft) is not None:
        return []
    by_id = _by_short_id(provided)
    cited: dict[UUID, None] = {}
    for match in _MARKER.finditer(draft):
        for element in candidates(match.group(1)):
            passage = by_id.get(element.lower())
            if passage is not None:
                cited.setdefault(passage.chunk_id)
    return list(cited)


def citation_of(n: int, passage: "Passage") -> Citation:
    return Citation(
        n=n,
        chunk_id=passage.chunk_id,
        document_id=passage.document_id,
        document_name=passage.document_name,
        knowledge_base_id=passage.knowledge_base_id,
        attachment=passage.attachment,
        address=PassageAddress.model_validate(
            {
                "location_kind": passage.location_kind,
                "page_start": passage.page_start,
                "page_end": passage.page_end,
                "heading_path": passage.heading_path,
            }
        ),
        text=passage.text,
        drive_path=passage.drive_path,
    )


def verify_citations(
    draft: str, provided: Sequence["Passage"], still_citable: Collection[UUID]
) -> VerifiedAnswer:
    """The answer to show for the model's `draft` (module docstring). `provided` is the passages
    given to the model for this question, `still_citable` the chunk ids still citable now."""
    by_id = _by_short_id(provided)
    not_found = _not_found_body(draft)
    if not_found is not None:
        checked = _checked(not_found, by_id, ())  # nothing is cited: no number
        return VerifiedAnswer(checked.answer, "not_found", [], checked.removed)
    checked = _checked(draft, by_id, still_citable)
    if not checked.citations:
        return VerifiedAnswer("", "no_source", [], checked.removed)
    return VerifiedAnswer(checked.answer, "answered", checked.citations, checked.removed)


def _checked(
    draft: str, by_id: Mapping[str, "Passage"], still_citable: Collection[UUID]
) -> "_Check":
    """`draft` checked with its codes and its formulas, or without them when what is written then
    could be read in another way (module docstring)."""
    zones = read_zones(draft)
    if zones:
        check = _Check(draft, zones, by_id, still_citable)
        if check.is_sure():
            return check
    return _Check(draft, [], by_id, still_citable)


class _Check:
    """One reading of a draft: `answer`, what is left of it; its `citations`, numbered; how many
    candidates were `removed`."""

    def __init__(
        self,
        draft: str,
        zones: Sequence[Zone],
        by_id: Mapping[str, "Passage"],
        still_citable: Collection[UUID],
    ) -> None:
        self.citations: list[Citation] = []
        self.removed = 0
        self._by_id, self._still_citable = by_id, still_citable
        self._numbers: dict[UUID, int] = {}
        self._out: list[str] = []  # character by character: its end is read and cut
        self._written: list[int] = []  # where the numbers of the server start in it

        at = 0
        for zone in zones:
            self._text(draft[at : zone.start])
            self._zone(draft, zone)
            at = zone.end
        self._text(draft[at:])
        written = "".join(self._out)
        self.answer = written.strip()
        self._cut = len(written) - len(written.lstrip())

    def is_sure(self) -> bool:
        """Read again, the answer has every number of the server outside of its codes and formulas,
        and no other candidate there."""
        starts = [start - self._cut for start in self._written]
        zones = read_zones(self.answer)
        candidate = (m.start(1) - 1 for m in _MARKER.finditer(self.answer) if is_candidate(m[1]))
        outside = _outside(candidate, zones)
        return set(starts).issuperset(outside) and len(_outside(starts, zones)) == len(starts)

    def _numbers_of(self, elements: Sequence[str]) -> list[int]:
        """The numbers of one marker, each once, in order; the elements without any are counted."""
        shown: list[int] = []
        for element in elements:
            passage = self._by_id.get(element.lower())
            if passage is None or passage.chunk_id not in self._still_citable:
                self.removed += 1
                continue
            if passage.chunk_id not in self._numbers:
                self._numbers[passage.chunk_id] = len(self._numbers) + 1
                self.citations.append(citation_of(self._numbers[passage.chunk_id], passage))
            if self._numbers[passage.chunk_id] not in shown:
                shown.append(self._numbers[passage.chunk_id])
        return shown

    def _write(self, numbers: Sequence[int]) -> None:
        for n in numbers:
            self._written.append(len(self._out))
            self._out.extend(number_marker(n))

    def _remove_blanks(self) -> None:
        while self._out and self._out[-1] in " \t":
            self._out.pop()

    # --- outside of the zones ---

    def _text(self, text: str) -> None:
        at = 0
        while (marker := _MARKER.search(text, at)) is not None:
            self._out.extend(text[at : marker.start(1) - 1])
            at = marker.end()
            elements = candidates(marker[1])
            if not elements:
                self._out.extend(f"[{marker[1]}]")
                continue
            shown = self._numbers_of(elements)
            self._write(shown)
            if not shown:
                self._remove_blanks()
                at = self._remove_joined(text, at)
        self._out.extend(text[at:])

    def _remove_joined(self, text: str, at: int) -> int:
        """A marker was removed before `text[at]`: another one that this puts together goes too.
        Where the reading goes on."""
        while True:
            opened = _OPENED.search("".join(self._out[-MAX_MARKER_LENGTH - 1 :]))
            closed = _CLOSED.match(text, at)
            if opened is None or closed is None:
                return at
            elements = candidates(opened[1] + closed[1])
            if not elements:
                return at
            self.removed += len(elements)
            del self._out[-len(opened[0]) :]
            self._remove_blanks()
            at = closed.end()

    # --- a code or a formula ---

    def _zone(self, draft: str, zone: Zone) -> None:
        shown: list[int] = []

        def replace(marker: re.Match[str]) -> str:
            elements = candidates(marker[1])
            if not any(element.lower() in self._by_id for element in elements):
                return marker[0]
            shown.extend(n for n in self._numbers_of(elements) if n not in shown)
            return ""

        content_start, content_end = zone.start + zone.opening, zone.end - zone.closing
        opening = _MARKER.sub(replace, draft[zone.start : content_start])
        content = _MARKER.sub(replace, draft[content_start:content_end])
        before = draft[zone.start : content_end]
        if opening + content != before and not content.strip(" \t\r\n>"):
            if not shown:
                self._remove_blanks()
            self._write(shown)  # nothing but references: they take its place
            return
        self._out.extend(opening + content + draft[content_end : zone.end])
        if shown and zone.kind == "block":
            self._write_after_block(draft, zone, shown)
        else:
            self._write(shown)

    def _write_after_block(self, draft: str, zone: Zone, shown: Sequence[int]) -> None:
        """The numbers as a paragraph of their own, in the list or the quotation of the block."""
        margin = re.sub(r"[^>\t]", " ", zone.before)
        empty_line = margin.rstrip()
        if not zone.closing:
            if self._out[-1] not in "\r\n":
                self._out.append("\n")
            first_line = draft[zone.start : zone.start + zone.opening]
            mark = first_line[0]
            size = len(first_line) - len(first_line.lstrip(mark))
            self._out.extend(margin + mark * size)
        self._out.extend(f"\n{empty_line}\n{margin}")
        self._write(shown)
        _, following = end_of_line(draft, zone.end)
        end, _ = end_of_line(draft, following)
        if draft[following:end].strip(" \t>"):
            self._out.extend(f"\n{empty_line}")


def _outside(places: Iterable[int], zones: Sequence[Zone]) -> list[int]:
    """Those of `places`, in order, that are in no zone."""
    outside, following = [], 0
    for place in places:
        while following < len(zones) and zones[following].end <= place:
            following += 1
        if following == len(zones) or place < zones[following].start:
            outside.append(place)
    return outside
