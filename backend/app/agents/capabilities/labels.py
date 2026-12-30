"""The mark that follows every result of a Mission (spec 033, FR-21, FR-22; ADR-0026, point 4).

It says whether the result comes from private data, and of which level. A result takes the strictest
mark of all that made it; a mark never goes down, and one that nobody knows counts as the strictest.

« server_confidential » (spec 044; ADR-0033, point 3) is what a confidential external server
answered: it may go back to that server only. Kept with a result, it is « private_confidential »
(`kept_label`).
"""

from collections.abc import Iterable
from typing import Final, Literal, get_args

Label = Literal["public", "private_standard", "server_confidential", "private_confidential"]
KeptLabel = Literal["public", "private_standard", "private_confidential"]
Call = Literal["goes", "asks", "refused"]

_ORDER: Final[tuple[Label, ...]] = get_args(Label)


def strictest(labels: Iterable[str]) -> Label:
    """« public » when there is none."""
    ranks = [_ORDER.index(label) if label in _ORDER else len(_ORDER) - 1 for label in labels]
    return _ORDER[max(ranks, default=0)]


def label_of(level: str | None) -> Label:
    """That of a document, from the level of its base now; None: a base that nobody finds. The
    replies of a confidential server have a level of their own (`services/outside.py`)."""
    if level == "standard":
        return "private_standard"
    return "server_confidential" if level == "server_confidential" else "private_confidential"


def kept_label(label: Label) -> KeptLabel:
    return "private_confidential" if label == "server_confidential" else label


def may_leave(label: str, *, agreed: bool) -> bool:
    """Whether a text so marked may leave Forge. Confidential: never, even with an agreement.
    `agreed`: the person approved this exact text."""
    return label == "public" or (label == "private_standard" and agreed)


def may_call(label: str, *, action: bool, confidential_server: bool) -> Call:
    """Whether arguments so marked may go to an external tool (spec 044, FR-7). Those that owe
    nothing to private data go to a tool that only reads. Any others are shown to the person first;
    what a confidential source gave never leaves, but for the replies of this very server, if it is
    still confidential: a Mission calls one server at most."""
    if label == "public":
        return "asks" if action else "goes"
    if label == "private_standard" or (label == "server_confidential" and confidential_server):
        return "asks"
    return "refused"
