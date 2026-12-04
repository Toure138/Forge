"""Structured chunking (spec 004, FR-31, AC-37; plan P8 and « Découpage structuré », T015).

Every test runs on a `ParsedDocument` built here, as the fake reader would produce it: no Docling.
Tokens are counted by `FakeEmbedder.count_tokens` (whitespace-separated words), or by a counter that
is not additive (`_char_tokens`) to prove the chunker measures the passage text itself.
"""

import itertools
import random
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from app.ingestion.chunker import ChunkDraft, chunk
from app.ingestion.reader import Block, ParsedDocument
from app.ingestion.sentences import split_sentences
from app.schemas.search import LocationKind
from tests.fakes.embedder import FakeEmbedder

words = FakeEmbedder().count_tokens


def _char_tokens(text: str) -> int:
    """A counter that is not additive: about one token per four characters, plus two specials."""
    return 2 + (len(text) + 3) // 4


Path_ = tuple[str, ...]


def h(text: str, level: int, page: int | None = 1) -> Block:
    return Block("heading", text, level=level, page=page)


def p(text: str, page: int | None = 1) -> Block:
    return Block("paragraph", text, page=page)


def li(text: str, page: int | None = 1) -> Block:
    return Block("list_item", text, page=page)


def table(rows: list[list[str]], page: int | None = 1) -> Block:
    return Block("table", "", page=page, rows=tuple(tuple(r) for r in rows))


def doc(*blocks: Block, kind: LocationKind = "page") -> ParsedDocument:
    pages = [b.page for b in blocks if b.page is not None]
    return ParsedDocument(blocks=blocks, page_count=max(pages, default=0), location_kind=kind)


def sentence(i: int) -> str:
    """Nine words, starts with an uppercase letter, ends with a period: one sentence."""
    return f"La clause {i} précise les obligations du prestataire concerné."


def paragraph(first: int, count: int) -> str:
    return " ".join(sentence(i) for i in range(first, first + count))


