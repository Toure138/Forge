"""The hybrid search (spec 007, T011, T012; plan « Recherche hybride », P4 to P6, « Indépendance du
classement »; FR-1, FR-2, FR-6 to FR-8, FR-11, FR-13; AC-2, AC-3, AC-7 to AC-10, AC-13).

`search.search(…, query_text=…)` builds, in ONE parameterized statement, two rankings of the SAME
admissible passages (organization, membership, bases asked for, `indexed`, embedding model, Drive
pre-filter): by the sense (exact cosine distance, never HNSW) and by the exact words
(`ts_rank(search_vector, app_search_query(question), 1)`), each to `CHANNEL_DEPTH`, fused by their
ranks (RRF, k = `RRF_K`). The score stays the cosine similarity.

`sense_only_ranks` recomputes, in plain SQL, the search by the sense alone (the search of spec 004):
the reference of FR-7 (no word found: same order, same scores).

The vectors are forced through `FakeEmbedder(overrides=…)`: `near(i)` is the i-th nearest vector to
the question (`QUESTION_VECTOR`), so a passage is placed at the sense rank wanted.
"""

import math
import uuid
from collections.abc import Sequence

import pytest
from sqlalchemy import text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.base import Executable
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.elements import ClauseElement

from app.ingestion.drive_mirror import copied_shares
from app.services import search
from tests.conftest import RequestDbFactory
from tests.factories import KnowledgeBase, Person, SeededFile, World
from tests.fakes.embedder import DIMENSION, FakeEmbedder

MODEL = "fake-embedder@1"


def unit(*weights: tuple[int, float]) -> list[float]:
    """A vector of norm 1 with the given (dimension, weight) components."""
    vector = [0.0] * DIMENSION
    for index, weight in weights:
        vector[index] = weight
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


QUESTION_VECTOR = unit((0, 1.0))


def near(rank: int) -> list[float]:
    """The vector of the `rank`-th nearest passage (1 = nearest): its cosine similarity to
    `QUESTION_VECTOR` strictly decreases with `rank`."""
    return unit((0, 1.0), (1, 0.05 * rank))


async def hybrid(
    factory: RequestDbFactory,
    person: Person,
    bases: Sequence[KnowledgeBase],
    question: str,
    vector: Sequence[float],
    *,
    k: int = 10,
    drive: search.DriveReader | None = None,
) -> list[search.Passage]:
    """The hybrid search of `question` (its vector given) by `person`, in their organization."""
    async with factory() as db:
        await db.set_user(person.id, person.email)
        await db.set_organization(bases[0].organization_id)
        return await search.search(
            db,
            person.id,
            [kb.id for kb in bases],
            vector,
            MODEL,
            k,
            query_text=question,
            drive=drive,
        )


def sense_only_ranks(
    world: World,
    person: Person,
    bases: Sequence[KnowledgeBase],
    vector: Sequence[float],
    k: int = 10,
) -> list[tuple[uuid.UUID, float]]:
    """The search by the sense alone (spec 004), in plain SQL: the passages of `indexed` documents
    of the bases asked for that `person` is a member of, nearest first, with their cosine
    similarity."""
    rows = world.query(
        bases[0].organization_id,
        """
        SELECT c.id, 1 - (c.embedding <=> %s::vector) AS score
        FROM chunks c
        JOIN documents d ON d.organization_id = c.organization_id AND d.id = c.document_id
        WHERE c.organization_id = %s AND d.status = 'indexed' AND c.embedding_model = %s
          AND c.knowledge_base_id = ANY(%s)
          AND c.knowledge_base_id IN (SELECT m.knowledge_base_id FROM knowledge_base_members m
                                      WHERE m.organization_id = %s AND m.user_id = %s)
        ORDER BY c.embedding <=> %s::vector, c.id
        LIMIT %s
        """,
        str(list(vector)),
        bases[0].organization_id,
        MODEL,
        [kb.id for kb in bases],
        bases[0].organization_id,
        person.id,
        str(list(vector)),
        k,
    )
    return [(row["id"], float(row["score"])) for row in rows]


def ranked(passages: Sequence[search.Passage]) -> list[tuple[uuid.UUID, float]]:
    return [(p.chunk_id, p.score) for p in passages]


# --- T011: the fusion ------------------------------------------------------------------------


