"""Deterministic conversation titles and search keys (spec 014)."""

import unicodedata

MAX_INITIAL_TITLE = 60
MAX_RENAMED_TITLE = 100


def _control(character: str) -> bool:
    return unicodedata.category(character) in {"Cc", "Cf"}


def make_title(question: str) -> str:
    clean = "".join(
        " " if character.isspace() else character
        for character in question
        if character.isspace() or not _control(character)
    )
    title = " ".join(clean.split()) or "Sans titre"
    if len(title) <= MAX_INITIAL_TITLE:
        return title
    prefix = title[: MAX_INITIAL_TITLE - 1]
    # If the next character belongs to the same word, use the previous whole word when possible.
    if not title[MAX_INITIAL_TITLE - 1].isspace() and " " in prefix:
        prefix = prefix.rsplit(" ", 1)[0]
    return prefix.rstrip() + "…"


def title_key(title: str) -> str:
    normalized = unicodedata.normalize("NFKD", title.casefold())
    return " ".join(
        "".join(
            character
            for character in normalized
            if not unicodedata.category(character).startswith("M")
        ).split()
    )


def rename_title(title: str) -> str:
    if any(_control(character) for character in title):
        raise ValueError("Invalid title.")
    stripped = title.strip()
    if not 1 <= len(stripped) <= MAX_RENAMED_TITLE:
        raise ValueError("Invalid title.")
    return stripped
