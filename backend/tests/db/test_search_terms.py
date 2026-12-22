"""The search terms of spec 007 at the database level (plan P2, P3, P4; ADR-0008).

`app_search_vector(name, headings, text)` and `app_search_query(question)` (migration 0008) are the
only sources of the terms of a passage and of a question. These tests call them on `forge_test`
as `forge_app` (the role of the search), with no table: they are pure functions of their inputs.
"""

import random

import psycopg
import pytest
from alembic.config import Config as AlembicConfig

from app.schemas.search import MAX_QUERY_LENGTH


def terms(conn: psycopg.Connection, text: str, name: str | None = None) -> set[str]:
    """The terms of a passage of `text` (in a document named `name`, no heading)."""
    row = conn.execute(
        "SELECT tsvector_to_array(app_search_vector(%s, '{}', %s))", (name, text)
    ).fetchone()
    assert row is not None
    return set(row[0])


def matches(conn: psycopg.Connection, passage: str, question: str) -> bool:
    """True when the passage is found by the words of the question."""
    row = conn.execute(
        "SELECT coalesce(app_search_vector(NULL, '{}', %s) @@ app_search_query(%s), false)",
        (passage, question),
    ).fetchone()
    assert row is not None
    return bool(row[0])


def query_text(conn: psycopg.Connection, question: str) -> str | None:
    row = conn.execute("SELECT app_search_query(%s)::text", (question,)).fetchone()
    assert row is not None
    return row[0]


@pytest.fixture
def conn(migrated_db: AlembicConfig, pg_app: psycopg.Connection) -> psycopg.Connection:
    return pg_app


# AC-3: (passage, question) — accents, case, plurals, a reference in another case.
ACCENTS_CASE_PLURALS = {
    "reparation": ("La réparation du toit est prévue en mai.", "reparation"),
    "contrats": ("Le contrat est signé par les deux parties.", "contrats"),
    "plans": ("Le plan du bâtiment est joint.", "plans"),
    "ctr": ("Voir le dossier CTR-2024-118 pour le détail.", "ctr-2024-118"),
}


@pytest.mark.parametrize("case", list(ACCENTS_CASE_PLURALS))
def test_accents_case_and_plurals(conn: psycopg.Connection, case: str) -> None:
    """AC-3, FR-3: « reparation », « contrats », « plans » and « ctr-2024-118 » find « réparation »,
    « contrat », « plan » and « CTR-2024-118 »; an unrelated passage is not found."""
    passage, question = ACCENTS_CASE_PLURALS[case]
    assert matches(conn, passage, question)
    assert not matches(conn, "Le budget annuel de la cantine.", question)


@pytest.mark.parametrize("question", ["le de la", "the of a"], ids=["fr", "en"])
def test_stop_words_give_no_query(conn: psycopg.Connection, question: str) -> None:
    """AC-3, FR-3, FR-7: stop words of either language give no query at all (NULL), so no passage
    is found by the words and the order is the sense's."""
    assert query_text(conn, question) is None
    assert terms(conn, question) == set()


def test_reference_is_kept_whole_and_split(conn: psycopg.Connection) -> None:
    """FR-2, FR-5 (plan P2): « CTR-2024-118 » gives the whole reference and its parts; as a
    document name, « CTR-2024-118.pdf » gives the same terms, its extension removed."""
    reference = {"ctr-2024-118", "ctr", "2024", "118"}
    assert terms(conn, "CTR-2024-118") == reference
    assert terms(conn, "", name="CTR-2024-118.pdf") == reference
    # The whole reference is lower-case and without accents; separators `/`, `.`, `_` too.
    assert {"ref-ete-2", "a/b-7", "c.d", "e_f"} <= terms(conn, "RÉF-ÉTÉ-2 A/B-7 c.d e_f")


def test_reference_matches_across_languages(conn: psycopg.Connection) -> None:
    """AC-4, FR-3: a French question that contains « CTR-TEST-001 » finds the English passage that
    contains it (and would not find it without the reference)."""
    question = "Que prévoit le contrat CTR-TEST-001 ?"
    assert matches(conn, "The agreement CTR-TEST-001 was signed in May.", question)
    assert not matches(conn, "The agreement was signed in May.", question)


def test_mixed_passage_found_by_each_language(conn: psycopg.Connection) -> None:
    """AC-4, FR-3: a passage that mixes a French and an English sentence is found by a word of
    each, plurals included."""
    mixed = "Le préavis est de trois mois. The notice is binding for both suppliers."
    assert matches(conn, mixed, "Quel préavis ?")
    assert matches(conn, mixed, "Which notices apply to the supplier?")
    assert not matches(conn, mixed, "Quelle cantine ?")


