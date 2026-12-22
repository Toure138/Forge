"""The text of a search written by a model (spec 008, T001; FR-3, FR-10): cleaned, bounded, and
refused rather than repaired when it is not an ordinary question."""

import pytest

from app.agents.rag.queries import MAX_QUERY_LENGTH, same_query, search_query


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Quel est le préavis du contrat Sud ?", "Quel est le préavis du contrat Sud ?"),
        ("  Quel est\n le\tpréavis ?  ", "Quel est le préavis ?"),
        ('"Quel est le préavis ?"', "Quel est le préavis ?"),
        ("« Quel est le préavis ? »", "Quel est le préavis ?"),
        ('"Nord" ou "Sud"', '"Nord" ou "Sud"'),  # not one pair around the whole text
        ("x" * MAX_QUERY_LENGTH, "x" * MAX_QUERY_LENGTH),
    ],
)
def test_query_is_cleaned(text: str, expected: str) -> None:
    assert search_query(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", " \n ", '""', "x" * (MAX_QUERY_LENGTH + 1), "préavis\x00", "pré\u202eavis", "a\u200bb"],
    ids=["empty", "blanks", "quotes-only", "too-long", "nul", "bidi", "zero-width"],
)
def test_unusable_query_is_refused(text: str) -> None:
    assert search_query(text) is None


def test_same_query_ignores_case_and_blanks() -> None:
    assert same_query("Le  préavis ?", "le préavis ? ")
    assert not same_query("Le préavis ?", "Le loyer ?")
