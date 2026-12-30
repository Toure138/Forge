"""Addresses of emails, exactly as they are written (spec 041, plan P5; FR-5).

Nothing is corrected nor guessed: an address is valid as it stands, in ASCII, or it is not used.
"""

import re
from collections.abc import Iterable
from typing import Final

from app.schemas.emails import DOMAIN_PATTERN

MAX_ADDRESS: Final = 254
_LOCAL: Final = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
_ADDRESS: Final = re.compile(rf"(?P<local>{_LOCAL})@(?:{DOMAIN_PATTERN})", re.IGNORECASE)
# What an address of a text is cut out of: a longer word is another address, never this one.
_WORD: Final = re.compile(r"[^\s<>()\[\]\"',;:|]+")


def is_address(text: str) -> bool:
    if len(text) > MAX_ADDRESS or not text.isascii():
        return False
    found = _ADDRESS.fullmatch(text)
    return found is not None and len(found["local"]) <= 64


def domain_of(address: str) -> str:
    return address.rpartition("@")[2].lower()


def same(address: str) -> str:
    """What makes two addresses the same."""
    return address.casefold()


def written_in(texts: Iterable[str]) -> dict[str, str]:
    """The addresses of `texts`, as they are written there, by what makes them the same."""
    found: dict[str, str] = {}
    for text in texts:
        for word in _WORD.findall(text):
            if "@" not in word:
                continue
            bare = word.strip(".!?*_`").removeprefix("mailto:")
            if is_address(bare):
                found.setdefault(same(bare), bare)
    return found
