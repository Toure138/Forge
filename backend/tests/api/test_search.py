"""Direct search (spec 004, T040; plan « Contrat API », P10, R8, « Journal d'usage »; FR-37 to
FR-40, FR-52, FR-67; AC-38, AC-46, AC-47, AC-48, AC-49, AC-81 on the search side).

POST /api/knowledge-bases/search  body `SearchRequest` -> `SearchResults`

The route declares `knowledge_bases:use`, then requires every base asked for to be readable
(`kb:read`, `knowledge_bases.require_readable`): one base that is not refuses the whole request
with its own answer, BEFORE the question is turned into a vector. The question is embedded by the
application's embedder (`create_app(…, embedder=)`; here `FakeEmbedder`), then searched by
`services.search.search` (membership filtered in the SQL), and the search is logged in the usage
log (`knowledge_base.search`: bases, number of passages, documents; never the question). An
embedding service that is down or too slow gives 503 `embedding_model_unavailable`, with no
search and no usage entry. No chat model is ever called.

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme, confidential:
Alice owner), « Ventes » (Globex: Gina owner).
"""

import logging
import math
import threading
import time
import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from app.services import search as search_service
from tests.conftest import create_test_app
from tests.factories import Block, KnowledgeBase, Person, World
from tests.fakes.embedder import DIMENSION, FakeEmbedder
from tests.fakes.models import FakeModels

SEARCH = "/api/knowledge-bases/search"
KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
NOT_A_MEMBER = {
    "code": "not_a_knowledge_base_member",
    "message": "You are not a member of this knowledge base.",
}
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}
EMBEDDING_UNAVAILABLE = {
    "code": "embedding_model_unavailable",
    "message": "The embedding model is unavailable. Try again later.",
}
QUESTION = "Quel est le délai de préavis Zorglub ?"


class SpyEmbedder(FakeEmbedder):
    """A `FakeEmbedder` that records the questions it embeds."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.queries: list[str] = []

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return super().embed_query(text)


class SlowEmbedder(FakeEmbedder):
    """An embedding service that does not answer until `release` is set (at most 10 s)."""

    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()

    def embed_query(self, text: str) -> list[float]:
        self.release.wait(10)
        return super().embed_query(text)


# Spec 006: the usage of Drive in every usage entry; nobody is connected and nothing is mounted.
NO_DRIVE = {
    "drive_passages": 0,
    "drive_prefiltered": 0,
    "drive_excluded_live": 0,
    "drive_checks": 0,
    "drive_checks_ms": 0,
    "drive_connection": "not_connected",
}


@pytest.fixture
def searches(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Every call of `services.search.search` made by the application meanwhile."""
    calls: list[tuple[Any, ...]] = []
    original = search_service.search

    async def spy(*args: Any, **kwargs: Any) -> list[search_service.Passage]:
        calls.append(args)
        return await original(*args, **kwargs)

    monkeypatch.setattr(search_service, "search", spy)
    return calls


def unit(*weights: tuple[int, float]) -> list[float]:
    vector = [0.0] * DIMENSION
    for index, weight in weights:
        vector[index] = weight
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


def body(bases: Sequence[KnowledgeBase | uuid.UUID], query: str = QUESTION, **extra: Any) -> Any:
    ids = [str(kb.id if isinstance(kb, KnowledgeBase) else kb) for kb in bases]
    return {"query": query, "knowledge_base_ids": ids, **extra}


def searcher(world: World, person: Person, **options: Any) -> TestClient:
    client: TestClient = world.client_as(person, world.acme, **options)
    return client


def usage_entries(world: World, org: uuid.UUID) -> list[dict[str, Any]]:
    return [e for e in world.audit(org) if e["action"] == "knowledge_base.search"]


