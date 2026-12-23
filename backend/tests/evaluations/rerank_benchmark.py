"""Spec 010 paired timing on the tuning split (T002 and T003).

Run with `python -m tests.evaluations.rerank_benchmark` from backend/.
Uses the v3 evaluation cache, the direct search API and the disposable forge_test database.
Pass `--real` for the installed models. Use `--candidates` and `--timeout` to test a profile.
"""

import argparse
import asyncio
import math
import time
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median
from unittest.mock import patch
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.core.clock import Clock
from app.core.config import Settings
from app.ingestion.embedder import expected_model_id
from app.ingestion.embedding_service import EmbeddingClient
from app.ingestion.rerank_service import MICRO_BATCH, load_scorer, model_dir, model_present
from app.schemas.search import SearchResults
from app.services import drive_access
from app.services.drive_connections import DriveConnections
from app.services.rerank import CANDIDATE_LIMIT, Reranker
from tests.conftest import database_url_from_env
from tests.evaluations.campaign import (
    CampaignChain,
    CampaignStopped,
    ForgeEvalBackend,
    RecordedModels,
    bge_m3_tokens,
    real_index,
)
from tests.evaluations.capture import (
    AllowlistGuard,
    CachedEmbedder,
    CampaignRecorder,
    RecordingEmbedder,
    ReplayEmbedder,
    capture_models,
)
from tests.evaluations.chain import (
    EMBEDDING_SERVICE_TARGET,
    CampaignDriveAccess,
    IndexCache,
    campaign_environment,
    campaign_settings,
    embedding_service_child,
)
from tests.evaluations.dataset import load, load_registry, version_status
from tests.evaluations.execution import (
    MEMORY_THRESHOLDS,
    CampaignRefused,
    available_memory_gib,
    default_models,
)

RESULT_LIMIT = 8
SAMPLE_SIZE = 30
WARMUP = 5
BUDGET_SECONDS = 2.0
MIN_FREE_WITH_EMBEDDINGS_GIB = MEMORY_THRESHOLDS["reranking"]


@dataclass(frozen=True)
class Scoring:
    scores: list[float]
    work_ms: float
    memory_gib: float


@dataclass(frozen=True)
class Attempt:
    accepted: bool
    wait_ms: float
    work: Scoring


class TimedReranker:
    """The local CPU timing probe. Search can return while the current micro-batch drains."""

    def __init__(self, path: Path, worker: ThreadPoolExecutor, timeout: float) -> None:
        self._score = load_scorer(path)
        self._worker = worker
        self._timeout = timeout
        self._pending: Future[Scoring] | None = None
        self._accepted = False
        self._wait_ms = 0.0
        self._work("Protocole de test.", ["Passage fictif d'échauffement."], math.inf)

    def _work(self, question: str, passages: Sequence[str], deadline: float) -> Scoring:
        started = time.perf_counter()
        scores: list[float] = []
        memory = available_memory_gib().gib
        for offset in range(0, len(passages), MICRO_BATCH):
            if time.perf_counter() >= deadline:
                break
            batch = passages[offset : offset + MICRO_BATCH]
            logits = self._score(question, batch)
            if len(logits) != len(batch) or not all(math.isfinite(score) for score in logits):
                raise CampaignStopped("Le reclasseur a rendu des scores invalides.")
            scores.extend(logits)
            memory = min(memory, available_memory_gib().gib)
        return Scoring(scores, (time.perf_counter() - started) * 1000, memory)

    async def within_budget(self, question: str, passages: Sequence[str]) -> list[float] | None:
        assert self._pending is None
        started = time.perf_counter()
        deadline = started + self._timeout
        self._pending = self._worker.submit(self._work, question, passages, deadline)
        pending = asyncio.wrap_future(self._pending)
        result = None
        with suppress(TimeoutError):
            result = await asyncio.wait_for(
                asyncio.shield(pending), max(0.0, deadline - time.perf_counter())
            )
        finished = time.perf_counter()
        self._wait_ms = (finished - started) * 1000
        self._accepted = (
            result is not None and len(result.scores) == len(passages) and finished <= deadline
        )
        return result.scores if result is not None and self._accepted else None

    def drain(self) -> Attempt:
        assert self._pending is not None
        work = self._pending.result()
        self._pending = None
        return Attempt(self._accepted, self._wait_ms, work)


def latency(samples: Sequence[float]) -> str:
    ordered = sorted(samples)
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
    return f"médiane {median(ordered):.1f} ms, p95 {p95:.1f} ms"


