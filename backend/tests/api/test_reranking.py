from collections.abc import Sequence
from contextlib import asynccontextmanager
from uuid import UUID

import pytest

from app.agents.rag.citations import short_id
from app.ingestion.embedding_service import listen
from app.ingestion.rerank_service import RerankService
from app.services import drive_access
from app.services.rerank import RerankFailure, RerankUnavailable
from tests.api.test_drive_intersection import checks_of, open_citation, rag, received
from tests.api.test_hybrid_drive import LIMIT_QUESTION, X_TEXT, LimitWorld
from tests.api.test_rag_agent import CLAUDE
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels
from tests.ingestion.test_rerank_service import KEY

SEARCH = "/api/knowledge-bases/search"


def payload(world: World, limit: int) -> dict:
    return {"query": LIMIT_QUESTION, "knowledge_base_ids": [str(world.contrats.id)], "limit": limit}


class SelectPassage:
    def __init__(self, target: str) -> None:
        self.target = target
        self.calls: list[list[str]] = []

    async def score(self, question: str, texts: Sequence[str]) -> list[float]:
        self.calls.append(list(texts))
        return [float(text == self.target) for text in texts]


def test_reranking_uses_only_authorized_passages_for_direct_search_and_rag(
    drive_world: World, fake_drive: FakeDrive, monkeypatch
) -> None:
    world = drive_world
    limits = LimitWorld(world, fake_drive)
    forbidden_drive = limits.add_unreadable()
    confidential = world.indexed_document(world.rh, ["Acme RH secret passage."])
    world.indexed_document(world.ventes, ["Globex secret passage."])

    models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]", "[NOT_FOUND]"]})
    client = world.client_as(world.eve, world.acme, models=models)
    hybrid = client.post(SEARCH, json=payload(world, 20)).json()["hits"]
    target = hybrid[15]["text"]
    target_id = hybrid[15]["chunk_id"]
    reply = f"Fait [{short_id(UUID(target_id))}]. Candidat [{short_id(confidential.chunks[0])}]."
    models.by_model[CLAUDE] = [reply, reply]
    transactions = 0
    transaction = drive_access.organization_transaction

    @asynccontextmanager
    async def track(*args, **kwargs):
        nonlocal transactions
        transactions += 1
        try:
            async with transaction(*args, **kwargs) as db:
                yield db
        finally:
            transactions -= 1

    class OutsideTransaction(SelectPassage):
        async def score(self, question: str, texts: Sequence[str]) -> list[float]:
            assert transactions == 0
            return await super().score(question, texts)

    monkeypatch.setattr(drive_access, "organization_transaction", track)
    reranker = OutsideTransaction(target)
    client.app.state.reranker = reranker

    narrow = client.post(SEARCH, json=payload(world, 8))
    wide = client.post(SEARCH, json=payload(world, 20))
    assert narrow.status_code == wide.status_code == 200
    hits = narrow.json()["hits"]
    assert hits == wide.json()["hits"][:8]
    assert hits[0] == hybrid[15] | {"rank": 1}
    assert (world.eve.email, forbidden_drive.id) in checks_of(fake_drive)

    for turn, mode in enumerate(("invoke", "stream"), start=1):
        response = rag(client, LIMIT_QUESTION, kb_id=world.contrats.id, mode=mode)
        assert response.status_code == 200, response.text
        assert len(models.received) == turn
        model_text = "\n".join(str(message.content) for message in models.received[-1])
        ordered = [
            text for _, text in sorted((model_text.index(h["text"]), h["text"]) for h in hits)
        ]
        assert ordered == [hit["text"] for hit in hits]
        if mode == "invoke":
            answer = response.json()
            assert [cite["chunk_id"] for cite in answer["rag"]["citations"]] == [target_id]
            opened = open_citation(
                world, world.eve, answer["thread_id"], answer["rag"]["message_id"]
            )
            assert opened["status"] == "available"
            assert opened["citation"]["chunk_id"] == target_id
    assert len(reranker.calls) == 4
    assert all(len(batch) == 50 for batch in reranker.calls)
    assert all(batch == reranker.calls[0] for batch in reranker.calls)
    for forbidden in (X_TEXT, "Acme RH secret passage.", "Globex secret passage."):
        assert forbidden not in reranker.calls[0]
        assert forbidden not in received(models)