def test_direct_search_ordered_with_address_and_score(kb_world: World) -> None:
    """AC-49 (US-5, FR-40, FR-52), AC-81 (search side): Eve searches « Contrats »: the passages
    come nearest first, ranked from 1, each with its document, base, address, text, score and
    embedding model; no chat model is called; the usage log gets one `knowledge_base.search`
    entry by Eve with the bases, the number of passages and the documents, and never the
    question; Bob (`audit:read`) reads it, Carole may not. Spec 007: the question shares no word
    with the passages (« préavis » would rank the shorter passage first by the words), so the
    order is the one by the sense (FR-7)."""
    world = kb_world
    question = "Quel délai Zorglub ?"
    embedder = SpyEmbedder(
        overrides={
            question: unit((0, 1.0)),
            "Le préavis est de trois mois.": unit((0, 1.0)),
            "Le préavis peut être réduit.": unit((0, 1.0), (1, 1.0)),
            "Annexe sans rapport.": unit((2, 1.0)),
        }
    )
    main = world.indexed_document(
        world.contrats,
        [
            Block("Le préavis est de trois mois.", heading_path=("Contrat", "Article 4"), page=2),
            Block("Annexe sans rapport.", page=None),
        ],
        name="Contrat <b>cadre</b>.pdf",
        embedder=embedder,
    )
    other = world.indexed_document(
        world.contrats,
        [Block("Le préavis peut être réduit.", page=5, page_end=6)],
        name="Avenant.pdf",
        embedder=embedder,
    )
    models = FakeModels(default=["never"])
    client = searcher(world, world.eve, embedder=embedder, models=models)

    response = client.post(SEARCH, json=body([world.contrats], question))

    assert response.status_code == 200, response.text
    hits = response.json()["hits"]
    kb = str(world.contrats.id)
    assert [{k: v for k, v in hit.items() if k != "score"} for hit in hits] == [
        {
            "rank": 1,
            "chunk_id": str(main.chunks[0]),
            "document_id": str(main.id),
            "document_name": "Contrat <b>cadre</b>.pdf",
            "knowledge_base_id": kb,
            "address": {
                "location_kind": "page",
                "page_start": 2,
                "page_end": 2,
                "heading_path": ["Contrat", "Article 4"],
            },
            "text": "Le préavis est de trois mois.",
            "embedding_model": "fake-embedder@1",
            "drive_path": None,
        },
        {
            "rank": 2,
            "chunk_id": str(other.chunks[0]),
            "document_id": str(other.id),
            "document_name": "Avenant.pdf",
            "knowledge_base_id": kb,
            "address": {
                "location_kind": "page",
                "page_start": 5,
                "page_end": 6,
                "heading_path": [],
            },
            "text": "Le préavis peut être réduit.",
            "embedding_model": "fake-embedder@1",
            "drive_path": None,
        },
        {
            "rank": 3,
            "chunk_id": str(main.chunks[1]),
            "document_id": str(main.id),
            "document_name": "Contrat <b>cadre</b>.pdf",
            "knowledge_base_id": kb,
            "address": {
                "location_kind": "none",
                "page_start": None,
                "page_end": None,
                "heading_path": [],
            },
            "text": "Annexe sans rapport.",
            "embedding_model": "fake-embedder@1",
            "drive_path": None,
        },
    ]
    scores = [hit["score"] for hit in hits]
    for score, expected in zip(scores, (1.0, 1 / math.sqrt(2), 0.0), strict=True):
        assert math.isclose(score, expected, abs_tol=1e-6)
    assert embedder.queries == [question]
    assert models.calls == [] and models.built == []

    entries = usage_entries(world, world.acme)
    assert [
        (e["actor_user_id"], e["outcome"], e["target_type"], e["target_id"], e["details"])
        for e in entries
    ] == [
        (
            world.eve.id,
            "success",
            None,
            None,
            {
                "knowledge_base_ids": kb,
                "passages": 3,
                # Spec 007 (FR-23): no word of the question in the passages.
                "passages_sense_only": 3,
                "passages_words_only": 0,
                "passages_both": 0,
                "document_ids": f"{main.id},{other.id}",
                **NO_DRIVE,
            },
        )
    ]
    everything = repr(world.audit(world.acme))
    assert "Zorglub" not in everything and "préavis" not in everything
    assert "cadre" not in everything and "Avenant" not in everything

    read = world.client_as(world.bob, world.acme).get("/api/organization/audit")
    assert read.status_code == 200, read.text
    listed = [item for item in read.json()["items"] if item["action"] == "knowledge_base.search"]
    assert [(item["actor"]["user_id"], item["details"]["passages"]) for item in listed] == [
        (str(world.eve.id), 3)
    ]
    denied = world.client_as(world.carole, world.acme).get("/api/organization/audit")
    assert (denied.status_code, denied.json()) == (403, PERMISSION_DENIED)