def measure(
    chain: CampaignChain,
    questions: Sequence[str],
    scorer: TimedReranker | None = None,
    *,
    candidate_limit: int = CANDIDATE_LIMIT,
) -> None:
    if chain.drive is None:
        raise CampaignStopped("Le banc attend le Drive fictif du corpus v3.")
    chain.drive.connect("eve")
    client = chain.personas["eve"].client
    contracts = str(chain.bases["Contrats"])
    scopes = (
        ("Sans Drive", [contracts]),
        ("Avec Drive simulé", [contracts, str(chain.bases["Contrats Drive"])]),
    )
    timings: dict[tuple[str, bool], list[float]] = {}
    attempts: dict[str, list[Attempt]] = {label: [] for label, _ in scopes}
    candidates: list[int] = []
    memory: list[float] = []
    drive_hits = 0
    changed_orders = 0
    retrieve = drive_access.readable_passages

    async def reranked_passages(
        engine: AsyncEngine,
        principal: Principal,
        organization_id: UUID,
        kb_ids: Sequence[UUID],
        vector: Sequence[float],
        model_id: str,
        k: int,
        *,
        question: str,
        drive: DriveConnections | None,
        permitted: bool,
        settings: Settings,
        clock: Clock,
        reranker: Reranker | None = None,
    ) -> drive_access.Retrieval:
        retrieval = await retrieve(
            engine,
            principal,
            organization_id,
            kb_ids,
            vector,
            model_id,
            candidate_limit,
            question=question,
            drive=drive,
            permitted=permitted,
            settings=settings,
            clock=clock,
            reranker=reranker,
        )
        candidates.append(len(retrieval.passages))
        if scorer is None:
            ordered = retrieval.passages[::-1]
        else:
            scores = await scorer.within_budget(question, [p.text for p in retrieval.passages])
            ordered = retrieval.passages
            if scores is not None:
                scored = zip(retrieval.passages, scores, strict=True)
                ordered = [p for p, _ in sorted(scored, key=lambda pair: pair[1], reverse=True)]
        passages = ordered[:k]
        usage = replace(
            retrieval.usage, passages=sum(p.drive_file_id is not None for p in passages)
        )
        return replace(retrieval, passages=passages, usage=usage)

    for index, question in enumerate([*questions[:WARMUP], *questions]):
        measured = index >= WARMUP
        scope_order = scopes if index % 2 == 0 else scopes[::-1]
        mode_order = (False, True) if index % 2 == 0 else (True, False)
        for label, bases in scope_order:
            hits_by_mode = {}
            attempt = None
            for rerank in mode_order:
                started = time.perf_counter()
                with patch.object(
                    drive_access, "readable_passages", reranked_passages if rerank else retrieve
                ):
                    response = client.post(
                        "/api/knowledge-bases/search",
                        json={
                            "query": question,
                            "knowledge_base_ids": bases,
                            "limit": RESULT_LIMIT,
                        },
                    )
                elapsed = (time.perf_counter() - started) * 1000
                if response.status_code != 200:
                    raise CampaignStopped(
                        f"Recherche directe refusée, HTTP {response.status_code}."
                    )
                hits = SearchResults.model_validate(response.json()).hits
                if [hit.rank for hit in hits] != list(range(1, len(hits) + 1)):
                    raise CampaignStopped("Rangs de réponse incohérents.")
                if rerank and scorer is not None:
                    attempt = scorer.drain()
                if measured:
                    timings.setdefault((label, rerank), []).append(elapsed)
                    hits_by_mode[rerank] = tuple((hit.chunk_id, hit.score) for hit in hits)
                    drive_hits += sum(hit.drive_path is not None for hit in hits)
                    memory.append(available_memory_gib().gib)
            if measured:
                changed = hits_by_mode[False] != hits_by_mode[True]
                changed_orders += changed
                if attempt is not None:
                    if not attempt.accepted and changed:
                        raise CampaignStopped("Le retour à l'hybride a changé les résultats.")
                    attempts[label].append(attempt)
        if scorer is not None:
            if index + 1 == WARMUP:
                print("Échauffement terminé.", flush=True)
            elif measured and (index + 1 - WARMUP) % 5 == 0:
                print(f"{index + 1 - WARMUP}/{len(questions)} paires par périmètre.", flush=True)

    measured_candidates = candidates[len(scopes) * WARMUP :]
    if (
        max(measured_candidates, default=0) < min(candidate_limit, RESULT_LIMIT + 1)
        or not drive_hits
        or (scorer is None and not changed_orders)
    ):
        raise CampaignStopped(
            "Banc incomplet. "
            f"Plus grand lot {max(measured_candidates, default=0)}, "
            f"passages Drive {drive_hits}, réponses modifiées {changed_orders}."
        )
    for label, _ in scopes:
        rerank_label = "reclasseur factice" if scorer is None else "tentative de reclassement"
        for rerank, mode in ((False, "hybride"), (True, rerank_label)):
            samples = timings[label, rerank]
            print(f"{label}, {mode} · n={len(samples)}, {latency(samples)}")
        if attempts[label]:
            local_attempts = attempts[label]
            accepted = sum(attempt.accepted for attempt in local_attempts)
            scored = [len(attempt.work.scores) for attempt in local_attempts]
            wait = [attempt.wait_ms for attempt in local_attempts]
            work = [attempt.work.work_ms for attempt in local_attempts]
            memory.extend(attempt.work.memory_gib for attempt in local_attempts)
            print(
                f"{label} · {accepted}/{len(local_attempts)} lots dans le délai, "
                f"{min(scored)} à {max(scored)} scores par lot avant arrêt, "
                f"attente {latency(wait)}, calcul jusqu'à l'arrêt {latency(work)}."
            )
    print(f"Lots mesurés de {min(measured_candidates)} à {max(measured_candidates)} candidats.")
    print(
        f"{changed_orders} réponses modifiées, {drive_hits} passages Drive rendus, "
        f"{min(memory):.2f} Gio libres au minimum."
    )


