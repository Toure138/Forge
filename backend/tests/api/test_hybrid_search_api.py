"""The hybrid search through the routes (spec 007, T014; plan « Recherche hybride », P11; FR-1,
FR-5, FR-7, FR-9 to FR-11, FR-15, FR-22; AC-1, AC-6, AC-7, AC-11, AC-12, AC-16, AC-21).

The direct search (`POST /api/knowledge-bases/search`) and the agent `rag` (invoke and stream)
both run the hybrid search: the sense and the exact words, fused by their ranks, on the passages
the person may read. `sense_only_ranks` (the search of spec 004, in plain SQL) is the reference
of the ranking by the sense alone. Vectors are forced (`near(rank)`).
"""

import asyncio
import hashlib
import logging
import sys
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents.rag.citations import short_id
from app.agents.rag.prompts import RAG_PROMPT_VERSION
from app.services import search
from tests.api.test_conversations import sse_events
from tests.api.test_drive_intersection import received
from tests.api.test_rag_agent import CLAUDE
from tests.api.test_search import SpyEmbedder
from tests.conftest import TEST_BASE_URL
from tests.factories import Block, KnowledgeBase, Person, World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.fakes.reader import FakeReader, simple_document
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_drive_content import private_folder
from tests.ingestion.test_drive_sync import carole_mounts, due_tomorrow
from tests.services.test_hybrid_search import sense_only_ranks
from tests.services.test_search import unit

SEARCH = "/api/knowledge-bases/search"
PROMPT_VERSION_OF_SPEC_004 = "rag-v2"  # FR-9: spec 007 never changes the prompt


def near(rank: int) -> list[float]:
    """The vector of the `rank`-th nearest passage to the question (`near(0)`: the question)."""
    return unit((0, 1.0), (1, rank / 100))


def fillers(count: int, start: int) -> dict[str, list[float]]:
    """Passages with no word of the questions below, at the sense ranks `start`…"""
    return {f"Remplissage neutre {start + i}.": near(start + i) for i in range(count)}


def direct(
    world: World, person: Person, question: str, kb: KnowledgeBase | None = None, **body: Any
) -> httpx.Response:
    client = world.client_as(person, world.acme)
    payload = {"query": question, "knowledge_base_ids": [str((kb or world.contrats).id)], **body}
    return client.post(SEARCH, json=payload)


def hit_texts(response: httpx.Response) -> list[str]:
    assert response.status_code == 200, response.text
    return [hit["text"] for hit in response.json()["hits"]]


def ask(
    world: World,
    person: Person,
    question: str,
    reply: str = "[NOT_FOUND]",
    *,
    mode: str = "invoke",
    kb: KnowledgeBase | None = None,
) -> tuple[httpx.Response, FakeModels]:
    models = FakeModels(by_model={CLAUDE: [reply]})
    client = world.client_as(person, world.acme, models=models)
    body = {"message": question, "knowledge_base_ids": [str((kb or world.contrats).id)]}
    return client.post(f"/api/agents/rag/{mode}", json=body), models


def given_in_order(models: FakeModels, texts: list[str]) -> list[str]:
    """Of `texts`, those the model received, in the order it received them."""
    seen = received(models)
    return [text for _, text in sorted((seen.index(t), t) for t in texts if t in seen)]


# --- AC-1, AC-6: what the words find ----------------------------------------------------------


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_exact_reference_enters_top_k(kb_world: World, path: str) -> None:
    """AC-1, FR-1, FR-2: P holds « CTR-2024-118 » and is 20th by the sense (checked by the search
    by the sense alone, where it is not among the 8 first); the hybrid search puts it among the 8
    of the direct search and among the passages the model receives."""
    world = kb_world
    question = "Que prévoit le contrat CTR-2024-118 ?"
    p = "Le dossier CTR-2024-118 fixe un préavis de trois mois."
    vectors = fillers(19, 1) | {p: near(20)} | fillers(10, 21)
    world.embedder = FakeEmbedder(overrides={question: near(0)} | vectors)
    document = world.indexed_document(world.contrats, list(vectors), name="Lot.pdf")
    p_id = document.chunks[19]
    sense = [
        chunk for chunk, _ in sense_only_ranks(world, world.eve, [world.contrats], near(0), 30)
    ]
    assert sense.index(p_id) == 19

    if path == "recherche":
        assert p in hit_texts(direct(world, world.eve, question, limit=8))
    else:
        response, models = ask(world, world.eve, question)
        assert response.status_code == 200, response.text
        assert p in received(models)