def row_line(cells: tuple[str, ...] | list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def separator(width: int) -> str:
    return "| " + " | ".join("---" for _ in range(width)) + " |"


TARIFF_HEADER = ["Offre", "Prix", "Période"]
TARIFF_ROWS = [[f"Offre {i}", f"{10 * i} €", "mensuel"] for i in range(1, 11)]  # 10 rows


def reference_document() -> ParsedDocument:
    """AC-37: three sections, nested headings, a 10-row table, a long paragraph, page numbers."""
    return doc(
        h("Conditions générales", 1, page=1),
        p(paragraph(0, 3), page=1),
        h("Durée", 2, page=1),
        p(paragraph(3, 3), page=2),
        h("Résiliation", 2, page=2),
        p(paragraph(6, 50), page=3),  # 450 words: longer than 400 tokens
        h("Tarifs", 1, page=4),
        p("Le tableau suivant donne les tarifs.", page=4),
        table([TARIFF_HEADER, *TARIFF_ROWS], page=4),
        h("Annexes", 1, page=5),
        li("Annexe A : le cahier des charges.", page=5),
        li("Annexe B : le planning prévisionnel.", page=5),
        p(paragraph(56, 4), page=6),
    )


# --- Invariants -----------------------------------------------------------------------------------


def _owners(document: ParsedDocument) -> dict[str, tuple[Path_, int | None]]:
    """Every sentence and every table row of the document -> (its section, its page)."""
    owners: dict[str, tuple[Path_, int | None]] = {}
    stack: list[tuple[int, str]] = []
    for block in document.blocks:
        if block.kind == "heading":
            assert block.level is not None
            while stack and stack[-1][0] >= block.level:
                stack.pop()
            stack.append((block.level, block.text))
            continue
        path = tuple(title for _, title in stack)
        if block.kind == "table":
            for cells in block.rows[1:]:
                owners[row_line(cells)] = (path, block.page)
        else:
            for s in split_sentences(block.text):
                owners[s] = (path, block.page)
    return owners


def _prose(text: str) -> list[str]:
    """The sentences of a passage, line by line (one line per block; table lines skipped)."""
    return [
        s for line in text.split("\n") if not line.startswith("|") for s in split_sentences(line)
    ]


def _rows(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith("|")]


def assert_invariants(
    document: ParsedDocument,
    chunks: list[ChunkDraft],
    *,
    max_tokens: int,
    overlap_tokens: int,
    count: Callable[[str], int] = words,
) -> None:
    owners = _owners(document)
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    seen: set[str] = set()
    for c in chunks:
        assert c.text.strip(), "a passage is never empty"
        assert count(c.text) <= max_tokens, f"passage {c.ordinal} exceeds {max_tokens} tokens"
        assert c.token_count == count(c.text)
        units = _prose(c.text) + [r for r in _rows(c.text) if r in owners]
        assert units, f"passage {c.ordinal} holds no sentence and no row"
        pages: list[int] = []
        for unit in units:
            # a whole sentence (never a piece of one) of the passage's own section
            assert unit in owners, f"passage {c.ordinal}: {unit!r} is not a whole sentence"
            section, page = owners[unit]
            assert section == c.heading_path, f"passage {c.ordinal} mixes two sections"
            if page is not None:
                pages.append(page)
            seen.add(unit)
        if pages and document.location_kind != "none":
            assert (c.page_start, c.page_end) == (min(pages), max(pages))
        else:
            assert (c.page_start, c.page_end) == (None, None)
    assert seen == set(owners), "no sentence and no row is lost"
    for before, after in itertools.pairwise(chunks):
        if before.heading_path != after.heading_path:
            assert not set(_prose(before.text)) & set(_prose(after.text))
            continue
        shared = _overlap(_prose(before.text), _prose(after.text))
        if shared:
            assert count(" ".join(shared)) <= overlap_tokens


def _overlap(before: list[str], after: list[str]) -> list[str]:
    """The longest run of sentences that ends `before` and starts `after`."""
    for size in range(min(len(before), len(after)), 0, -1):
        if before[-size:] == after[:size]:
            return after[:size]
    return []


# --- AC-37 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("max_tokens", "overlap_tokens"), [(400, 50), (60, 15)])
def test_reference_structured_document(max_tokens: int, overlap_tokens: int) -> None:
    document = reference_document()
    chunks = chunk(document, words, max_tokens, overlap_tokens)
    assert_invariants(document, chunks, max_tokens=max_tokens, overlap_tokens=overlap_tokens)

    # every section has its own passages, in the order of the document
    paths = list(dict.fromkeys(c.heading_path for c in chunks))
    assert paths == [
        ("Conditions générales",),
        ("Conditions générales", "Durée"),
        ("Conditions générales", "Résiliation"),
        ("Tarifs",),
        ("Annexes",),
    ]
    # the long paragraph spans several passages, and consecutive ones overlap
    long_section = [c for c in chunks if c.heading_path[-1:] == ("Résiliation",)]
    assert len(long_section) >= 2
    for before, after in itertools.pairwise(long_section):
        shared = _overlap(_prose(before.text), _prose(after.text))
        assert shared, "two consecutive passages of one section overlap"
        assert words(" ".join(shared)) <= overlap_tokens
    assert all((c.page_start, c.page_end) == (3, 3) for c in long_section)

    tariffs = [c for c in chunks if c.heading_path == ("Tarifs",)]
    header = row_line(TARIFF_HEADER)
    all_rows = [row_line(r) for r in TARIFF_ROWS]
    if max_tokens == 400:  # the whole table fits: one passage, with its introduction
        assert len(tariffs) == 1
        assert _rows(tariffs[0].text) == [header, separator(3), *all_rows]
    else:  # smaller size: groups of rows, each one under the header
        table_chunks = [c for c in tariffs if _rows(c.text)]
        assert len(table_chunks) >= 2
        for c in table_chunks:
            assert c.text.split("\n")[:2] == [header, separator(3)]
        assert [r for c in table_chunks for r in _rows(c.text)[2:]] == all_rows
    assert all((c.page_start, c.page_end) == (4, 4) for c in tariffs)


# --- Tables ---------------------------------------------------------------------------------------


def test_table_split_repeats_header() -> None:
    header = ["Article", "Montant", "Échéance"]
    rows = [[f"Article {i}", f"{i * 100} €", f"{i} mars"] for i in range(30)]
    document = doc(
        h("Annexe", 1),
        p("Voici le détail des montants dus.", page=1),
        table([header, *rows], page=2),
    )
    chunks = chunk(document, words, max_tokens=40, overlap_tokens=10)
    assert_invariants(document, chunks, max_tokens=40, overlap_tokens=10)

    table_chunks = [c for c in chunks if _rows(c.text)]
    assert len(table_chunks) >= 3
    for c in table_chunks:
        lines = c.text.split("\n")
        assert lines[:2] == [row_line(header), separator(3)], "each group starts with the header"
        assert all(line.startswith("|") for line in lines), "a split table holds no prose"
        assert (c.page_start, c.page_end) == (2, 2)
    # every row exactly once, in order
    assert [r for c in table_chunks for r in _rows(c.text)[2:]] == [row_line(r) for r in rows]


def test_whole_table_when_it_fits() -> None:
    rows = [["Nom", "Rôle"], ["Alice", "Propriétaire"], ["Bob", "Éditeur"], ["Eve", "Lectrice"]]
    lines = [row_line(rows[0]), separator(2), *(row_line(r) for r in rows[1:])]
    size = words("\n".join(lines))  # 5 + 5 + 3 x 5 = 25 tokens
    document = doc(h("Membres", 1), table(rows))

    exact = chunk(document, words, max_tokens=size, overlap_tokens=0)
    assert [c.text for c in exact] == ["\n".join(lines)], "a table that fits exactly stays whole"

    smaller = chunk(document, words, max_tokens=size - 1, overlap_tokens=0)
    assert len(smaller) == 2
    assert all(c.text.split("\n")[:2] == lines[:2] for c in smaller)


def test_table_cells_are_escaped_and_ragged_rows_kept() -> None:
    document = doc(table([["Clé", "Valeur"], ["a|b", "ligne 1\nligne 2"], ["seule"]]))
    (only,) = chunk(document, words)
    assert only.text.split("\n") == [
        "| Clé | Valeur |",
        "| --- | --- |",
        "| a\\|b | ligne 1 ligne 2 |",
        "| seule |",
    ]


# --- Sentences ------------------------------------------------------------------------------------


def test_no_sentence_cut() -> None:
    text = (
        "M. Dupont signe le contrat au nom de la société. "
        "Selon l'art. 5 du contrat, le préavis est de trois mois. "
        "Le prestataire fournit les livrables, e.g. les rapports mensuels. "
        "Le Dr. Martin valide chaque livrable avant paiement. "
        "Voir p. 12 pour le calendrier détaillé des paiements. "
        "Le contrat prend fin le 31 décembre."
    )
    document = doc(h("Clauses", 1), p(text))
    for max_tokens in (12, 15, 20, 25, 40):
        chunks = chunk(document, words, max_tokens=max_tokens, overlap_tokens=5)
        assert_invariants(document, chunks, max_tokens=max_tokens, overlap_tokens=5)
        for c in chunks:  # boundaries fall between sentences only
            assert all(s in text for s in _prose(c.text))
            assert c.text.startswith(("M.", "Selon", "Le ", "Voir"))


def test_overlong_sentence_cut_at_spaces() -> None:
    long = "Le " + " ".join(f"mot{i}" for i in range(100)) + " termine la phrase."
    before, after = "Une phrase courte précède.", "Une autre phrase courte suit."
    document = doc(h("Annexe", 1), p(f"{before} {long} {after}"))
    chunks = chunk(document, words, max_tokens=30, overlap_tokens=8)

    assert all(words(c.text) <= 30 for c in chunks)
    pieces = [line for c in chunks for line in c.text.split("\n")]
    # the long sentence is the only thing cut: at spaces, nothing lost, nothing added
    cut = [c.text for c in chunks if c.text not in (before, after)]
    joined = " ".join(cut).replace(before, "").replace(after, "").split()
    assert joined == long.split()
    assert all(not piece.startswith(" ") and not piece.endswith(" ") for piece in pieces)
    # short sentences stay whole
    assert any(before in c.text for c in chunks)
    assert any(after in c.text for c in chunks)


def test_word_longer_than_max_is_cut_by_characters() -> None:
    blob = "x" * 200  # no space at all (a hash, a URL…)
    document = doc(p(f"Empreinte {blob} fin."))
    chunks = chunk(document, _char_tokens, max_tokens=20, overlap_tokens=0)
    assert all(_char_tokens(c.text) <= 20 for c in chunks)
    assert "".join(c.text.replace(" ", "") for c in chunks) == f"Empreinte{blob}fin."


def test_max_tokens_too_small_for_one_character_is_refused() -> None:
    with pytest.raises(ValueError, match="too small"):
        chunk(doc(p("Un texte.")), _char_tokens, max_tokens=2, overlap_tokens=0)


# --- Overlap --------------------------------------------------------------------------------------


def test_overlap_within_section_only() -> None:
    document = doc(
        h("Première", 1, page=1),
        p(paragraph(0, 12), page=1),
        h("Seconde", 1, page=2),
        p(paragraph(12, 12), page=2),
    )
    chunks = chunk(document, words, max_tokens=40, overlap_tokens=20)
    assert_invariants(document, chunks, max_tokens=40, overlap_tokens=20)
    for before, after in itertools.pairwise(chunks):
        shared = _overlap(_prose(before.text), _prose(after.text))
        if before.heading_path == after.heading_path:
            # at least one sentence, at most overlap_tokens (two 9-word sentences = 18 tokens)
            assert len(shared) == 2
            assert words(" ".join(shared)) <= 20
        else:
            assert shared == [], "never from one section to another"
    first_of_second = next(c for c in chunks if c.heading_path == ("Seconde",))
    assert first_of_second.text.startswith(sentence(12))


def test_no_overlap_when_disabled_or_when_the_sentence_does_not_fit() -> None:
    document = doc(h("Section", 1), p(paragraph(0, 12)))
    disabled = chunk(document, words, max_tokens=40, overlap_tokens=0)
    texts = [_prose(c.text) for c in disabled]
    assert all(not _overlap(a, b) for a, b in itertools.pairwise(texts))
    # a 9-word sentence never fits in 8 overlap tokens, and it is never cut to fit
    narrow = chunk(document, words, max_tokens=40, overlap_tokens=8)
    texts = [_prose(c.text) for c in narrow]
    assert all(not _overlap(a, b) for a, b in itertools.pairwise(texts))
    assert sum(len(t) for t in texts) == 12


def test_overlap_gives_way_to_max_tokens() -> None:
    # 9-word sentences, then a 30-word one: overlap (9) + 30 > 35, so the overlap is dropped
    big = "Le " + " ".join(f"terme{i}" for i in range(28)) + " final."
    document = doc(p(f"{paragraph(0, 3)} {big}"))
    chunks = chunk(document, words, max_tokens=35, overlap_tokens=10)
    assert all(words(c.text) <= 35 for c in chunks)
    assert chunks[-1].text == big


# --- Size, addresses, location --------------------------------------------------------------------


def _random_document(rng: random.Random) -> ParsedDocument:
    blocks: list[Block] = []
    counter = 0
    page = 1
    for _ in range(rng.randint(1, 12)):
        page += rng.randint(0, 1)
        kind = rng.choice(["heading", "paragraph", "paragraph", "list_item", "table"])
        if kind == "heading":
            blocks.append(h(f"Titre {counter}", rng.randint(1, 3), page=page))
        elif kind == "table":
            width = rng.randint(1, 4)
            rows = [[f"c{counter}x{i}" for i in range(width)]]
            rows += [
                [f"v{counter}y{r}x{i}" for i in range(width)] for r in range(rng.randint(0, 8))
            ]
            blocks.append(table(rows, page=page))
        else:
            parts = []
            for _ in range(rng.randint(1, 6)):
                size = rng.choice([3, 8, 15, 60])
                parts.append(
                    f"Phrase {counter} "
                    + " ".join(f"m{rng.randint(0, 99)}" for _ in range(size))
                    + "."
                )
                counter += 1
            block = p if kind == "paragraph" else li
            blocks.append(block(" ".join(parts), page=page))
        counter += 1
    return doc(*blocks)


@pytest.mark.parametrize("seed", range(40))
def test_never_exceeds_max_tokens(seed: int) -> None:
    rng = random.Random(seed)
    document = _random_document(rng)
    max_tokens = rng.randint(12, 80)
    overlap_tokens = rng.randint(0, max_tokens - 1)
    for count in (words, _char_tokens):
        chunks = chunk(document, count, max_tokens=max_tokens, overlap_tokens=overlap_tokens)
        assert [c.ordinal for c in chunks] == list(range(len(chunks)))
        for c in chunks:
            assert c.text.strip()
            assert count(c.text) <= max_tokens
            assert c.token_count == count(c.text)


def test_tokens_are_counted_on_the_passage_text() -> None:
    """The size is the count of the joined text, not the sum of its parts: here a line break costs
    three tokens, so three 3-word list items (9 words) make a 15-token passage."""

    def costly_breaks(text: str) -> int:
        return len(text.split()) + 3 * text.count("\n")

    document = doc(*(li(f"Élément numéro {i}.") for i in range(6)))
    chunks = chunk(document, costly_breaks, max_tokens=10, overlap_tokens=0)
    assert all(costly_breaks(c.text) <= 10 for c in chunks)
    assert all(c.token_count == costly_breaks(c.text) for c in chunks)
    assert [c.text.count("\n") for c in chunks] == [1, 1, 1]


def test_address_heading_path_pages_ordinal() -> None:
    document = doc(
        p("Préambule du contrat.", page=1),
        h("Chapitre 1", 1, page=1),
        h("Article 1.1", 2, page=1),
        p("Le contrat est conclu pour un an.", page=2),
        h("Annexe 1.1.a", 3, page=2),
        p("Liste des sites.", page=2),
        h("Article 1.2", 2, page=3),
        p("Le prix est fixe.", page=3),
        p("Il est payable chaque mois.", page=4),
        h("Chapitre 2", 1, page=5),
        p("Dispositions finales.", page=5),
    )
    chunks = chunk(document, words)
    assert [(c.ordinal, c.heading_path, c.page_start, c.page_end) for c in chunks] == [
        (0, (), 1, 1),
        (1, ("Chapitre 1", "Article 1.1"), 2, 2),
        (2, ("Chapitre 1", "Article 1.1", "Annexe 1.1.a"), 2, 2),
        (3, ("Chapitre 1", "Article 1.2"), 3, 4),
        (4, ("Chapitre 2",), 5, 5),
    ]
    assert chunks[3].text == "Le prix est fixe.\nIl est payable chaque mois."
    assert chunks[1].text == "Le contrat est conclu pour un an.", "titles are in the path only"


@pytest.mark.parametrize("kind", ["page", "slide", "sheet", "none"])
def test_location_kind_propagates(kind: LocationKind) -> None:
    pages = None if kind == "none" else 2
    document = doc(h("Titre", 1, page=pages), p("Une phrase.", page=pages), kind=kind)
    (only,) = chunk(document, words)
    assert only.location_kind == kind
    assert (only.page_start, only.page_end) == ((2, 2) if pages else (None, None))


def test_passage_without_page_has_location_kind_none() -> None:
    document = ParsedDocument(
        blocks=(p("Sans page.", page=None), p("Avec page.", page=1)),
        page_count=1,
        location_kind="slide",
    )
    chunks = chunk(document, words, max_tokens=2, overlap_tokens=0)
    assert [(c.location_kind, c.page_start) for c in chunks] == [("none", None), ("slide", 1)]


def test_pages_dropped_when_the_format_has_none() -> None:
    document = ParsedDocument(
        blocks=(p("Un paragraphe.", page=1),), page_count=1, location_kind="none"
    )
    (only,) = chunk(document, words)
    assert (only.location_kind, only.page_start, only.page_end) == ("none", None, None)


# --- Headings, empty documents, sizes ------------------------------------------------------------


def test_heading_without_body_nor_subsection_is_its_own_passage() -> None:
    document = doc(
        h("Partie 1", 1, page=1),
        h("Titre seul", 2, page=1),  # followed by a heading of the same level: kept
        h("Titre suivi", 2, page=2),
        p("Un contenu.", page=2),
        h("Merci de votre attention", 1, page=3),  # last block: kept
        kind="slide",
    )
    chunks = chunk(document, words)
    assert [(c.heading_path, c.text, c.page_start) for c in chunks] == [
        (("Partie 1", "Titre seul"), "Titre seul", 1),
        (("Partie 1", "Titre suivi"), "Un contenu.", 2),
        (("Merci de votre attention",), "Merci de votre attention", 3),
    ]


def test_empty_document_and_blank_blocks_give_no_passage() -> None:
    assert chunk(doc(), words) == []
    assert chunk(doc(p("   "), table([])), words) == []
    blank_heading = doc(h("Titre", 1), h("  ", 2), p("Texte."))
    assert [c.heading_path for c in chunk(blank_heading, words)] == [("Titre",)]


@pytest.mark.parametrize(("max_tokens", "overlap_tokens"), [(0, 0), (10, 10), (10, -1), (10, 11)])
def test_invalid_sizes_are_refused(max_tokens: int, overlap_tokens: int) -> None:
    with pytest.raises(ValueError):
        chunk(doc(p("Texte.")), words, max_tokens=max_tokens, overlap_tokens=overlap_tokens)


def test_defaults_are_the_platform_settings() -> None:
    import inspect

    from app.core.config import Settings

    params = inspect.signature(chunk).parameters
    assert params["max_tokens"].default == Settings.model_fields["chunk_max_tokens"].default == 400
    assert (
        params["overlap_tokens"].default
        == Settings.model_fields["chunk_overlap_tokens"].default
        == 50
    )


def test_chunker_imports_no_heavy_library() -> None:
    code = (
        "import sys, app.ingestion.chunker; "
        "heavy = [m for m in ('docling', 'torch', 'sentence_transformers', 'tokenizers') "
        "if m in sys.modules]; print(heavy)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    assert out.stdout.strip() == "[]"
