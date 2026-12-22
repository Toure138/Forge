"""Sentence splitting for the chunker (spec 004, FR-31; plan « Découpage structuré », T014).

A sentence ends after `.`, `!`, `?` or `…` (or a run of them, such as `...` or `?!`), optionally
followed by closing quotes or brackets, then whitespace, then an uppercase letter, a digit or an
opening quote. A single `.` after a known French or English abbreviation (`M.`, `p.`, `art.`,
`e.g.`, `Dr.`…), a single letter (an initial), a dotted word (`U.S.`, `c.-à-d.`) or a list item
number that opens the sentence (`1. Ouvrir…`) ends nothing.

The rule errs on the side of keeping text together: merging two sentences is harmless, while cutting
one is what FR-31 forbids. A sentence is never shortened here, however long: only the chunker cuts
an overlong sentence, at spaces. Pure function, no model.
"""

import re

# Lowercase (compared with `str.casefold`), without the final period.
ABBREVIATIONS = frozenset(
    {
        # French
        "m", "mm", "mme", "mmes", "mlle", "mlles", "me", "dr", "pr", "st", "ste",
        "p", "pp", "art", "al", "cf", "chap", "env", "etc", "ex", "fig", "n", "no", "nos",
        "vol", "éd", "av", "bd", "réf", "tél", "sq", "suiv", "hab",
        # English
        "mr", "mrs", "ms", "prof", "sr", "jr", "vs", "inc", "ltd", "co", "corp", "dept",
        "approx", "ch", "eq", "ref", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep",
        "sept", "oct", "nov", "dec",
    }
)  # fmt: skip

_OPENING_QUOTES = "\"'\u00ab\u201c\u2018\u201e"
_LEADING_PUNCTUATION = "([{" + _OPENING_QUOTES
_ITEM_NUMBER = re.compile(r"\d{1,3}")
_ELISION = re.compile(r"^\w+['\u2019]")  # "l'art." -> "art."

_BOUNDARY = re.compile(
    r"""
    (?P<end>[.!?\u2026]+)                         # terminal punctuation run
    (?P<close>(?:\s?[\u00bb\u201d]|[\u2019"')\]])*)  # closing quotes/brackets stay with it
    \s+
    (?=\S)
    """,
    re.VERBOSE,
)


def _ends_with_abbreviation(before: str) -> bool:
    """Whether a single `.` ends nothing: `before` is the sentence so far, up to that `.`."""
    words = before.split()
    if not words:
        return False
    if len(words) == 1 and _ITEM_NUMBER.fullmatch(words[0]):  # "1. Ouvrir…": a list item marker
        return True
    word = _ELISION.sub("", words[-1].lstrip(_LEADING_PUNCTUATION))
    if not word:
        return False
    if len(word) == 1 and word.isalpha():  # initials: "J. Dupont", "M. Martin"
        return True
    if "." in word:  # dotted forms: "e.g.", "i.e.", "U.S.", "c.-à-d."
        return True
    return word.casefold() in ABBREVIATIONS


def _starts_sentence(char: str) -> bool:
    return char.isupper() or char.isdigit() or char in _OPENING_QUOTES


def split_sentences(text: str) -> list[str]:
    """Split `text` into sentences, stripped of surrounding whitespace; blank text gives `[]`.

    Internal whitespace is kept: joining the sentences loses only the whitespace between them.
    """
    sentences: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(text):
        following = match.end()
        if not _starts_sentence(text[following]):
            continue
        if match["end"] == "." and _ends_with_abbreviation(text[start : match.start()]):
            continue
        sentence = text[start : match.end("close")].strip()
        if sentence:
            sentences.append(sentence)
        start = following
    last = text[start:].strip()
    if last:
        sentences.append(last)
    return sentences