# AC-5: the questions of the spec, and strings forged around the quoting of the terms.
ADVERSARIAL_QUESTIONS = (
    "' OR 1=1 --",
    "a & b | !c",
    '"contrat"',
    "préavis:*",
    "((((",
    "\\",
    "; DROP TABLE",
    "   ",
    # Letters that `unaccent` turns into an apostrophe (U+02BC, U+02B9): a term of the parser may
    # then contain one; and a backslash-like letter, a quote at each end of a word.
    "lʼobjet",  # noqa: RUF001
    "ʹtest xʼ | ʼy",  # noqa: RUF001
    "aʼb-cʼd & ʼ!ʼ",  # noqa: RUF001
    "x'y\\z ' | '",
)
# Without any useful word (point 3 of the plan): no query, the sense's order.
NO_USEFUL_WORD = ("((((", "\\", "   ")
# A term of a query: letters and digits (as Postgres classifies them) and `-/._` only.
SAFE_TERM = "^[[:alnum:]./_-]+$"


def random_questions(count: int, seed: int = 7) -> list[str]:
    """Random Unicode strings (fixed seed): any code point but NUL and the surrogates."""
    rng = random.Random(seed)
    questions = []
    for _ in range(count):
        size = rng.randint(1, 80)
        chars = []
        while len(chars) < size:
            code = rng.choice(
                (rng.randint(1, 0x7F), rng.randint(0x80, 0x2FFF), rng.randint(1, 0x10FFFF))
            )
            if 0xD800 <= code <= 0xDFFF:
                continue
            chars.append(chr(code))
        questions.append("".join(chars))
    return questions


def assert_or_of_quoted_terms(conn: psycopg.Connection, question: str) -> None:
    """The query of `question` is NULL, or exactly an OR of quoted terms made of letters, digits
    and `-/._` only: no operator, no prefix, no weight, nothing the question could inject."""
    text = query_text(conn, question)
    if text is None:
        return
    query_terms = text.split(" | ")
    for quoted in query_terms:
        assert quoted.startswith("'") and quoted.endswith("'") and len(quoted) > 2, ascii(text)
        assert "'" not in quoted[1:-1] and "\\" not in quoted, ascii(text)
    safe = conn.execute(
        "SELECT bool_and(t ~ %s) FROM unnest(%s::text[]) AS t",
        (SAFE_TERM, [quoted[1:-1] for quoted in query_terms]),
    ).fetchone()
    assert safe == (True,), ascii(text)
    count = conn.execute("SELECT numnode(app_search_query(%s))", (question,)).fetchone()
    assert count == (2 * len(query_terms) - 1,), ascii(text)


def test_query_function_never_raises_and_quotes_only_safe_lexemes(
    conn: psycopg.Connection,
) -> None:
    """AC-5, FR-4 (plan P3): the question is text, never a query syntax. For the questions of the
    spec, strings forged around the quoting, a question of the maximal length and random Unicode
    strings: no error, and the query is an OR of quoted safe terms; « (((( », « \\ » and spaces
    give no query (the sense's order)."""
    maximal = ("Contrat CTR-2024-118 ' | ! & :* ( \\ ; " * 60)[:MAX_QUERY_LENGTH]
    assert len(maximal) == MAX_QUERY_LENGTH
    questions = (*ADVERSARIAL_QUESTIONS, maximal, *random_questions(300))
    for question in questions:
        assert_or_of_quoted_terms(conn, question)
        conn.rollback()
    for question in NO_USEFUL_WORD:
        assert query_text(conn, question) is None
    # The words of an adversarial question are searched as words (plan, verified 2026-12-18).
    assert query_text(conn, '\' OR 1=1 -- a & b | !c "contrat" préavis:* (((( \\ ; DROP TABLE') == (
        "'1' | 'b' | 'contrat' | 'drop' | 'preav' | 'preavi' | 'tabl'"
    )
    # A letter turned into an apostrophe by `unaccent` stays inside its quoted term.
    assert query_text(conn, "lʼobjet") == "'lobjet' | 'objet'"  # noqa: RUF001


# FR-13 (plan « Indépendance du classement », point 3): the functions of the ranking by the words
# read no table, hence no statistic of other passages.
IMMUTABLE_FUNCTIONS = (
    "ts_rank(tsvector, tsquery, integer)",
    "to_tsvector(regconfig, text)",
    "array_to_tsvector(text[])",
    "tsvector_to_array(tsvector)",
    "ts_match_vq(tsvector, tsquery)",
)


def test_ranking_functions_are_immutable(conn: psycopg.Connection) -> None:
    """AC-13, FR-13: `ts_rank`, `to_tsvector`, `array_to_tsvector`, `tsvector_to_array` and
    `@@` stay IMMUTABLE (`provolatile = 'i'`): a Postgres upgrade that changed it fails here."""
    rows = conn.execute(
        "SELECT f, (SELECT provolatile FROM pg_proc WHERE oid = f::regprocedure)"
        " FROM unnest(%s::text[]) AS f",
        (list(IMMUTABLE_FUNCTIONS),),
    ).fetchall()
    assert dict(rows) == dict.fromkeys(IMMUTABLE_FUNCTIONS, "i")
    # `@@` on a tsvector and a tsquery is `ts_match_vq`.
    operator = conn.execute(
        "SELECT oprcode::regprocedure::text FROM pg_operator"
        " WHERE oprname = '@@' AND oprleft = 'tsvector'::regtype AND oprright = 'tsquery'::regtype"
    ).fetchone()
    assert operator == ("ts_match_vq(tsvector,tsquery)",)