def test_document_name_and_headings_are_searched(kb_world: World) -> None:
    """AC-6, FR-5: a passage whose body holds neither « Phare » nor « Objectifs », under the
    heading « Objectifs » of the document « Projet Phare », 20th by the sense: Carole's question
    finds it by the words, and it is among the 8 passages given to the model."""
    world = kb_world
    question = "Quels sont les objectifs du projet Phare ?"
    body = "Livrer la première version avant la fin du trimestre."
    vectors = fillers(19, 1) | {body: near(20)} | fillers(10, 21)
    world.embedder = FakeEmbedder(overrides={question: near(0)} | vectors)
    world.indexed_document(world.contrats, [t for t in vectors if t != body], name="Lot.pdf")
    world.indexed_document(
        world.contrats, [Block(body, heading_path=("Objectifs",))], name="Projet Phare.pdf"
    )

    response, models = ask(world, world.carole, question)

    assert response.status_code == 200, response.text
    assert body in received(models)


def test_file_name_reference_is_searched(kb_world: World) -> None:
    """AC-6, FR-5: the document « CTR-2024-118.pdf », whose text does not hold the reference, far
    by the sense: the question « CTR-2024-118 » finds its passage."""
    world = kb_world
    body = "Conditions particulières de maintenance."
    vectors = fillers(30, 1) | {body: near(31)}
    world.embedder = FakeEmbedder(overrides={"CTR-2024-118": near(0)} | vectors)
    world.indexed_document(world.contrats, [t for t in vectors if t != body], name="Lot.pdf")
    world.indexed_document(world.contrats, [body], name="CTR-2024-118.pdf")

    assert hit_texts(direct(world, world.eve, "CTR-2024-118", limit=5))[0] == body


# --- AC-7, AC-11: what does not change --------------------------------------------------------


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_no_matching_word_keeps_sense_order_and_prompt(kb_world: World, path: str) -> None:
    """AC-7, FR-7, FR-9: no word of the question is in a readable passage: the order, the scores
    and the 8 passages are exactly those of the search by the sense alone; the version of the
    prompt is that of spec 004."""
    world = kb_world
    question = "Zéphyrin quartzite ?"
    vectors = fillers(12, 1)
    world.embedder = FakeEmbedder(overrides={question: near(0)} | vectors)
    world.indexed_document(world.contrats, list(vectors), name="Lot.pdf")
    world.indexed_document(world.rh, ["Zéphyrin quartzite."], name="Rh.pdf")
    expected = sense_only_ranks(world, world.eve, [world.contrats], near(0), 8)
    texts = {
        row["id"]: row["text"] for row in world.query(world.acme, "SELECT id, text FROM chunks")
    }

    if path == "recherche":
        response = direct(world, world.eve, question, limit=8)
        assert response.status_code == 200, response.text
        hits = response.json()["hits"]
        assert [(uuid.UUID(h["chunk_id"]), h["score"]) for h in hits] == expected
    else:
        response, models = ask(world, world.eve, question)
        assert response.status_code == 200, response.text
        assert given_in_order(models, list(texts.values())) == [texts[c] for c, _ in expected]
        assert received(models).count("<passage ") == 8
    assert RAG_PROMPT_VERSION == PROMPT_VERSION_OF_SPEC_004


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_empty_base_unchanged(kb_world: World, path: str) -> None:
    """AC-7, FR-7: a base without any indexed passage: an empty list for the direct search, the
    outcome « no documents » for the agent, without the model, as in spec 004."""
    world = kb_world
    if path == "recherche":
        assert hit_texts(direct(world, world.eve, "CTR-2024-118")) == []
    else:
        response, models = ask(world, world.eve, "CTR-2024-118")
        assert response.status_code == 200, response.text
        assert response.json()["rag"]["outcome"] == "no_documents"
        assert models.calls == []


def test_direct_search_shows_sense_score_in_fusion_order(kb_world: World) -> None:
    """AC-11, FR-10: C is found by the words only (beyond the 50 first by the sense) and comes
    first, before passages nearer by the sense; every hit carries its proximity by the sense, the
    one of the search by the sense alone, C included."""
    world = kb_world
    c = "La référence BC-FICTIF-114 figure ici."
    vectors = fillers(60, 1) | {c: near(80)}
    world.embedder = FakeEmbedder(overrides={"BC-FICTIF-114": near(0)} | vectors)
    world.indexed_document(world.contrats, list(vectors), name="Achats.pdf")
    sense = dict(sense_only_ranks(world, world.eve, [world.contrats], near(0), 100))

    response = direct(world, world.eve, "BC-FICTIF-114", limit=10)

    hits = response.json()["hits"]
    assert hits[0]["text"] == c and hits[0]["rank"] == 1
    assert hits[0]["score"] < hits[1]["score"]
    assert all(hit["score"] == sense[uuid.UUID(hit["chunk_id"])] for hit in hits)


