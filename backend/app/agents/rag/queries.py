"""The text of a search written by a model (spec 008, plan « Prompts »): data, cleaned and
bounded, never interpreted. Pure."""

import unicodedata
from typing import Final

MAX_QUERY_LENGTH: Final = 500

# Pairs of quotes a model likes to put around the question it writes.
_QUOTES: Final = (("«", "»"), ("“", "”"), ('"', '"'), ("'", "'"), ("`", "`"))


def search_query(text: str) -> str | None:
    """`text` on one line, without the quotes around it; None (the caller falls back) when it is
    empty, longer than `MAX_QUERY_LENGTH` or holds a control or format character."""
    query = " ".join(text.split())
    for opening, closing in _QUOTES:
        inner = query[1:-1]
        if (
            len(query) >= 2
            and query[0] == opening
            and query[-1] == closing
            and opening not in inner
            and closing not in inner
        ):
            query = inner.strip()
            break
    if not query or len(query) > MAX_QUERY_LENGTH:
        return None
    # Cc, Cf, Cs, Co, Cn: nothing a person types in a question.
    if any(unicodedata.category(character).startswith("C") for character in query):
        return None
    return query


def same_query(one: str, other: str) -> bool:
    """Whether two questions search the same text (case and blanks ignored)."""
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()