def check_rerank_memory(stage: str) -> None:
    memory = available_memory_gib().gib
    if memory < MIN_FREE_WITH_EMBEDDINGS_GIB:
        raise CampaignStopped(
            f"RAM libre {stage} : {memory:.2f} Gio. "
            f"Le banc de mise au point requiert {MIN_FREE_WITH_EMBEDDINGS_GIB:.2f} Gio "
            "pour couvrir le pic observé et garder 1 Gio de marge."
        )


def run(
    *, real: bool = False, candidates: int = CANDIDATE_LIMIT, timeout: float = BUDGET_SECONDS
) -> None:
    base = Settings()
    path = model_dir(base)
    if real:
        if not model_present(path):
            raise CampaignStopped("Les poids du reclasseur local épinglé sont incomplets.")
        check_rerank_memory("avant chargement")
    dataset = load()
    status = version_status(dataset, load_registry())
    questions = [q.text for q in dataset.questions if q.part == "tuning" and q.has_answer][
        :SAMPLE_SIZE
    ]
    if (
        status.number != 3
        or not status.published
        or status.problems
        or len(questions) != SAMPLE_SIZE
    ):
        raise CampaignStopped(
            "Le banc attend les trente questions de mise au point du corpus v3 publié."
        )

    cache = IndexCache()
    count_tokens = bge_m3_tokens(base)
    key, index = real_index(dataset, base, cache, count_tokens)
    if not index.reusable:
        raise CampaignStopped(f"Le cache d'index v3 est incomplet, {index.describe()}.")
    mode = "Modèles réels" if real else "Vecteurs rejoués et reclasseur factice"
    print(f"{mode}, {candidates} candidats, délai de {timeout:g} s. Clé d'index {key}.", flush=True)
    urls = {
        name: database_url_from_env(name)
        for name in ("TEST_DATABASE_URL", "TEST_DATABASE_OWNER_URL", "TEST_DATABASE_WORKER_URL")
    }
    backend = ForgeEvalBackend(1, base=base, urls=urls, dataset=dataset, cache=cache)
    guard = AllowlistGuard()
    with guard.installed(), campaign_environment(), backend.space() as folder, ExitStack() as stack:
        settings = campaign_settings(
            1, base, urls=urls, originals=folder, drive=CampaignDriveAccess.drawn()
        )
        model = expected_model_id(settings)
        embedder: ReplayEmbedder | EmbeddingClient = ReplayEmbedder(cache, model)
        scorer = None
        if real:
            child = stack.enter_context(embedding_service_child(EMBEDDING_SERVICE_TARGET, base))
            embedder = EmbeddingClient(settings.model_copy(update=child.address.overrides()))
            check_rerank_memory("avec les embeddings actifs")
            worker = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            scorer = TimedReranker(path, worker, timeout)
            print("Les deux modèles locaux sont prêts.", flush=True)
        with backend.phase_a(
            settings,
            models=RecordedModels(capture_models(), CampaignRecorder()),
            entries=default_models(settings),
            api_embedder=RecordingEmbedder(embedder, IndexCache(folder / "queries")),
            worker_embedder=CachedEmbedder(cache, model, count_tokens),
        ) as chain:
            measure(chain, questions, scorer, candidate_limit=candidates)
    if guard.refusals or any(backend.remaining_bytes().values()) or backend.temporary_left():
        raise CampaignStopped(
            "Tentative réseau externe ou espace de test incomplet après nettoyage."
        )
    print("Base de test nettoyée. Aucune connexion externe tentée.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Mesures appariées de reclassement sur v3.")
    parser.add_argument("--real", action="store_true", help="Utiliser les deux modèles locaux.")
    parser.add_argument("--candidates", type=int, default=CANDIDATE_LIMIT)
    parser.add_argument("--timeout", type=float, default=BUDGET_SECONDS)
    options = parser.parse_args()
    if not RESULT_LIMIT <= options.candidates <= CANDIDATE_LIMIT:
        parser.error(f"--candidates doit être compris entre {RESULT_LIMIT} et {CANDIDATE_LIMIT}.")
    if not math.isfinite(options.timeout) or options.timeout <= 0:
        parser.error("--timeout doit être un nombre positif de secondes.")
    try:
        run(real=options.real, candidates=options.candidates, timeout=options.timeout)
    except CampaignRefused as error:
        raise SystemExit(str(error)) from None
