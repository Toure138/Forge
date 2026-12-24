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
"""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal
from uuid import UUID

from app.schemas.search import Citation, PassageAddress

if TYPE_CHECKING:  # a plain dataclass; its module needs the database, this one must not
    from app.services.search import Passage

MAX_MARKER_LENGTH: Final = 40
NOT_FOUND: Final = "[NOT_FOUND]"

# A marker, with the blanks before it on the same line (removed with a removed marker).
_MARKER: Final = re.compile(rf"[ \t]*\[([^\[\]\r\n]{{1,{MAX_MARKER_LENGTH}}})\]")
_SHORT_ID: Final = re.compile(r"[0-9a-f]{8}", re.IGNORECASE)
_NUMBER: Final = re.compile(r"[0-9]{1,3}")
# Between the elements of a list of candidates: a comma, with blanks around it or not.
_LIST_SEPARATOR: Final = re.compile(r"[ \t]*,[ \t]*")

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


def strip_citation_markers(text: str) -> str:
    """`text` without its candidate citations (and the blanks just before them): the past
    answers sent back to the model carry no marker, which could point to another passage."""
    return _MARKER.sub(lambda m: "" if is_candidate(m.group(1)) else m.group(0), text).strip()


def _not_found_body(draft: str) -> str | None:
    """The text after `[NOT_FOUND]` when the draft starts with it, else None."""
    body = draft.lstrip()
    if body[: len(NOT_FOUND)].upper() == NOT_FOUND:
        return body[len(NOT_FOUND) :]
    return None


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
    not_found = _not_found_body(draft)
    if not_found is not None:
        removed = sum(len(candidates(m.group(1))) for m in _MARKER.finditer(not_found))
        return VerifiedAnswer(strip_citation_markers(not_found), "not_found", [], removed)

    by_id = _by_short_id(provided)
    numbers: dict[UUID, int] = {}
    citations: list[Citation] = []
    removed = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal removed
        elements = candidates(match.group(1))
        if not elements:
            return match.group(0)
        shown: list[int] = []  # the numbers of this marker, each once, in order
        for element in elements:
            passage = by_id.get(element.lower())
            if passage is None or passage.chunk_id not in still_citable:
                removed += 1
                continue
            if passage.chunk_id not in numbers:
                numbers[passage.chunk_id] = len(numbers) + 1
                citations.append(citation_of(numbers[passage.chunk_id], passage))
            if numbers[passage.chunk_id] not in shown:
                shown.append(numbers[passage.chunk_id])
        if not shown:
            return ""
        blanks = match.group(0)[: match.group(0).index("[")]
        return blanks + "".join(f"[{n}]" for n in shown)

    answer = _MARKER.sub(replace, draft).strip()
    if not citations:
        return VerifiedAnswer("", "no_source", [], removed)
    return VerifiedAnswer(answer, "answered", citations, removed)
