"""The mark that follows every result of a Mission (spec 033, FR-21, FR-22; ADR-0026, point 4).

It says whether the result comes from private data, and of which level. A result takes the strictest
mark of all that made it; a mark never goes down, and one that nobody knows counts as the strictest.
"""

from collections.abc import Iterable
from typing import Final, Literal

Label = Literal["public", "private_standard", "private_confidential"]

_ORDER: Final[tuple[Label, ...]] = ("public", "private_standard", "private_confidential")


def strictest(labels: Iterable[str]) -> Label:
    """« public » when there is none."""
    ranks = [_ORDER.index(label) if label in _ORDER else len(_ORDER) - 1 for label in labels]
    return _ORDER[max(ranks, default=0)]


def label_of(level: str | None) -> Label:
    """That of a document, from the level of its base now; None: a base that nobody finds."""
    return "private_standard" if level == "standard" else "private_confidential"


def may_leave(label: str, *, agreed: bool) -> bool:
    """Whether a text so marked may leave Forge. Confidential: never, even with an agreement.
    `agreed`: the person approved this exact text."""
    return label == "public" or (label == "private_standard" and agreed)
