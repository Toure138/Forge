"""Deterministic check of the citations (spec 004, T044; plan P12, « Vérification des
citations », R5, R6, RP10; FR-44, FR-45, AC-42, AC-52, AC-53).

`verify_citations(draft, provided, still_citable)` is pure: no model, no database. A candidate
marker (`[a1b2c3d4]`, or a number of 1 to 3 digits) is kept only if it is the short id of a
passage PROVIDED for this question that is still citable now; the others are removed and
counted. The kept ones are renumbered `[1]`, `[2]`… in order of first appearance. `[NOT_FOUND]`
first -> `not_found`; no valid citation -> `no_source` with an empty answer.
"""

import subprocess
import sys
import uuid
from pathlib import Path

from app.agents.rag.citations import (
    cited_chunk_ids,
    short_id,
    strip_citation_markers,
    verify_citations,
)
from app.schemas.search import Citation, PassageAddress
from app.services.search import Passage
from tests.agents import make_passage

BACKEND = Path(__file__).resolve().parents[2]


def _ref(passage: Passage) -> str:
    return f"[{short_id(passage.chunk_id)}]"


def _all(*passages: Passage) -> set[uuid.UUID]:
    return {p.chunk_id for p in passages}


def test_only_provided_citations_kept() -> None:
    """AC-52: the provided passage is kept; `[7]` and a passage that exists (and is readable) but
    was not provided for this question are removed."""
    first, second = make_passage(), make_passage("La durée est de deux ans.")
    not_provided = make_passage("Un autre passage de « Contrats ».")
    draft = f"Le préavis est de trois mois {_ref(first)}. Voir [7] et {_ref(not_provided)}."

    result = verify_citations(draft, [first, second], _all(first, second, not_provided))

    assert result.outcome == "answered"
    assert result.answer == "Le préavis est de trois mois [1]. Voir et."
    assert result.citations == [
        Citation(
            n=1,
            chunk_id=first.chunk_id,
            document_id=first.document_id,
            document_name=first.document_name,
            knowledge_base_id=first.knowledge_base_id,
            address=PassageAddress(
                location_kind="page",
                page_start=4,
                page_end=4,
                heading_path=["Article 9 Résiliation"],
            ),
            text=first.text,
            drive_path=None,
        )
    ]
    assert result.citations_kept == 1
    assert result.citations_removed == 2


def test_no_valid_citation_is_replaced() -> None:
    """AC-53: facts without any valid citation are not shown as an answer."""
    provided = [make_passage()]
    for draft, removed in [
        ("Le préavis est de six mois [7].", 1),
        ("Le préavis est de six mois.", 0),
        (f"Le préavis est de six mois [{uuid.uuid4().hex[:8]}] [12].", 2),
        ("", 0),
    ]:
        result = verify_citations(draft, provided, _all(*provided))
        assert result.outcome == "no_source", draft
        assert result.answer == ""
        assert result.citations == []
        assert result.citations_kept == 0
        assert result.citations_removed == removed


def test_explicit_not_found_is_kept() -> None:
    """AC-53, R6: `[NOT_FOUND]` first -> the answer is shown as is, without the marker and
    without any citation, even a valid one."""
    passage = make_passage()
    for draft in [
        f"[NOT_FOUND] Je ne trouve pas cette information dans les documents {_ref(passage)}.",
        f"\n  [not_found]Je ne trouve pas cette information dans les documents {_ref(passage)}.",
    ]:
        result = verify_citations(draft, [passage], _all(passage))
        assert result.outcome == "not_found"
        assert result.answer == "Je ne trouve pas cette information dans les documents."
        assert result.citations == []
        assert result.citations_kept == 0
        assert result.citations_removed == 1

    # Not at the start: an ordinary bracketed text, the answer is checked as usual.
    late = verify_citations(f"Trois mois {_ref(passage)}. [NOT_FOUND]", [passage], _all(passage))
    assert late.outcome == "answered"
    assert late.answer == "Trois mois [1]. [NOT_FOUND]"


def test_still_citable_filter_applied() -> None:
    """AC-42: a passage deleted (or no longer indexed, or of a base lost) since the search is not
    cited, even if it was provided."""
    deleted, kept = make_passage(), make_passage("La durée est de deux ans.")
    draft = f"Trois mois {_ref(deleted)}, deux ans {_ref(kept)}."

    result = verify_citations(draft, [deleted, kept], {kept.chunk_id})
    assert result.outcome == "answered"
    assert result.answer == "Trois mois, deux ans [1]."
    assert [c.chunk_id for c in result.citations] == [kept.chunk_id]
    assert result.citations_removed == 1

    gone = verify_citations(draft, [deleted, kept], set())
    assert gone.outcome == "no_source"
    assert gone.answer == ""
    assert gone.citations_removed == 2