def test_operator_setting_connects_the_regular_search_to_the_local_service(kb_world: World) -> None:
    world = kb_world
    world.indexed_document(world.contrats, [f"Passage {n}." for n in range(10)])
    normal = world.client_as(world.eve, world.acme).post(SEARCH, json=payload(world, 20))
    assert normal.status_code == 200
    target = normal.json()["hits"][-1]

    def scorer(question: str, texts: Sequence[str]) -> list[float]:
        return [float(text == target["text"]) for text in texts]

    with RerankService(scorer, KEY, listen("127.0.0.1", 0), timeout=30) as service:
        client = world.client_as(
            world.eve,
            world.acme,
            settings={
                "rerank_enabled": True,
                "rerank_service_key": KEY.decode(),
                "rerank_service_port": service.address[1],
                "rerank_timeout_seconds": 30,
            },
        )
        ranked = client.post(SEARCH, json=payload(world, 8))
    assert ranked.status_code == 200
    assert ranked.json()["hits"][0] == target | {"rank": 1}


@pytest.mark.parametrize("reason", ["unavailable", "timeout", "invalid_response"])
def test_reranking_falls_back_to_the_exact_hybrid_response(kb_world: World, reason, caplog) -> None:
    for n in range(10):
        kb_world.indexed_document(kb_world.contrats, [f"Passage témoin {n}."])
    client = kb_world.client_as(kb_world.eve, kb_world.acme)
    body = payload(kb_world, 8)
    original = client.post(SEARCH, json=body)
    assert original.status_code == 200

    class FailingReranker:
        async def score(self, question: str, texts: Sequence[str]) -> list[float]:
            raise RerankUnavailable(reason)

    client.app.state.reranker = FailingReranker()
    # No level forced: the API sets none, so only WARNING and above come out of it (FR-6).
    fallback = client.post(SEARCH, json=body)
    assert fallback.status_code == 200
    assert fallback.json() == original.json()
    assert f"rerank_fallback reason={reason} candidates=10" in caplog.text
    assert LIMIT_QUESTION not in caplog.text
    assert "Passage témoin" not in caplog.text


@pytest.mark.parametrize("mode", ["invoke", "stream"])
@pytest.mark.parametrize("reason", ["unavailable", "timeout", "invalid_response"])
def test_rag_falls_back_to_the_exact_hybrid_passages(
    kb_world: World, reason: RerankFailure, mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-6: when the reranker fails, the RAG gives the model the passages of the hybrid search,
    in its order; the reason is logged, without any content."""
    for n in range(10):
        kb_world.indexed_document(kb_world.contrats, [f"Passage témoin {n}."])
    models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]", "[NOT_FOUND]"]})
    client = kb_world.client_as(
        kb_world.eve, kb_world.acme, models=models, settings={"rag_robust_steps": False}
    )

    class FailingReranker:
        async def score(self, question: str, texts: Sequence[str]) -> list[float]:
            raise RerankUnavailable(reason)

    for reranker in (None, FailingReranker()):
        client.app.state.reranker = reranker
        response = rag(client, LIMIT_QUESTION, kb_id=kb_world.contrats.id, mode=mode)
        assert response.status_code == 200, response.text

    hybrid, fallback = ([str(m.content) for m in call] for call in models.received)
    assert "Passage témoin" in "".join(hybrid)
    assert fallback == hybrid
    assert f"rerank_fallback reason={reason} candidates=10" in caplog.text
    assert LIMIT_QUESTION not in caplog.text
    assert "Passage témoin" not in caplog.text