async def test_whole_reference_ranks_before_partial(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """AC-2, FR-2: at equal proximity by the sense, the passage with the whole reference comes
    before the one with a neighbouring reference and the one with « 2024 » only."""
    world = kb_world
    whole, neighbour, year = (
        "Le dossier CTR-2024-118 est clos.",
        "Le dossier CTR-2024-119 est clos.",
        "Le dossier de 2024 est clos.",
    )
    same = near(1)
    embedder = FakeEmbedder(overrides={whole: same, neighbour: same, year: same})
    document = world.indexed_document(
        world.contrats, [year, neighbour, whole], name="Dossiers.pdf", embedder=embedder
    )
    by_text = dict(zip((year, neighbour, whole), document.chunks, strict=True))

    found = await hybrid(
        request_db_factory, world.eve, [world.contrats], "CTR-2024-118", QUESTION_VECTOR
    )

    assert {p.sense_rank for p in found} == {1}  # the same proximity by the sense
    assert found[0].chunk_id == by_text[whole]
    assert {p.chunk_id for p in found[1:]} == {by_text[neighbour], by_text[year]}
    assert found[0].word_rank == 1


@pytest.mark.parametrize("question", ["le de la", "the of a"])
async def test_stop_words_question_gives_sense_order(
    kb_world: World, request_db_factory: RequestDbFactory, question: str
) -> None:
    """AC-3, FR-3: a question of stop words only finds nothing by the words, even in passages
    full of them: the result is exactly the ranking by the sense."""
    world = kb_world
    texts = [f"Le texte {i} de la clause, the end of a story." for i in range(6)]
    embedder = FakeEmbedder(overrides={t: near(6 - i) for i, t in enumerate(texts)})
    world.indexed_document(world.contrats, texts, name="Clauses.pdf", embedder=embedder)

    found = await hybrid(request_db_factory, world.eve, [world.contrats], question, QUESTION_VECTOR)

    assert ranked(found) == sense_only_ranks(world, world.eve, [world.contrats], QUESTION_VECTOR)
    assert {p.word_rank for p in found} == {None}


NO_USEFUL_WORD = {
    "espaces_et_ponctuation": "   ((((   ;   \\   ",
    "ponctuation": '\' & | ! : * ( ) \\ ; -- ""',
    "mots_vides": "Le de la, the of a ?",
}


@pytest.mark.parametrize("case", NO_USEFUL_WORD)
async def test_question_without_useful_word_gives_sense_order(
    kb_world: World, request_db_factory: RequestDbFactory, case: str
) -> None:
    """AC-5 (search side), FR-4, FR-7, plan point 3 and decision 7: a question without any useful
    word (blanks around punctuation, operators of a query syntax, stop words) raises no error and
    gives exactly the ranking by the sense. A question of blanks only is refused earlier by the
    route (the 422 of spec 004, T016)."""
    world = kb_world
    texts = [f"Clause {i} : le contrat, the end of a story ; préavis * (((( \\." for i in range(6)]
    embedder = FakeEmbedder(overrides={t: near(6 - i) for i, t in enumerate(texts)})
    world.indexed_document(world.contrats, texts, name="Clauses.pdf", embedder=embedder)

    found = await hybrid(
        request_db_factory, world.eve, [world.contrats], NO_USEFUL_WORD[case], QUESTION_VECTOR
    )

    assert ranked(found) == sense_only_ranks(world, world.eve, [world.contrats], QUESTION_VECTOR)
    assert {p.word_rank for p in found} == {None}


async def test_no_word_match_equals_sense_only(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """AC-7 (service side), FR-7: when no word of the question is in a readable passage, order
    AND scores are those of the search by the sense alone; a passage of « RH » holding the words
    changes nothing (not readable by Eve)."""
    world = kb_world
    texts = [f"Clause numéro {i} du contrat de maintenance." for i in range(12)]
    embedder = FakeEmbedder(overrides={t: near(i + 1) for i, t in enumerate(reversed(texts))})
    world.indexed_document(world.contrats, texts, name="Maintenance.pdf", embedder=embedder)
    world.indexed_document(world.rh, ["Zéphyrin quartzite"], name="Rh.pdf", embedder=embedder)

    found = await hybrid(
        request_db_factory,
        world.eve,
        [world.contrats, world.rh],
        "Zéphyrin quartzite ?",
        QUESTION_VECTOR,
        k=8,
    )

    assert len(found) == 8
    assert ranked(found) == sense_only_ranks(
        world, world.eve, [world.contrats], QUESTION_VECTOR, k=8
    )
    assert [p.sense_rank for p in found] == list(range(1, 9))


def fillers(count: int, *, start: int = 1) -> dict[str, list[float]]:
    """`count` passages without any word of the questions below, at the sense ranks `start`…"""
    return {f"Remplissage neutre {start + i}.": near(start + i) for i in range(count)}


async def test_both_channels_beat_one(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """AC-8, FR-6: A is 3rd by the sense and 3rd by the words; B is 3rd by the sense and absent
    from the ranking by the words: A comes before B."""
    world = kb_world
    a, b = "Zorglub et autre chose encore ici.", "Rien de commun avec la question ici."
    w1, w2 = "Zorglub quartz zorglub quartz.", "Zorglub quartz."
    vectors = (
        fillers(2) | {a: near(3), b: near(3), w1: near(70), w2: near(71)} | fillers(60, start=4)
    )
    embedder = FakeEmbedder(overrides=vectors)
    document = world.indexed_document(
        world.contrats, list(vectors), name="Mélange.pdf", embedder=embedder
    )
    ids = dict(zip(vectors, document.chunks, strict=True))

    found = await hybrid(
        request_db_factory, world.eve, [world.contrats], "Zorglub quartz ?", QUESTION_VECTOR
    )
    by_id = {p.chunk_id: p for p in found}

    assert (by_id[ids[a]].sense_rank, by_id[ids[a]].word_rank) == (3, 3)
    assert (by_id[ids[b]].sense_rank, by_id[ids[b]].word_rank) == (3, None)
    order = [p.chunk_id for p in found]
    assert order.index(ids[a]) < order.index(ids[b])


async def test_words_only_passage_can_be_returned(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """AC-8, FR-6: in a base of more than 50 passages, C is beyond the 50 first by the sense and
    1st by the words: it is returned (first: tie with the 1st by the sense, broken by the words),
    with its own proximity by the sense as score."""
    world = kb_world
    c = "La référence BC-FICTIF-114 figure ici."
    vectors = fillers(60) | {c: near(80)}
    embedder = FakeEmbedder(overrides=vectors)
    document = world.indexed_document(
        world.contrats, list(vectors), name="Achats.pdf", embedder=embedder
    )
    c_id = document.chunks[-1]

    found = await hybrid(
        request_db_factory, world.eve, [world.contrats], "BC-FICTIF-114", QUESTION_VECTOR
    )

    assert found[0].chunk_id == c_id
    assert (found[0].sense_rank, found[0].word_rank) == (None, 1)
    (score,) = [
        s
        for chunk, s in sense_only_ranks(world, world.eve, [world.contrats], QUESTION_VECTOR, k=100)
        if chunk == c_id
    ]
    assert found[0].score == score
    assert len(found) == 10


async def test_keyword_stuffing_is_capped(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """AC-9, FR-6, FR-16: S repeats the words of the question 500 times, 1st by the words and 40th
    by the sense; R is 1st by the sense and 2nd by the words: R comes before S. (`ts_rank`
    normalized by the length already ranks a stuffed passage below one that holds all the words
    once: R holds one word of the question only, so that S is 1st by the words.)"""
    world = kb_world
    s = " ".join(["garantie décennale"] * 500)
    r = (
        "Le constructeur répond pendant dix ans des vices cachés : garantie, sauf exclusion"
        " prévue au contrat signé par les deux parties."
    )
    vectors = {r: near(1)} | fillers(38, start=2) | {s: near(40)} | fillers(10, start=41)
    embedder = FakeEmbedder(overrides=vectors)
    document = world.indexed_document(
        world.contrats, list(vectors), name="Lot 7.pdf", embedder=embedder
    )
    ids = dict(zip(vectors, document.chunks, strict=True))

    found = await hybrid(
        request_db_factory,
        world.eve,
        [world.contrats],
        "Que couvre la garantie décennale ?",
        QUESTION_VECTOR,
    )
    by_id = {p.chunk_id: p for p in found}

    assert (by_id[ids[s]].sense_rank, by_id[ids[s]].word_rank) == (40, 1)
    assert (by_id[ids[r]].sense_rank, by_id[ids[r]].word_rank) == (1, 2)
    order = [p.chunk_id for p in found]
    assert order.index(ids[r]) < order.index(ids[s])


@pytest.mark.parametrize("case", ["repetition", "ex_aequo"])
async def test_search_is_deterministic(
    kb_world: World, request_db_factory: RequestDbFactory, case: str
) -> None:
    """AC-10, FR-8: the same search twice gives the same order, scores and ranks; passages tied
    perfectly (same text, same vector, in several documents) keep a stable order (their ids)."""
    world = kb_world
    if case == "repetition":
        texts = [f"Clause {i} : pénalité de retard CTR-{i}." for i in range(15)]
        embedder = FakeEmbedder(overrides={t: near(15 - i) for i, t in enumerate(texts)})
        world.indexed_document(world.contrats, texts, name="Pénalités.pdf", embedder=embedder)
    else:
        embedder = FakeEmbedder(overrides={"Pénalité de retard identique.": near(1)})
        for i in range(6):
            world.indexed_document(
                world.contrats,
                ["Pénalité de retard identique."],
                name=f"Copie {i}.txt",
                embedder=embedder,
            )

    first, second = [
        await hybrid(
            request_db_factory, world.eve, [world.contrats], "pénalité de retard", QUESTION_VECTOR
        )
        for _ in range(2)
    ]

    assert first == second
    if case == "ex_aequo":
        assert len(first) == 6
        assert [p.chunk_id for p in first] == sorted(p.chunk_id for p in first)


# --- T012: the ranking depends on the readable passages only (FR-13) --------------------------

EVE = "eve@acme.example"
UNREADABLE = 1000


def add_unreadable(world: World, where: str, texts: Sequence[str]) -> None:
    """`texts` as passages that Eve cannot read: in « Ventes » (Globex), in « RH » (Acme, Eve not
    a member), or in a Drive file of « Contrats » shared with Carole only (pre-filter)."""
    if where == "globex":
        world.indexed_document(world.ventes, texts, name="Ventes Globex.pdf")
    elif where == "rh":
        world.indexed_document(world.rh, texts, name="Dossiers RH.pdf")
    else:
        mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
        (item,) = world.seed_drive_documents(mount, SeededFile("Note.pdf", blocks=tuple(texts)))
        shares = copied_shares(
            [{"type": "user", "emailAddress": "carole@acme.example", "role": "reader"}]
        )
        world.worker_execute(
            world.acme,
            "UPDATE drive_items SET acl_emails = %s, acl_uncertain = %s WHERE id = %s",
            list(shares.emails),
            shares.uncertain,
            item.item_id,
        )


@pytest.mark.parametrize("where", ["globex", "rh", "drive_non_partage"])
async def test_ranking_ignores_unreadable_passages(
    drive_world: World, request_db_factory: RequestDbFactory, where: str
) -> None:
    """AC-13, FR-11, FR-13: A and B are readable by Eve, each with one word of the question (w1
    for A, w2 for B), A before B. 1 000 passages holding w1, exactly on the question by the
    sense, are added where Eve cannot read them: in Globex, in « RH » (asked for, Eve not a
    member), in a Drive file of « Contrats » not shared with her; shorter than A, they would
    come before it by the words. Her results (order, scores, ranks, number) are identical: no
    statistic of the words (rarity, frequency, length) and no rank comes from them."""
    world = drive_world
    a, b = "Le xylophone de la salle trois.", "Le basson de la salle trois."
    question = "Xylophone ou basson ?"
    # Shorter than A: were they ranked with it, they would come before it by the words.
    unreadable = ["Xylophone."] * UNREADABLE
    world.embedder = FakeEmbedder(
        overrides={a: near(1), b: near(2)} | fillers(8, start=3) | {unreadable[0]: QUESTION_VECTOR}
    )
    texts = [a, b, *fillers(8, start=3)]
    document = world.indexed_document(world.contrats, texts, name="Inventaire.pdf")
    reader = search.DriveReader(EVE)

    async def eve() -> list[search.Passage]:
        # « RH » asked too: only the membership, read in the SQL, keeps it out (P10).
        return await hybrid(
            request_db_factory,
            world.eve,
            [world.contrats, world.rh],
            question,
            QUESTION_VECTOR,
            drive=reader,
        )

    before = await eve()
    assert [p.chunk_id for p in before[:2]] == list(document.chunks[:2])
    assert [(p.sense_rank, p.word_rank) for p in before[:2]] == [(1, 1), (2, 2)]
    add_unreadable(world, where, unreadable)
    after = await eve()

    assert after == before
    assert len(after) == len(texts)


class Explain(Executable, ClauseElement):
    """`EXPLAIN <statement>`, its parameters bound as the statement's own (the vector type)."""

    inherit_cache = False

    def __init__(self, statement: ClauseElement) -> None:
        self.statement = statement


@compiles(Explain)
def _explain(element: Explain, compiler: SQLCompiler, **kw: object) -> str:
    return "EXPLAIN " + compiler.process(element.statement, **kw)


async def test_sense_channel_never_uses_hnsw(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """AC-13, P6: the plan of the hybrid query never uses the HNSW index `ix_chunks_embedding`,
    even with sequential scans and sorts disabled for the transaction (HNSW would then be the only
    way to get the passages in their order): the distance of every admissible
    passage is computed (an approximate index, built on every organization's passages, could
    make the result depend on passages the user cannot read)."""
    world = kb_world
    texts = [f"Clause {i} du contrat." for i in range(30)]
    world.indexed_document(world.contrats, texts, name="Contrat.pdf")
    scope = search._Scope(world.acme, world.eve.id, [world.contrats.id], MODEL, None, (), None)
    statement = search._statement(scope, QUESTION_VECTOR, "clause du contrat", 8)

    async with request_db_factory() as db:
        await db.set_user(world.eve.id, world.eve.email)
        await db.set_organization(world.acme)
        # Every other way to get the passages in their order is made as dear as possible.
        await db.connection.execute(text("SET LOCAL enable_seqscan = off"))
        await db.connection.execute(text("SET LOCAL enable_sort = off"))
        plan = "\n".join((await db.connection.execute(Explain(statement))).scalars())

    assert "admissible" in plan  # the plan of the hybrid query
    assert "ix_chunks_embedding" not in plan