def test_renumbered_in_order_of_first_appearance() -> None:
    p1, p2, p3 = make_passage("un"), make_passage("deux"), make_passage("trois")
    draft = f"A {_ref(p2)}. B {_ref(p1)}. C {_ref(p2)}{_ref(p3)}. D {_ref(p3).upper()}."

    result = verify_citations(draft, [p1, p2, p3], _all(p1, p2, p3))

    assert result.answer == "A [1]. B [2]. C [1][3]. D [3]."
    assert [(c.n, c.chunk_id) for c in result.citations] == [
        (1, p2.chunk_id),
        (2, p1.chunk_id),
        (3, p3.chunk_id),
    ]
    assert [c.text for c in result.citations] == ["deux", "un", "trois"]
    assert result.citations_kept == 3
    assert result.citations_removed == 0


def test_removed_count() -> None:
    """Every removed candidate counts, each time it appears; a kept passage cited twice is one
    citation, never a removal."""
    p1, not_provided = make_passage(), make_passage()
    draft = f"A {_ref(p1)} [7] [7] [999]. B {_ref(not_provided)} {_ref(not_provided)} {_ref(p1)}."

    result = verify_citations(draft, [p1], _all(p1, not_provided))

    assert result.answer == "A [1]. B [1]."
    assert result.citations_kept == 1
    assert result.citations_removed == 5


def test_other_bracket_text_is_left_as_text() -> None:
    """RP10: only candidates are removed; « [sic] », a Markdown link's text, a year, a 7 or 9
    character hexadecimal word stay as they are."""
    passage = make_passage()
    others = "[sic] [voir l'annexe] [2024] [a1b2c3d] [a1b2c3d4e] [lien](https://exemple.test) [x]"
    draft = f"Trois mois {_ref(passage)} {others}."

    result = verify_citations(draft, [passage], _all(passage))

    assert result.outcome == "answered"
    assert result.answer == f"Trois mois [1] {others}."
    assert result.citations_removed == 0


def test_marker_longer_than_40_or_multiline_ignored() -> None:
    passage = make_passage()
    sid = short_id(passage.chunk_id)
    long_marker = f"[{sid} {'x' * (40 - len(sid))}]"  # 41 characters between the brackets
    multiline = f"[{sid}\n]"
    split = f"[{sid[:4]}\n{sid[4:]}]"
    draft = f"Trois mois {_ref(passage)}. {long_marker} {multiline} {split}"

    result = verify_citations(draft, [passage], _all(passage))

    assert result.answer == f"Trois mois [1]. {long_marker} {multiline} {split}"
    assert result.citations_kept == 1
    assert result.citations_removed == 0


def test_ambiguous_short_id_is_never_kept() -> None:
    """Two provided passages with the same short id: the citation could show the wrong passage,
    so it is removed (never a guess)."""
    prefix = uuid.uuid4().hex[:8]
    twin_a = make_passage("A", chunk_id=uuid.UUID(prefix + "0" * 24))
    twin_b = make_passage("B", chunk_id=uuid.UUID(prefix + "1" * 24))
    other = make_passage("C")
    draft = f"A [{prefix}]. C {_ref(other)}."

    result = verify_citations(draft, [twin_a, twin_b, other], _all(twin_a, twin_b, other))

    assert result.answer == "A. C [1]."
    assert [c.chunk_id for c in result.citations] == [other.chunk_id]
    assert result.citations_removed == 1


def test_cited_chunk_ids_are_the_provided_passages_cited() -> None:
    """What the graph asks `still_citable` about: provided passages cited by the draft, once
    each, in order of first appearance; nothing for `[NOT_FOUND]` or without citation."""
    p1, p2, p3 = make_passage(), make_passage(), make_passage()
    draft = f"{_ref(p2)} [7] {_ref(p1)} {_ref(p2)} {_ref(make_passage())}"

    assert cited_chunk_ids(draft, [p1, p2, p3]) == [p2.chunk_id, p1.chunk_id]
    assert cited_chunk_ids(f"[NOT_FOUND] {_ref(p1)}", [p1]) == []
    assert cited_chunk_ids("Sans citation.", [p1]) == []


def test_strip_citation_markers() -> None:
    assert strip_citation_markers("Trois mois [1], deux ans [a1b2c3d4][2]. [sic]") == (
        "Trois mois, deux ans. [sic]"
    )