# --- AC-12, AC-16: rights and deletion --------------------------------------------------------

FORBIDDEN = "Le contrat CTR-2024-118 prévoit une indemnité secrète."


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_exact_words_in_forbidden_bases_never_leak(kb_world: World, path: str) -> None:
    """AC-12, FR-11: passages of « RH » (Acme) and of « Ventes » (Globex) hold « CTR-2024-118 » and
    the words of the question, exactly on the question by the sense; Eve, Reader of « Contrats »,
    asks on « Contrats »: none of them is in the results, in what the model receives, nor in the
    citations, even cited on purpose by the model."""
    world = kb_world
    question = "Que prévoit le contrat CTR-2024-118 ?"
    allowed = "Clause de résiliation du contrat-cadre."
    world.embedder = FakeEmbedder(
        overrides={question: near(0), FORBIDDEN: near(0), allowed: near(5)}
    )
    world.indexed_document(world.contrats, [allowed], name="Cadre.pdf")
    secrets = [
        world.indexed_document(kb, [FORBIDDEN], name=f"{kb.name}.pdf").chunks[0]
        for kb in (world.rh, world.ventes)
    ]

    if path == "recherche":
        response = direct(world, world.eve, question)
        assert hit_texts(response) == [allowed]
    else:
        reply = " ".join(f"Indemnité [{short_id(chunk)}]." for chunk in secrets)
        response, models = ask(world, world.eve, question, reply)
        assert response.status_code == 200, response.text
        assert FORBIDDEN not in received(models) and allowed in received(models)
        assert response.json()["rag"]["citations"] == []
    assert FORBIDDEN not in response.text and "secrète" not in response.text


def test_admin_non_member_still_refused_before_search(kb_world: World) -> None:
    """AC-12 (AC-15 of spec 004): Bob, Admin of Acme and member of no base, asks on « RH »: the
    refusal of spec 004, before any vector is computed, by the direct search and by the agent."""
    world = kb_world
    embedder = SpyEmbedder()
    world.indexed_document(world.rh, [FORBIDDEN], name="Rh.pdf")
    models = FakeModels(by_model={CLAUDE: ["jamais"]})
    client = world.client_as(world.bob, world.acme, embedder=embedder, models=models)
    bases = [str(world.rh.id)]

    found = client.post(SEARCH, json={"query": "CTR-2024-118", "knowledge_base_ids": bases})
    run = client.post(
        "/api/agents/rag/invoke", json={"message": "CTR-2024-118", "knowledge_base_ids": bases}
    )

    for response in (found, run):
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "not_a_knowledge_base_member"
    assert embedder.queries == [] and models.calls == []


@pytest.mark.parametrize("source", ["depose", "drive"])
def test_deleted_document_leaves_no_search_terms(
    drive_world: World, fake_drive: FakeDrive, source: str
) -> None:
    """AC-16, FR-15: a document deleted (by its editor, or by the synchronization of a file gone
    from Drive): no passage remains, hence no terms; the words that found it find nothing."""
    world = drive_world
    word = "KRAKATOA-31"
    if source == "depose":
        document = world.indexed_document(world.contrats, [f"Rapport {word}."], name="R.pdf")
        client = world.client_as(world.carole, world.acme)
        deleted = client.delete(f"/api/knowledge-bases/{world.contrats.id}/documents/{document.id}")
        assert deleted.status_code == 204, deleted.text
        person = world.eve
    else:
        content = files.pdf(1)
        (item,) = private_folder(world, fake_drive, {"Rapport.pdf": content})
        carole_mounts(world, world.drive.private_folder)
        answer = simple_document(f"Rapport {word}.")
        run_worker_until_idle(
            world, reader=FakeReader({hashlib.sha256(content).hexdigest(): answer})
        )
        assert word in hit_texts(direct(world, world.carole, word))[0]
        fake_drive.trash(item.id)
        due_tomorrow(world)
        run_worker_until_idle(world, reader=FakeReader({}))
        person = world.carole

    rows = world.worker_query(
        world.acme,
        "SELECT count(*) AS n FROM chunks WHERE organization_id = %s"
        " AND search_vector @@ app_search_query(%s)",
        world.acme,
        word,
    )
    assert rows[0]["n"] == 0
    assert not [t for t in hit_texts(direct(world, person, word)) if word in t]