def test_search_limit_and_several_bases(kb_world: World) -> None:
    """FR-40: `limit` passages at most, across every base asked for; the usage entry lists the
    bases in the order asked, the documents in the order of the passages, each once."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.eve: "owner"})
    a = world.indexed_document(world.contrats, ["préavis un", "préavis deux"], name="a.pdf")
    b = world.indexed_document(projets, ["préavis trois"], name="b.pdf")
    client = searcher(world, world.eve)

    hits = client.post(SEARCH, json=body([projets, world.contrats], "préavis")).json()["hits"]
    limited = client.post(SEARCH, json=body([projets, world.contrats], "préavis", limit=2))

    assert sorted(hit["chunk_id"] for hit in hits) == sorted(map(str, (*a.chunks, *b.chunks)))
    assert [hit["rank"] for hit in limited.json()["hits"]] == [1, 2]
    first = usage_entries(world, world.acme)[0]["details"]
    assert first["knowledge_base_ids"] == f"{projets.id},{world.contrats.id}"
    assert first["passages"] == 3
    documents = [hit["document_id"] for hit in hits]
    assert first["document_ids"] == ",".join(dict.fromkeys(documents))


def test_mixed_readable_and_unreadable_bases_refused_whole(
    kb_world: World, searches: list[tuple[Any, ...]]
) -> None:
    """AC-47 (FR-40, FR-4): Eve asks for « Contrats » and « RH » together: the whole request gets
    the answer of a base that does not exist, whatever the order, and no vector is computed, no
    search is made, nothing is logged in the usage log. A base of another organization, or one
    that does not exist, gets the same answer. Bob, Admin and member of no base, gets the
    explicit, audited refusal of FR-13; Dave, Guest, the refusal of `knowledge_bases:use`."""
    world = kb_world
    world.indexed_document(world.contrats, [QUESTION])
    world.indexed_document(world.rh, [QUESTION])
    embedder = SpyEmbedder()
    eve = searcher(world, world.eve, embedder=embedder)

    for bases in (
        [world.contrats, world.rh],
        [world.rh, world.contrats],
        [world.contrats, world.ventes],
        [world.contrats, uuid.uuid4()],
    ):
        response = eve.post(SEARCH, json=body(bases))
        assert (response.status_code, response.json()) == (404, KB_NOT_FOUND)

    before = world.audit(world.acme)
    bob = searcher(world, world.bob, embedder=embedder).post(SEARCH, json=body([world.contrats]))
    assert (bob.status_code, bob.json()) == (403, NOT_A_MEMBER)
    dave = searcher(world, world.dave, embedder=embedder).post(SEARCH, json=body([world.contrats]))
    assert (dave.status_code, dave.json()) == (403, PERMISSION_DENIED)
    assert [(e["actor_user_id"], e["action"]) for e in world.audit(world.acme)[len(before) :]] == [
        (world.bob.id, "knowledge_base.access_denied"),
        (world.dave.id, "permission.denied"),
    ]

    assert embedder.queries == []
    assert searches == []
    assert usage_entries(world, world.acme) == []

    # The spies do see a search allowed: one vector, one search, one usage entry.
    assert eve.post(SEARCH, json=body([world.contrats])).status_code == 200
    assert (embedder.queries, len(searches)) == ([QUESTION], 1)
    assert len(usage_entries(world, world.acme)) == 1


def test_only_indexed_documents_are_searched(kb_world: World) -> None:
    """AC-48 (FR-38): documents « pending », « processing » and « error » whose text matches the
    question exactly never come out; the indexed one does."""
    world = kb_world
    indexed = world.indexed_document(world.contrats, [QUESTION], name="indexed.pdf")
    for name, status, reason in (
        ("pending.pdf", "pending", None),
        ("processing.pdf", "processing", None),
        ("error.pdf", "error", "no_text"),
    ):
        document = world.indexed_document(world.contrats, [QUESTION], name=name).id
        world.worker_execute(
            world.acme,
            "UPDATE documents SET status = %s, error_reason = %s"
            " WHERE organization_id = %s AND id = %s",
            status,
            reason,
            world.acme,
            document,
        )
    world.document(world.contrats, "pending-sans-passage.pdf")

    response = searcher(world, world.eve).post(SEARCH, json=body([world.contrats]))

    assert response.status_code == 200, response.text
    assert [hit["document_id"] for hit in response.json()["hits"]] == [str(indexed.id)]


def test_other_embedding_model_version_never_returned(kb_world: World) -> None:
    """AC-38 (FR-32): passages made by « version 1 », the platform configured with « version 2 »:
    the version 1 passages never come out, and each passage names the model that made it."""
    world = kb_world
    v1, v2 = FakeEmbedder("fake-embedder@1"), FakeEmbedder("fake-embedder@2")
    world.indexed_document(world.contrats, [QUESTION], name="v1.pdf", embedder=v1)
    new = world.indexed_document(world.contrats, [QUESTION], name="v2.pdf", embedder=v2)

    response = searcher(world, world.eve, embedder=v2).post(SEARCH, json=body([world.contrats]))

    assert response.status_code == 200, response.text
    hits = response.json()["hits"]
    assert [(hit["document_id"], hit["embedding_model"]) for hit in hits] == [
        (str(new.id), "fake-embedder@2")
    ]


@pytest.mark.parametrize("mode", ["search", "rag"])
def test_closest_passage_in_forbidden_base_never_leaks(kb_world: World, mode: str) -> None:
    """AC-46 (US-9, FR-37, constitution XI): the embedder puts the passage of « RH » exactly on
    the question, and a passage of the same text in « Ventes » (Globex); Eve, reader of
    « Contrats » only, searches « Contrats » (`search`), or asks the RAG agent on it (`rag`, T048):
    only « Contrats » comes out, in the results, in the context the fake model receives and in the
    citations (the fake model cites the passage of « RH » too: removed)."""
    world = kb_world
    secret, allowed = "Salaires du comité de direction", "Grille des salaires publique"
    embedder = FakeEmbedder(
        overrides={
            QUESTION: unit((0, 1.0)),
            secret: unit((0, 1.0)),
            allowed: unit((0, 1.0), (1, 1.0)),
        }
    )
    kept = world.indexed_document(world.contrats, [allowed], embedder=embedder)
    forbidden = world.indexed_document(world.rh, [secret], embedder=embedder)
    world.indexed_document(world.ventes, [secret], embedder=embedder)

    if mode == "search":
        response = searcher(world, world.eve, embedder=embedder).post(
            SEARCH, json=body([world.contrats], limit=20)
        )

        assert response.status_code == 200, response.text
        hits = response.json()["hits"]
        assert [(hit["chunk_id"], hit["text"]) for hit in hits] == [(str(kept.chunks[0]), allowed)]
        assert secret not in response.text
        return

    draft = f"Grille [{kept.chunks[0].hex[:8]}], salaires [{forbidden.chunks[0].hex[:8]}]."
    models = FakeModels(default=[draft])
    response = searcher(world, world.eve, embedder=embedder, models=models).post(
        "/api/agents/rag/invoke",
        json={"message": QUESTION, "knowledge_base_ids": [str(world.contrats.id)]},
    )

    assert response.status_code == 200, response.text
    rag = response.json()["rag"]
    assert [(c["chunk_id"], c["text"]) for c in rag["citations"]] == [
        (str(kept.chunks[0]), allowed)
    ]
    assert response.json()["output"] == "Grille [1], salaires."
    [given] = models.received
    context = " ".join(str(message.content) for message in given)
    assert allowed in context
    assert secret not in context and forbidden.chunks[0].hex[:8] not in context
    assert secret not in response.text


def test_embedding_model_unavailable_is_503(
    kb_world: World, searches: list[tuple[Any, ...]], caplog: pytest.LogCaptureFixture
) -> None:
    """R8 (FR-30, FR-39): the embedding service stopped (`FakeEmbedder(available=False)`), then
    one that does not answer within `EMBEDDING_QUERY_TIMEOUT_SECONDS`: 503
    `embedding_model_unavailable`, within the delay, with no search and no usage entry; the rest
    of the API answers; the question is never logged."""
    caplog.set_level(logging.DEBUG)
    world = kb_world
    world.indexed_document(world.contrats, [QUESTION])

    stopped = searcher(world, world.eve, embedder=FakeEmbedder(available=False))
    response = stopped.post(SEARCH, json=body([world.contrats]))
    assert (response.status_code, response.json()) == (503, EMBEDDING_UNAVAILABLE)
    assert stopped.get(f"/api/knowledge-bases/{world.contrats.id}").status_code == 200

    slow = SlowEmbedder()
    client = searcher(
        world, world.eve, embedder=slow, settings={"embedding_query_timeout_seconds": 0.3}
    )
    began = time.monotonic()
    try:
        response = client.post(SEARCH, json=body([world.contrats]))
    finally:
        slow.release.set()
    assert time.monotonic() - began < 3
    assert (response.status_code, response.json()) == (503, EMBEDDING_UNAVAILABLE)

    assert searches == []
    assert usage_entries(world, world.acme) == []
    for record in caplog.records:
        assert "Zorglub" not in record.getMessage() + repr(record.args)


@pytest.mark.parametrize(
    ("payload", "settings"),
    [
        ({"query": ""}, {}),
        ({"query": "   "}, {}),
        ({"query": "x" * 2001}, {}),
        ({"knowledge_base_ids": []}, {}),
        ({"knowledge_base_ids": [str(uuid.uuid4()) for _ in range(11)]}, {}),
        ({"duplicate": True}, {}),
        ({"limit": 0}, {}),
        ({"limit": 21}, {}),
        ({"extra": "field"}, {}),
        ({"knowledge_base_ids": [str(uuid.uuid4()) for _ in range(3)]}, {"max_bases": 2}),
        ({"limit": 6}, {"max_results": 5}),
    ],
    ids=[
        "empty_query",
        "blank_query",
        "query_too_long",
        "no_base",
        "too_many_bases",
        "duplicate_base",
        "limit_zero",
        "limit_too_high",
        "unknown_field",
        "operator_max_bases",
        "operator_max_results",
    ],
)
def test_search_bounds_are_422(
    kb_world: World, payload: dict[str, Any], settings: dict[str, int]
) -> None:
    """Plan « Schémas » (`SearchRequest`): a query of 1 to 2 000 characters (the embedding
    service's bound; blanks only is empty), 1 to `RAG_MAX_KNOWLEDGE_BASES` distinct bases,
    `limit` 1 to `SEARCH_MAX_RESULTS`, no other field; a lower bound set by the operator is
    applied too. 422 of validation, no vector computed, no usage entry; at the bounds, 200."""
    world = kb_world
    embedder = SpyEmbedder()
    overrides = {
        "rag_max_knowledge_bases": settings.get("max_bases", 10),
        "search_max_results": settings.get("max_results", 20),
    }
    client = searcher(world, world.eve, embedder=embedder, settings=overrides)
    request = body([world.contrats]) | payload
    if payload.get("duplicate"):
        request = body([world.contrats, world.contrats])

    response = client.post(SEARCH, json=request)

    assert response.status_code == 422, response.text
    assert "detail" in response.json()
    assert embedder.queries == []
    assert usage_entries(world, world.acme) == []

    at_bounds = body([world.contrats], "x" * 2000, limit=overrides["search_max_results"])
    assert client.post(SEARCH, json=at_bounds).status_code == 200


def test_search_path_not_captured_by_kb_id(kb_world: World) -> None:
    """Plan « Contrat API », RP20: `/knowledge-bases/search` is declared before
    `/knowledge-bases/{kb_id}` (its router is included before the bases' one): « search » is
    never read as a base id."""
    world = kb_world
    response = searcher(world, world.eve).post(SEARCH, json=body([world.contrats]))
    assert response.status_code == 200, response.text
    assert response.json() == {"hits": [], "drive_notice": None}

    app = create_test_app(world.clock, world.fake_google, store=world.store)
    paths = [route.path for route in iter_route_contexts(app.routes)]
    assert paths.index(SEARCH) < paths.index("/api/knowledge-bases/{kb_id}")