def test_citations_module_needs_no_model_nor_database() -> None:
    """Pure: importing it loads neither a database driver, SQLAlchemy, nor LangChain."""
    code = (
        "import sys, app.agents.rag.citations\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'sqlalchemy', 'psycopg', 'asyncpg', 'langchain_core', 'langgraph', 'httpx'})\n"
        "print(','.join(bad))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == ""


# --- After T049: several ids in one pair of brackets ([a1b2c3d4, e5f6a7b8]) ---


def _list(*passages: Passage, separator: str = ", ") -> str:
    return "[" + separator.join(short_id(p.chunk_id) for p in passages) + "]"


def test_id_list_in_one_pair_checks_each_id_separately() -> None:
    """A list of candidates separated by commas (and blanks) in one pair of brackets: each id is
    checked on its own, with the rules of a single marker; the kept ones come out one marker per
    citation (`[1][2]`), the others are removed and counted."""
    p1, p2, deleted = make_passage("un"), make_passage("deux"), make_passage("trois")
    not_provided = make_passage("quatre")
    draft = (
        f"A {_list(p1, p2)}. B {_list(p2, p1, separator=',')}. "
        f"C {_list(p1, not_provided)}. D [7, {short_id(deleted.chunk_id).upper()} ,  "
        f"{short_id(p2.chunk_id)}]. E {_list(deleted, not_provided)}."
    )

    result = verify_citations(draft, [p1, p2, deleted], _all(p1, p2, not_provided))

    assert result.outcome == "answered"
    assert result.answer == "A [1][2]. B [2][1]. C [1]. D [2]. E."
    assert [(c.n, c.chunk_id) for c in result.citations] == [(1, p1.chunk_id), (2, p2.chunk_id)]
    # C: not provided (1); D: [7] and the deleted one (2); E: both (2).
    assert result.citations_removed == 5


def test_id_list_repeating_an_id_shows_it_once() -> None:
    """The same passage twice in one pair is one citation, shown once in that place."""
    p1, p2 = make_passage("un"), make_passage("deux")

    result = verify_citations(f"A {_list(p1, p1, p2)}.", [p1, p2], _all(p1, p2))

    assert result.answer == "A [1][2]."
    assert result.citations_kept == 2
    assert result.citations_removed == 0


def test_id_list_with_any_non_candidate_is_ordinary_text() -> None:
    """One element that is not a candidate (a word, an empty element, another separator) makes
    the whole pair ordinary text: nothing in it is kept, removed or counted (RP10)."""
    p1, p2 = make_passage("un"), make_passage("deux")
    a, b = short_id(p1.chunk_id), short_id(p2.chunk_id)
    texts = [
        f"[{a}, sic]",
        f"[{a}, ]",
        f"[, {a}]",
        f"[{a},, {b}]",
        f"[{a}; {b}]",
        f"[{a} {b}]",
        f"[ {a}, {b}]",
        f"[{a}, {b} ]",
        f"[{a}, voir {b}]",
    ]
    draft = f"Trois mois {_ref(p1)}. " + " ".join(texts)

    result = verify_citations(draft, [p1, p2], _all(p1, p2))

    assert result.answer == "Trois mois [1]. " + " ".join(texts)
    assert result.citations_kept == 1
    assert result.citations_removed == 0
    assert cited_chunk_ids(" ".join(texts), [p1, p2]) == []


def test_id_list_bounds_apply_to_the_whole_pair() -> None:
    """« At most 40 characters, on one line » bounds the whole pair: four ids (38 characters)
    are read, five (48) are text, and a list cut by a line break is text."""
    passages = [make_passage(str(i)) for i in range(5)]
    four, five = _list(*passages[:4]), _list(*passages)
    assert len(four) - 2 == 38 and len(five) - 2 == 48
    split = f"[{short_id(passages[0].chunk_id)},\n{short_id(passages[1].chunk_id)}]"

    result = verify_citations(f"A {four}. B {five}. C {split}", passages, _all(*passages))

    assert result.answer == f"A [1][2][3][4]. B {five}. C {split}"
    assert result.citations_kept == 4
    assert result.citations_removed == 0


def test_id_list_after_not_found_is_removed_and_counted() -> None:
    """`[NOT_FOUND]` first: every candidate of a list is removed and counted, the text kept."""
    p1 = make_passage()

    result = verify_citations(f"[NOT_FOUND] Rien {_list(p1, p1)} [7, 8].", [p1], _all(p1))

    assert (result.outcome, result.answer) == ("not_found", "Rien.")
    assert result.citations_removed == 4


def test_id_list_in_cited_chunk_ids_and_strip() -> None:
    """The graph asks about each provided id of a list; the history drops a whole list."""
    p1, p2 = make_passage("un"), make_passage("deux")
    draft = f"A [7, {short_id(p2.chunk_id)}] B {_list(p1, p2)}"

    assert cited_chunk_ids(draft, [p1, p2]) == [p2.chunk_id, p1.chunk_id]
    assert strip_citation_markers(f"Trois mois {_list(p1, p2)}, [1, 2]. [sic, 1]") == (
        "Trois mois,. [sic, 1]"
    )