# --- AC-21: an error of the search by the words, without any fallback ---------------------------

SECRET_WORD = "MOTCLE-TEMOIN-77"


def failing_word_ranking(admissible: Any, query: Any, scope: Any) -> Any:
    """A ranking by the words that makes Postgres fail with a message quoting a word."""
    from sqlalchemy import func, literal, select

    broken = func.to_tsquery(literal(f"{SECRET_WORD} & ((("))
    return select(admissible.c.id, func.rank().over(order_by=broken).label("rnk")).select_from(
        admissible
    )


def unraised(client: TestClient) -> TestClient:
    """The same browser, served as in production: an unhandled error is a bare 500."""
    options = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    other = TestClient(
        client.app,
        base_url=TEST_BASE_URL,
        raise_server_exceptions=False,
        backend_options=options,
    )
    other.cookies = client.cookies
    other.headers.update(client.headers)
    return other


@pytest.mark.parametrize("path", ["recherche", "rag_invoke", "rag_stream"])
def test_word_channel_error_fails_without_fallback(
    kb_world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    path: str,
) -> None:
    """AC-21, FR-22, FR-24, P11: the search by the words fails in Postgres: the direct search
    fails with the usual bare 500, the agent with `agent_error` (500, or SSE `error` never followed
    by `final`); no passage reaches the model; `search_failed` is logged on `forge.search` with
    closed fields; no message of Postgres in the answer nor in any log."""
    world = kb_world
    caplog.set_level(logging.DEBUG)
    question = f"Que prévoit {SECRET_WORD} ?"
    world.indexed_document(world.contrats, ["Clause de préavis."], name="Cadre.pdf")
    monkeypatch.setattr(search, "_word_ranking", failing_word_ranking)
    models = FakeModels(by_model={CLAUDE: ["jamais"]})
    client = world.client_as(world.eve, world.acme, models=models)
    bases = [str(world.contrats.id)]

    if path == "recherche":
        response = unraised(client).post(
            SEARCH, json={"query": question, "knowledge_base_ids": bases}
        )
        assert response.status_code == 500
        assert response.text == "Internal Server Error"
    else:
        mode = path.removeprefix("rag_")
        response = client.post(
            f"/api/agents/rag/{mode}", json={"message": question, "knowledge_base_ids": bases}
        )
        if mode == "invoke":
            assert response.status_code == 500
            assert response.json()["code"] == "agent_error"
        else:
            names = [name for name, _ in sse_events(response.text)]
            assert ("error", {"code": "agent_error"}) in [
                (name, {"code": data.get("code")}) for name, data in sse_events(response.text)
            ]
            assert "final" not in names
    assert models.calls == []
    failed = [r for r in caplog.records if r.name == "forge.search" and "search_failed" in r.msg]
    assert len(failed) == 1
    assert failed[0].getMessage() == (
        f"search_failed organization_id={world.acme} user_id={world.eve.id}"
        " error_class=SyntaxError sqlstate=42601"
    )
    for text in (response.text, caplog.text, repr([r.__dict__ for r in caplog.records])):
        assert SECRET_WORD not in text and SECRET_WORD.lower() not in text
        assert "tsquery" not in text


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_embedding_service_down_unchanged(kb_world: World, path: str) -> None:
    """AC-21, FR-22: the embedding service down: the 503 `embedding_model_unavailable` of spec
    004; the search by the words does not replace it."""
    world = kb_world
    world.indexed_document(world.contrats, ["Le dossier CTR-2024-118."], name="Cadre.pdf")
    models = FakeModels(by_model={CLAUDE: ["jamais"]})
    down = FakeEmbedder(available=False)
    client = world.client_as(world.eve, world.acme, embedder=down, models=models)
    bases = [str(world.contrats.id)]
    if path == "recherche":
        response = client.post(SEARCH, json={"query": "CTR-2024-118", "knowledge_base_ids": bases})
    else:
        response = client.post(
            "/api/agents/rag/invoke", json={"message": "CTR-2024-118", "knowledge_base_ids": bases}
        )
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "embedding_model_unavailable"
    assert models.calls == []
