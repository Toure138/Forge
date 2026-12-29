"""The page that a person shares with the browser copilot (spec 042; plan P5; FR-10, FR-14).

An untrusted text, that comes with one question and is never kept: neither in the state of a graph,
nor in a memory, nor in a table. Its passages have ids made for this run, so that the model can
cite them, and a document of their own, `PAGE_DOCUMENT`, that no database holds: a page has no
document, no base and no rights to check again.
"""

from dataclasses import dataclass
from typing import Final
from uuid import UUID, uuid4

from app.services.search import Passage

PASSAGE_LENGTH: Final = 1_500
PAGE_DOCUMENT: Final = UUID(int=0)

# Where a passage may end, the best first; the separator stays with what it ends.
_ENDS: Final = ("\n\n", "\n", ". ", " ")


@dataclass(frozen=True)
class SharedPage:
    site: str
    title: str
    passages: tuple[Passage, ...]
    # No base was chosen: nothing to search.
    alone: bool


def split_page(text: str) -> list[str]:
    """`text` in pieces of at most `PASSAGE_LENGTH` characters, cut at the end of a paragraph, of a
    line, of a sentence or of a word when there is one in its second half. Put together, they are
    `text`."""
    pieces = []
    while len(text) > PASSAGE_LENGTH:
        at = PASSAGE_LENGTH
        for end in _ENDS:
            found = text.rfind(end, PASSAGE_LENGTH // 2, PASSAGE_LENGTH)
            if found != -1:
                at = found + len(end)
                break
        pieces.append(text[:at])
        text = text[at:]
    pieces.append(text)
    return pieces


def shared_page(*, site: str, title: str, text: str, alone: bool) -> SharedPage:
    passages = tuple(
        Passage(
            chunk_id=uuid4(),
            document_id=PAGE_DOCUMENT,
            document_name=title or site,
            knowledge_base_id=None,
            text=piece,
            heading_path=[],
            page_start=None,
            page_end=None,
            location_kind="none",
            embedding_model="",
            score=0.0,
        )
        for piece in split_page(text)
        if piece.strip()
    )
    return SharedPage(site, title, passages, alone)
