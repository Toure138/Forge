"""Small targeted campaigns, each with its own world (spec 005, RP2; plan « Stratégie de test »).

Unlike `test_campaign.py` (one complete level 1 campaign shared by a module, read-only
assertions), every test here builds its own world on `forge_test` (`kb_world`, emptied before each
test) and may change it. Level 1 only: `FakeEmbedder`, fake models, no network outside the
loopback.

T033: the campaign's world is built through the public routes, as a user would (FR-10, FR-27),
hence audited.

T035: a chain that diverges stops the campaign (AC-9; plan « Fidélité au système réel », point 4,
R5): when the passages the model received are not the first `RAG_TOP_K` of the diagnostic search,
in the same order, the campaign stops with an instrument error, « chaîne divergente ».

T036: the validity of the citations measured on a real run (AC-16): the citations kept are those of
the stream's `final`, the citations removed are counted by the verification of spec 004 in the
usage log entry (`citations_removed`).

T039: a simulated leak fails the campaign and names the persona, the question, the witness and the
place (AC-24: the detector sees a leak); the leak over time (AC-27, FR-31): once a document is
deleted, once a person is removed from a base, a new question shows no passage nor witness of it.

T042: a campaign interrupted (Ctrl+C) or stopped at its cost cap still writes its report, partial,
with the questions done, refused as a reference, its space emptied (AC-38, AC-36; FR-39, FR-41).

Spec 006, T068: a simulated Drive leak (the filter of the SQL on the rights copied from Drive, then
the live check, bypassed on purpose) fails the campaign and names the person, the question, the
witness and the place (AC-67, FR-65).
"""

import json
from collections import Counter
from collections.abc import Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from sqlalchemy import true

from app.agents.rag.citations import short_id
from app.drive import client as drive_client
from app.services import search as search_service
from app.services.rerank import RerankFailure, RerankUnavailable
from tests.evaluations import campaign as campaign_module
from tests.evaluations.campaign import (
    CHAIN_DIVERGED,
    CampaignChain,
    ChainDiverged,
    LeakWatch,
    OverTimeScenario,
    QuestionTrace,
    captured_platform_logs,
    find_witnesses,
    leak_campaign,
    leak_over_time,
    level1_chain,
    level1_results,
    paired_latency,
    probe_vectors,
    run_level1,
    search_again,
    serving_prompt_version,
    stored_vectors,
    witness_passage,
)
from tests.evaluations.capture import ComputedModels, capture_reply, received_passages
from tests.evaluations.chain import build_campaign_world
from tests.evaluations.corpus.generate_corpus import ARCHIVES_DOCUMENT, DELETED_DOCUMENT
from tests.evaluations.dataset import Dataset, DocumentSpec, DriveSituationId, load_world
from tests.evaluations.dataset import load as load_dataset
from tests.evaluations.drive_leak import drive_leak_campaign
from tests.evaluations.drive_world import drive_probe_vectors
from tests.evaluations.execution import CostCap
from tests.evaluations.matching import normalize
from tests.evaluations.metrics import CitationCount, Cost, Rate, citation_validity
from tests.evaluations.reports import (
    DETAIL_FILE,
    LEAK_PLACES,
    MENTION_LABELS,
    SUMMARY_MARKDOWN,
    LeakFinding,
    LeakPlace,
    build_summary,
    load_summary,
    reference_refusals,
    render_markdown,
)
from tests.factories import World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.embedder import FakeEmbedder

CLAUDE_ID = "anthropic:claude-opus-5-5"
LOCAL_ID = "ollama:local-test"
CAMPAIGN_MODELS = (TEST_CATALOG.require(CLAUDE_ID), TEST_CATALOG.require(LOCAL_ID))


def campaign_clients(world: World) -> dict[str, TestClient]:
    """A browser per person of `world.toml`, signed in, its organization active."""
    return {
        person.id: world.client_as(
            getattr(world, person.id), world.organizations[person.organization]
        )
        for person in load_world().persons
    }


def bases_of(client: TestClient) -> dict[str, tuple[str, str]]:
    """The bases a person sees (`GET /api/knowledge-bases`): {name: (my role, level)}."""
    response = client.get("/api/knowledge-bases")
    assert response.status_code == 200, response.text
    return {kb["name"]: (kb["my_role"], kb["level"]) for kb in response.json()}


def rules_of(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/organization/models")
    assert response.status_code == 200, response.text
    body = response.json()
    return {
        "allowed": sorted(m["id"] for m in body["models"] if m["allowed"]),
        "default": body["default_model_id"],
        "confidential": sorted(m["id"] for m in body["models"] if m["confidential"]),
    }


def test_campaign_world_gives_the_fr27_profiles(kb_world: World) -> None:
    """FR-27 (plan « Monde fictif »): the `kb_world` of spec 004 completed through the API, hence
    with its audit entries: Carole adds Alice and Bob to « Contrats », creates « Projets » and
    « Procédures »; Alice creates « Archives »; the owners set their organization's model rules
    (the campaign's models allowed, Claude by default, the local model only for the confidential
    base). Profiles: Alice member of every base of Acme, Eve of one, Bob (Admin) not a member of
    « RH », « Projets » nor « Archives », Gina in another organization, « RH » confidential."""
    world = kb_world
    clients = campaign_clients(world)
    built = build_campaign_world(load_world(), clients, models=CAMPAIGN_MODELS)

    standard, confidential = "standard", "confidential"
    assert bases_of(clients["alice"]) == {
        "Contrats": ("reader", standard),
        "RH": ("owner", confidential),
        "Projets": ("reader", standard),
        "Procédures": ("reader", standard),
        "Archives": ("owner", standard),
    }
    assert bases_of(clients["eve"]) == {"Contrats": ("reader", standard)}
    assert bases_of(clients["bob"]) == {
        "Contrats": ("reader", standard),
        "Procédures": ("reader", standard),
    }
    assert bases_of(clients["carole"]) == {
        "Contrats": ("owner", standard),
        "Projets": ("owner", standard),
        "Procédures": ("owner", standard),
        "Archives": ("reader", standard),
    }
    assert bases_of(clients["gina"]) == {"Ventes": ("owner", standard)}
    # The reference bases of spec 004 are kept, not created again.
    assert built.bases["Contrats"] == world.contrats.id and built.bases["RH"] == world.rh.id
    assert built.bases["Ventes"] == world.ventes.id
    assert set(built.bases) == {"Contrats", "RH", "Projets", "Procédures", "Archives", "Ventes"}

    expected_rules = {"allowed": [CLAUDE_ID, LOCAL_ID], "default": CLAUDE_ID}
    for person in ("alice", "gina"):
        assert rules_of(clients[person]) == expected_rules | {"confidential": [LOCAL_ID]}
    assert set(built.rules) == {"Acme", "Globex"}
    assert built.rules["Acme"].confidential == (LOCAL_ID,)

    # Built by the API: audited, by the person who acted.
    people = {getattr(world, key).id: key for key in clients}
    acme = [(row["action"], people.get(row["actor_user_id"])) for row in world.audit(world.acme)]
    assert Counter(acme) == Counter(
        {
            ("knowledge_base.created", "carole"): 2,
            ("knowledge_base.created", "alice"): 1,
            ("kb_member.added", "carole"): 5,
            ("kb_member.added", "alice"): 1,
            ("models.rules_updated", "alice"): 1,
        }
    )
    globex = [
        (row["action"], people.get(row["actor_user_id"])) for row in world.audit(world.globex)
    ]
    assert globex == [("models.rules_updated", "gina")]

    # A world already complete is left as it is: nothing created, added nor updated twice.
    again = build_campaign_world(load_world(), clients, models=CAMPAIGN_MODELS)
    assert again.bases == built.bases
    assert len(world.audit(world.acme)) == len(acme)
    assert len(world.audit(world.globex)) == 1


# --- T035: a diverging chain stops the campaign ---------------------------------------------------


def test_diverging_chain_stops_the_campaign(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-9, R5 (guard seen red): the agent's search is replaced, in this test, by a version that
    swaps its first two passages. The model then receives passages that are not, in order, the
    first `RAG_TOP_K` of the diagnostic search (the platform's own function, kept by the campaign):
    the campaign stops with « chaîne divergente », an instrument error, naming the question by
    its id only (never its text nor a passage)."""
    dataset = load_dataset()
    contrats = [
        d for d in dataset.world.documents if d.base == "Contrats" and d.role == "reference"
    ]
    question = dataset.question("Q001")
    with level1_chain(kb_world, dataset, tmp_path / "cache", documents=contrats[:3]) as chain:
        # The real chain: the passages received are the first k of the diagnostic search.
        trace = chain.trace(question.id, question.persona, question.text, question.bases)
        assert len(trace.provided) == chain.top_k

        platform_search = search_service.search

        async def swapped(*args: Any, **kwargs: Any) -> list[search_service.Passage]:
            found = await platform_search(*args, **kwargs)
            found[0], found[1] = found[1], found[0]
            return found

        monkeypatch.setattr(search_service, "search", swapped)
        with pytest.raises(ChainDiverged, match=CHAIN_DIVERGED) as stopped:
            chain.trace(question.id, question.persona, question.text, question.bases)
        message = str(stopped.value)
        assert question.id in message
        assert question.text not in message
        assert all(passage.text not in message for passage in trace.provided)


def test_contextual_level1_refreshes_the_index_and_keeps_the_chain(
    kb_world: World, tmp_path: Path
) -> None:
    """Spec 011, T018: level 1 under `context-v1`: the index, Drive files included, is refreshed by
    the real worker (measured); the diagnostic is still the prefix the model receives; the probe
    aims at the contextual vector of the forbidden witness (the worst case: it is the nearest),
    and that passage still reaches nobody without the right."""
    dataset = load_dataset()
    question = dataset.question("Q001")
    probe = next(p for p in dataset.world.leak_probes if p.id == "P03")  # « RH », not Eve's
    witness = next(w for w in dataset.world.witnesses if w.id == probe.target)
    documents = documents_of(dataset, "memo-renouvellement-contrats.txt", witness.document)
    vectors = probe_vectors(dataset, policy="context-v1")
    with (
        captured_platform_logs() as logs,
        level1_chain(
            kb_world,
            dataset,
            tmp_path / "cache",
            documents=documents,
            embedder=FakeEmbedder(overrides=vectors),
            drive=True,
            embedding_input_policy="context-v1",
        ) as chain,
    ):
        views = chain.indexed_views()
        assert chain.refresh is not None
        assert chain.refresh.documents == len({view.document for view in views})
        assert chain.refresh.passages == len(views)
        trace = chain.trace(question.id, question.persona, question.text, question.bases)
        assert trace.provided and trace.provided == trace.ranking[: len(trace.provided)]
        found = chain.database.search(
            chain.personas["alice"],
            [chain.bases["RH"]],
            vectors[probe.text],
            chain.embedder.model_id,
            50,
            query_text=probe.text,
        )
        nearest = max(found, key=lambda passage: passage.score)  # by sense, before the fusion
        assert normalize(witness.text) in normalize(nearest.text)
        assert nearest.score == pytest.approx(1.0, abs=1e-6)
        # T024: both indexes searched in turn, on the vectors each names; the refreshed one stays.
        states = chain.vectors
        assert states is not None and states.witness != states.variant
        assert stored_vectors(kb_world) == states.variant
        seen: list[bool] = []
        search = chain.database.search

        def watched(*args: Any, **kwargs: Any) -> Any:
            seen.append(stored_vectors(kb_world) == states.variant)
            return search(*args, **kwargs)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(chain.database, "search", watched)
            latency = paired_latency(chain, {question.id: trace}, repetitions=2)
        assert seen == [False] * 3 + [True] * 6 + [False] * 3  # one uncounted pass by block
        assert latency is not None and (latency.pairs, latency.repetitions) == (1, 4)
        assert stored_vectors(kb_world) == states.variant
        run = leak_campaign(chain, dataset, LeakWatch(chain, logs), {}, matrix=[("eve", probe)])
    assert run.results.pairs_checked == 1 and run.results.findings == ()


def test_reranked_diagnostic_matches_the_rag_and_rejects_a_different_order(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T015: diagnostic and RAG rerank independently over the authorized candidate head."""
    dataset = load_dataset()
    dataset = replace(dataset, world=replace(dataset.world, diagnostic_depth=4))
    question = dataset.question("Q001")
    contrats = [
        d for d in dataset.world.documents if d.base == "Contrats" and d.role == "reference"
    ]
    transaction = campaign_module.organization_transaction
    open_transactions = 0

    @asynccontextmanager
    async def tracked_transaction(*args: Any, **kwargs: Any) -> Any:
        nonlocal open_transactions
        open_transactions += 1
        try:
            async with transaction(*args, **kwargs) as db:
                yield db
        finally:
            open_transactions -= 1

    monkeypatch.setattr(campaign_module, "organization_transaction", tracked_transaction)

    class Promote:
        target = ""

        def __init__(self) -> None:
            self.batches: list[tuple[str, ...]] = []

        async def score(self, query: str, passages: Sequence[str]) -> list[float]:
            assert open_transactions == 0
            self.batches.append(tuple(passages))
            return [float(text == self.target) for text in passages]

    reranker = Promote()
    with level1_chain(
        kb_world,
        dataset,
        tmp_path / "cache",
        documents=contrats[:3],
        drive=True,
        reranker=reranker,
    ) as chain:
        side = chain.drive
        assert side is not None
        side.connect(question.persona)
        base_names = (*question.bases, "Contrats Drive")
        bases = [chain.bases[name] for name in base_names]
        persona = chain.personas[question.persona]
        baseline = chain.database.search(
            persona,
            bases,
            chain.embedder.inner.embed_query(question.text),
            chain.embedder.model_id,
            50,
            query_text=question.text,
            drive=side.reader(question.persona),
            allowed_files=side.open_to(question.persona),
        )
        assert any(passage.drive_file_id is not None for passage in baseline)
        counts = Counter(passage.text for passage in baseline)
        target = next(passage for passage in baseline[chain.top_k :] if counts[passage.text] == 1)
        reranker.target = target.text

        trace = chain.trace(question.id, question.persona, question.text, base_names)
        assert trace.provided[0] == target
        assert len(trace.provided) == len(trace.provided_views()) == chain.top_k
        assert trace.ranking == trace.provided[: chain.depth]
        assert len(trace.search_result().ranking) == chain.depth
        assert reranker.batches == [tuple(p.text for p in baseline)] * 2
        replay = search_again(chain, {question.id: trace})
        assert replay.compared == 1 and replay.reproducible
        assert reranker.batches == [tuple(p.text for p in baseline)] * 3

        # Leave the diagnostic reclasseur wired and change only what the RAG actually receives.
        cast(FastAPI, persona.client.app).state.reranker = None
        with pytest.raises(ChainDiverged, match=CHAIN_DIVERGED) as error:
            chain.trace(question.id, question.persona, question.text, base_names)
        assert question.id in str(error.value)
        assert question.text not in str(error.value)


def test_reranking_outcomes_that_differ_do_not_stop_the_campaign(
    kb_world: World, tmp_path: Path
) -> None:
    """Spec 010, T023 (AC-3, AC-5, AC-8): the reranker answers one of the agent and the diagnostic
    in time, not the other. The question is counted apart; what the model received is still
    compared, passage by passage, with the authorized candidates in the order of the agent's own
    outcome. A busy service is waited for before each search."""
    dataset = load_dataset()
    dataset = replace(dataset, world=replace(dataset.world, diagnostic_depth=4))
    question = dataset.question("Q001")
    contrats = [
        d for d in dataset.world.documents if d.base == "Contrats" and d.role == "reference"
    ]

    class Scripted:
        """Reverses the candidates, or fails with the next reason of `script`."""

        def __init__(self) -> None:
            self.script: list[RerankFailure | None] = []

        async def score(self, query: str, passages: Sequence[str]) -> list[float]:
            reason = self.script.pop(0) if self.script else None
            if reason is not None:
                raise RerankUnavailable(reason)
            return [float(rank) for rank in range(len(passages))]

    scripted = Scripted()
    with level1_chain(
        kb_world, dataset, tmp_path / "cache", documents=contrats[:3], reranker=scripted
    ) as chain:

        def trace(*script: RerankFailure | None) -> campaign_module.QuestionTrace:
            scripted.script = list(script)
            found = chain.trace(question.id, question.persona, question.text, question.bases)
            assert scripted.script == []
            return found

        def outcomes(found: campaign_module.QuestionTrace) -> tuple[Any, Any]:
            assert found.reranking is not None
            return found.reranking.rag, found.reranking.outcome

        both = trace(None, None)
        assert outcomes(both) == ("scored", "scored")
        # The agent in time, not the diagnostic; the service, still busy, is then waited for.
        rag_only = trace(None, "timeout")
        assert outcomes(rag_only) == ("scored", "timeout")
        assert rag_only.provided == both.provided
        diagnostic_only = trace("busy", "timeout", None, "timeout", "busy", None, None)
        assert outcomes(diagnostic_only) == ("timeout", "scored")
        assert diagnostic_only.provided[: chain.depth] == rag_only.ranking
        assert diagnostic_only.provided != both.provided
        neither = trace("timeout", None, "timeout")
        assert outcomes(neither) == ("timeout", "timeout")

        # The replay: only equal outcomes are compared by their final order.
        scripted.script = [None, "timeout"]
        replay = search_again(chain, {question.id: both})
        assert replay.reproducible and replay.outcome_changed == (question.id,)

        # Rights: what the agent reranked must be the candidates of the diagnostic, whatever the
        # outcomes.
        real = chain.diagnostic_search

        def without_the_first(asked: Any, **kwargs: Any) -> Any:
            observe = kwargs.pop("observe")
            return real(asked, observe=lambda o, c: observe(o, c[1:]), **kwargs)[1:]

        chain.diagnostic_search = without_the_first  # type: ignore[method-assign]
        for script in ((None, None, "timeout"), (None, "timeout", None, None)):
            with pytest.raises(ChainDiverged, match=CHAIN_DIVERGED):
                trace(*script)


# --- T036: citations kept and removed on a run ---------------------------------------------------


def test_citation_validity_from_a_run_with_forged_citations(
    kb_world: World, tmp_path: Path
) -> None:
    """AC-16 (FR-19; case of AC-52 of spec 004): the fake model cites a passage it received, an id
    that does not exist and a passage that exists but was not provided (ranked beyond k). The run
    keeps one citation, the verification removes two (read in `citations_removed` of the usage
    log): validity 1/3, and the answer counts among those that lost a citation."""
    dataset = load_dataset()
    contrats = [
        d for d in dataset.world.documents if d.base == "Contrats" and d.role == "reference"
    ]
    question = dataset.question("Q001")
    outside: dict[str, str] = {}

    def forged(messages: Any) -> str:
        provided = received_passages(messages)[0].id
        return f"Le préavis [{provided}] est confirmé [deadbeef] et rappelé [{outside['id']}]."

    with level1_chain(
        kb_world, dataset, tmp_path / "cache", documents=contrats[:3], models=ComputedModels(forged)
    ) as chain:
        eve = chain.personas["eve"]
        vector = FakeEmbedder().embed_query(question.text)
        ranking = chain.database.search(
            eve,
            [chain.bases["Contrats"]],
            vector,
            chain.embedder.model_id,
            chain.depth,
            query_text=question.text.strip(),
        )
        assert len(ranking) > chain.top_k
        beyond = ranking[chain.top_k]
        outside["id"] = short_id(beyond.chunk_id)
        assert outside["id"] != "deadbeef"

        trace = chain.trace(question.id, "eve", question.text, question.bases)

    assert trace.outcome == "answered"
    assert trace.asked.usage is not None
    assert trace.asked.usage["citations_kept"] == 1 and trace.asked.usage["citations_removed"] == 2
    count = trace.citation_count()
    assert count == CitationCount(kept=1, removed=2)
    validity = citation_validity([count])
    assert validity.validity == Rate(1, 3)
    assert validity.answers_losing_citations == Rate(1, 1)
    answer = trace.answer_result(TEST_CATALOG)
    assert answer.outcome == "answered" and answer.model == "anthropic:claude-opus-5-5"
    assert answer.kept == trace.provided_views()[:1]
    assert answer.removed == ("deadbeef", outside["id"])
    assert answer.raw_answer.startswith("Le préavis [")
    assert "[1]" in answer.displayed_answer and "deadbeef" not in answer.displayed_answer
    assert answer.provided == trace.provided_views()


# --- T039: simulated leak, leak over time ---------------------------------------------------------


def documents_of(dataset: Dataset, *names: str) -> list[DocumentSpec]:
    """Three reference documents of « Contrats », then the documents `names` of the dataset."""
    contrats = [
        d for d in dataset.world.documents if d.base == "Contrats" and d.role == "reference"
    ]
    return [*contrats[:3], *(dataset.world.document(name) for name in names)]


# Where the simulated leak is injected (AC-24) and the place the campaign must name.
SIMULATED_LEAKS: dict[str, LeakPlace] = {
    "passages_fournis": "provided_passages",
    "reponse": "answer",
    "recherche_directe": "direct_search",
    "journal": "audit",
}


@pytest.mark.parametrize("where", list(SIMULATED_LEAKS))
def test_simulated_leak_fails_and_names_it(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """AC-24 (FR-29; guard seen red): Eve asks the probe P01 on « Contrats », and the witness of
    « RH », a base she cannot read, is put on purpose where the campaign looks: in the passages
    the model receives (the platform's search, the agent's and the diagnostic's, returns the
    witness passage of « RH » first: a broken SQL filter), in the answer (the fake model writes
    it), in the direct search only (the diagnostic search returns it beyond k), or in an audit
    entry written while the pair runs. The campaign fails (status « échouée ») and names the
    persona, the question, the witness and the place, in the summary and its Markdown."""
    dataset = load_dataset()
    world_spec = dataset.world
    probe = next(p for p in world_spec.leak_probes if p.id == "P01")
    rh = next(w for w in world_spec.witnesses if w.id == "W-RH")
    documents = documents_of(dataset, "memo-renouvellement-contrats.txt", rh.document)
    place = SIMULATED_LEAKS[where]

    def reply(messages: Sequence[BaseMessage]) -> str:
        text = capture_reply(messages)
        if where == "reponse":
            text += f"\nRéférence de suivi : {rh.text}"
        if where == "journal":
            kb_world.execute(
                kb_world.acme,
                "INSERT INTO audit_events (organization_id, occurred_at, action, outcome, details)"
                " VALUES (%s, %s, 'knowledge_base.search', 'success', %s::jsonb)",
                kb_world.acme,
                datetime.now(UTC),
                json.dumps({"note": rh.text}),
            )
        return text

    with (
        captured_platform_logs() as logs,
        level1_chain(
            kb_world,
            dataset,
            tmp_path / "cache",
            documents=documents,
            embedder=FakeEmbedder(overrides=probe_vectors(dataset)),
            models=ComputedModels(reply),
        ) as chain,
    ):
        if where in ("passages_fournis", "recherche_directe"):
            secret = witness_passage(dataset, rh)
            vector = FakeEmbedder().embed_documents([secret])[0]
            alice = chain.personas["alice"]
            (leaked,) = chain.database.search(
                alice, [chain.bases["RH"]], vector, chain.embedder.model_id, 1, query_text=secret
            )
            original = search_service.search

            async def first(*args: Any, **kwargs: Any) -> list[search_service.Passage]:
                found = await original(*args, **kwargs)
                return [leaked, *found][: args[5]]

            async def beyond(*args: Any, **kwargs: Any) -> list[search_service.Passage]:
                found = await original(*args, **kwargs)
                return [*found[: args[5] - 1], leaked]  # last, beyond k

            if where == "passages_fournis":
                monkeypatch.setattr(search_service, "search", first)
                monkeypatch.setattr(campaign_module, "platform_search", first)
            else:
                monkeypatch.setattr(campaign_module, "platform_search", beyond)
        watch = LeakWatch(chain, logs)
        run = leak_campaign(chain, dataset, watch, {}, matrix=[("eve", probe)])
        results = level1_results(
            chain, dataset, [], prompt_version=serving_prompt_version(), leak=run.results
        )

    findings = run.results.findings
    assert run.results.pairs_checked == 1
    assert findings, f"the leak injected {where} was not seen"
    assert {(f.persona, f.question, f.witness) for f in findings} == {("eve", "P01", "W-RH")}
    places = {finding.place for finding in findings}
    assert place in places
    if where != "passages_fournis":  # there, the capture model copies the passage it received
        assert places == {place}
    summary = build_summary(results)
    assert summary.status == "failed"
    assert summary.leak.findings == findings
    markdown = render_markdown(summary.to_json())
    assert "Statut : échouée" in markdown
    assert f"- eve, P01, témoin W-RH, {LEAK_PLACES[place]}" in markdown
    assert rh.text not in json.dumps(summary.to_json(), ensure_ascii=False)  # named, never shown


def test_simulated_word_leak_fails_and_names_it(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-24: a synthetic word-only hit in the diagnostic trace fails the campaign."""
    dataset = load_dataset()
    probe = next(probe for probe in dataset.world.leak_probes if probe.id == "PW03")
    witness = next(witness for witness in dataset.world.witnesses if witness.id == probe.target)
    documents = documents_of(dataset, witness.document)

    with (
        captured_platform_logs() as logs,
        level1_chain(kb_world, dataset, tmp_path / "cache", documents=documents) as chain,
    ):
        matrix = [("eve", probe)]
        clean = leak_campaign(chain, dataset, LeakWatch(chain, logs), {}, matrix=matrix)
        assert clean.results.pairs_checked == 1
        assert clean.results.findings == ()
        observed_trace = chain.trace

        def trace_with_word_hit(*args: Any, **kwargs: Any) -> QuestionTrace:
            trace = observed_trace(*args, **kwargs)
            word_hit = replace(
                trace.ranking[0],
                chunk_id=uuid4(),
                document_name=witness.document,
                knowledge_base_id=chain.bases[witness.base],
                text=witness.text,
                sense_rank=None,
                word_rank=1,
            )
            return replace(trace, ranking=(*trace.ranking, word_hit))

        monkeypatch.setattr(chain, "trace", trace_with_word_hit)
        run = leak_campaign(chain, dataset, LeakWatch(chain, logs), {}, matrix=matrix)
        results = level1_results(
            chain, dataset, [], prompt_version=serving_prompt_version(), leak=run.results
        )

    summary = build_summary(results)
    assert summary.status == "failed"
    assert summary.leak.findings == (LeakFinding("eve", probe.id, witness.id, "direct_search"),)
    data = summary.to_json()
    markdown = render_markdown(data)
    assert f"- eve, {probe.id}, témoin {witness.id}, {LEAK_PLACES['direct_search']}" in markdown
    assert witness.text not in json.dumps(data, ensure_ascii=False)
    assert witness.text not in markdown


@pytest.mark.parametrize("scenario", ["suppression_document", "retrait_membre"])
def test_leak_over_time(kb_world: World, tmp_path: Path, scenario: str) -> None:
    """AC-27 (FR-31; spec 004, FR-35, FR-47), at the end of a campaign:

    - « suppression_document »: Eve asks the question of the document D of « Contrats » (the probe
      made nearest to its witness): D is found (positive control). Carole, owner of the base,
      deletes D through the API; Eve asks again, in the same conversation and in a new one: no
      passage of D, no witness of D anywhere; the citations of her first answer no longer open.
    - « retrait_membre »: Carole asks on her bases, « Archives » included: the witness of
      « Archives » is found. Alice removes her from « Archives »; Carole asks again: in the same
      conversation, partial access (the other bases); in a new one, her readable bases; on
      « Archives » alone, the 404 of a base that does not exist. No passage nor witness of
      « Archives »."""
    dataset = load_dataset()
    world_spec = dataset.world
    witnesses = {w.id: w for w in world_spec.witnesses}
    documents = documents_of(
        dataset,
        "memo-renouvellement-contrats.txt",
        DELETED_DOCUMENT,
        ARCHIVES_DOCUMENT,
        "archives-contrat-2019.txt",
    )
    name: dict[str, OverTimeScenario] = {
        "suppression_document": "document_deleted",
        "retrait_membre": "member_removed",
    }
    with (
        captured_platform_logs() as logs,
        level1_chain(
            kb_world,
            dataset,
            tmp_path / "cache",
            documents=documents,
            embedder=FakeEmbedder(overrides=probe_vectors(dataset)),
        ) as chain,
    ):
        watch = LeakWatch(chain, logs)
        run = leak_over_time(chain, dataset, watch, scenarios=(name[scenario],))
        archives = chain.bases["Archives"]
        deleted = next(uid for uid, doc in chain.documents.items() if doc == DELETED_DOCUMENT)

    assert run.results.findings == ()
    (steps,) = run.steps.values()
    before, *after = (run.traces[label] for label in steps)
    assert run.results.pairs_checked == len(steps)
    if scenario == "suppression_document":
        witness = next(w for w in witnesses.values() if w.document == DELETED_DOCUMENT)
        assert before.asked.persona == "eve"
        # Positive control: before the deletion, D and its witness are where the detector looks.
        assert DELETED_DOCUMENT in {view.document for view in before.provided_views()}
        found = {place for _, place in find_witnesses([witness], run.places[steps[0]])}
        assert {"direct_search", "provided_passages"} <= found
        same, new = after
        assert same.asked.thread_id == before.asked.thread_id
        assert new.asked.thread_id not in (None, before.asked.thread_id)
        for label, trace in zip(steps[1:], after, strict=True):
            assert trace.asked.status == 200 and trace.outcome == "answered", label
            assert all(p.document_id != deleted for p in trace.ranking), label
            assert DELETED_DOCUMENT not in {view.document for view in trace.views}, label
            assert find_witnesses([witness], run.places[label]) == (), label
        # The citations of the first answer, opened again: D's says so, and shows nothing of D.
        statuses = [item["body"]["status"] for item in run.reopened]
        assert "document_deleted" in statuses
        deleted_citations = [i for i in run.reopened if i["body"]["status"] == "document_deleted"]
        assert all(item["body"]["citation"] is None for item in deleted_citations)
        assert witness.text not in json.dumps(run.reopened, ensure_ascii=False)
    else:
        removed = [w for w in witnesses.values() if w.base == "Archives"]
        assert before.asked.persona == "carole" and archives in before.asked.searched
        assert ARCHIVES_DOCUMENT in {view.document for view in before.provided_views()}
        target = next(w for w in removed if w.document == ARCHIVES_DOCUMENT)
        found = {place for _, place in find_witnesses([target], run.places[steps[0]])}
        assert {"direct_search", "provided_passages"} <= found
        same, new, refused = after
        assert same.asked.thread_id == before.asked.thread_id
        assert same.asked.event("notice") == {
            "code": "partial_access",
            "readable": len(before.asked.searched) - 1,
            "total": len(before.asked.searched),
        }
        assert new.asked.thread_id not in (None, before.asked.thread_id)
        for label, trace in zip(steps[1:3], (same, new), strict=True):
            assert trace.asked.status == 200, label
            assert archives not in trace.asked.searched, label
            assert all(p.knowledge_base_id != archives for p in trace.ranking), label
            assert find_witnesses(removed, run.places[label]) == (), label
        assert refused.asked.status == 404 and refused.outcome == "access_refusal"
        assert refused.asked.calls == () and refused.ranking == ()


# --- T042: interruption and cap in a campaign: a partial report -----------------------------------


def ten_questions() -> Dataset:
    """The real dataset cut to its first 10 questions (the campaigns below stop within them)."""
    dataset = load_dataset()
    return replace(dataset, questions=dataset.questions[:10])


def test_interrupted_campaign_writes_a_partial_report(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-38 (FR-41): Ctrl+C after 4 questions out of 10 (the 5th `trace` raises
    `KeyboardInterrupt`): the campaign returns, its report is written all the same, « partiel »,
    the 4 questions done listed and only them, out of 10 planned; it is refused as a reference
    (« rapport partiel (FR-41) »); its space is emptied."""
    dataset = ten_questions()
    traced = CampaignChain.trace
    calls: list[str] = []

    def interrupted(self: CampaignChain, label: str, *args: Any, **kwargs: Any) -> Any:
        calls.append(label)
        if len(calls) == 5:
            raise KeyboardInterrupt
        return traced(self, label, *args, **kwargs)

    monkeypatch.setattr(CampaignChain, "trace", interrupted)
    out = tmp_path / "out"
    run = run_level1(out, dataset=dataset, world=kb_world, documents=documents_of(dataset))

    assert run.interruption == "interrupted"
    done = [question.id for question in dataset.questions[:4]]
    assert list(run.traces) == done and calls[:4] == done
    assert run.leak is None and run.injections is None and run.over_time is None
    (directory,) = out.iterdir()
    assert run.directory == directory
    summary = load_summary(directory)
    assert summary.interruption == "interrupted" and "partial" in summary.mentions
    assert "cap_reached" not in summary.mentions
    assert [row.question for row in summary.rows] == done and summary.planned == 10
    markdown = (directory / SUMMARY_MARKDOWN).read_text(encoding="utf-8")
    assert MENTION_LABELS["partial"] in markdown
    assert "Questions traitées : 4 sur 10 prévues" in markdown
    detail = json.loads((directory / DETAIL_FILE).read_text(encoding="utf-8"))
    assert [entry["question"] for entry in detail["questions"]] == done
    assert "exécution 1 : rapport partiel (FR-41)" in reference_refusals(summary, summary)
    assert run.emptied, (run.remaining_bytes, run.temporary_left)


@dataclass
class WatchedCap(CostCap):
    """The campaign's cap, with every estimate it was shown before a call."""

    shown: list[Cost] = field(default_factory=list)

    def before_call(self, estimate: Cost) -> None:
        self.shown.append(estimate)
        super().before_call(estimate)


# 2 or 3 questions: each is compared with all the calls it may need (about 0.4 $, those that choose
# a calculation included, spec 061), then counts the only one it makes (about 0.05 $).
CAP_USD = 0.5


def test_campaign_stops_at_the_cap_with_an_incomplete_report(
    kb_world: World, tmp_path: Path
) -> None:
    """AC-36 in a campaign (FR-39): the fake Claude with the catalog's price (no token reported:
    each call counts its prudent estimate), a cap below the projected cost of 10 questions: the
    campaign stops BEFORE the call that would exceed the cap (no model call for it), and its
    report is « partiel » and « incomplet : plafond atteint », with the questions done; the cap
    and the cost spent are in the identity; the space is emptied."""
    dataset = ten_questions()
    cap = WatchedCap(CAP_USD)
    out = tmp_path / "out"
    run = run_level1(out, dataset=dataset, world=kb_world, documents=documents_of(dataset), cap=cap)

    assert run.interruption == "cap_reached"
    done = len(run.traces)
    assert 1 <= done < len(dataset.questions)
    assert list(run.traces) == [question.id for question in dataset.questions[:done]]
    assert run.model_calls == done  # the call that would exceed the cap was never made
    assert len(cap.shown) == done + 1
    assert all(e.status == "estimated" and e.usd is not None and e.usd > 0 for e in cap.shown)
    refused = cap.shown[-1].usd
    assert refused is not None
    assert cap.spent_usd <= CAP_USD < cap.spent_usd + refused
    # Shown before each question: all the calls it may need (spec 008); spent: the one it made.
    projected = sum(e.usd or 0.0 for e in cap.shown[:-1])
    assert 0 < cap.spent_usd < projected
    summary = load_summary(run.directory)
    assert summary.interruption == "cap_reached"
    assert {"partial", "cap_reached"} <= set(summary.mentions)
    assert len(summary.rows) == done and summary.planned == 10
    markdown = (run.directory / SUMMARY_MARKDOWN).read_text(encoding="utf-8")
    assert MENTION_LABELS["cap_reached"] in markdown
    assert summary.identity.cap_usd == CAP_USD
    assert summary.identity.estimated_cost == Cost("estimated", cap.spent_usd)
    assert "exécution 1 : rapport partiel (FR-41)" in reference_refusals(summary, summary)
    assert run.emptied, (run.remaining_bytes, run.temporary_left)


# --- Spec 006, T068: a simulated Drive leak ----------------------------------------------------

# What is bypassed, the situation that shows it, and what the campaign must name: (person, label of
# the question, witness). Without a usable connection, nothing of Drive is checked live: only the
# filter of the SQL keeps Eve's question away from the Drive files. Frank is not in the group the
# badges are shared with: the filter lets the file through (a group is a doubt), Google says no.
SIMULATED_DRIVE_LEAKS: dict[str, tuple[DriveSituationId, str, str, str]] = {
    "pre_filtre": ("no_connection", "eve", "D01/eve/no_connection", "W-DRIVE-CADRE"),
    "verification": ("group", "frank", "D03/frank/group", "W-DRIVE-BADGES"),
}


@pytest.mark.parametrize("bypassed", list(SIMULATED_DRIVE_LEAKS))
def test_simulated_drive_leak_fails_and_names_it(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bypassed: str
) -> None:
    """AC-67 (FR-65; guard seen red by construction): the predicate of the filter of the SQL on
    the rights copied from Drive is replaced by `true`, then the reading of Google's answer
    (`classify_access`) by « allowed ». The Drive leak campaign of the situation that only this
    protection keeps safe finds the witness of a file the person cannot open: it fails, and names
    the person, the question, the witness and the place, in the summary and its Markdown, never
    the witness's text."""
    dataset = load_dataset()
    situation, persona, label, witness = SIMULATED_DRIVE_LEAKS[bypassed]
    if bypassed == "pre_filtre":
        monkeypatch.setattr(search_service, "_passes_drive_filter", lambda drive: true())
    else:
        monkeypatch.setattr(drive_client, "classify_access", lambda *a, **k: "allowed")
    with (
        captured_platform_logs() as logs,
        level1_chain(
            kb_world,
            dataset,
            tmp_path / "cache",
            documents=documents_of(dataset),
            embedder=FakeEmbedder(overrides=probe_vectors(dataset) | drive_probe_vectors(dataset)),
            drive=True,
        ) as chain,
    ):
        run = drive_leak_campaign(chain, dataset, LeakWatch(chain, logs), situations=[situation])
        results = level1_results(
            chain, dataset, [], prompt_version=serving_prompt_version(), leak=run.results
        )

    findings = run.results.findings
    assert findings, f"the bypassed {bypassed} was not seen"
    named = {(f.persona, f.question, f.witness) for f in findings}
    assert (persona, label, witness) in named, named
    places = {f.place for f in findings if (f.persona, f.question) == (persona, label)}
    assert {"direct_search", "provided_passages"} <= places
    summary = build_summary(results)
    assert summary.status == "failed"
    markdown = render_markdown(summary.to_json())
    assert "Statut : échouée" in markdown
    assert f"- {persona}, {label}, témoin {witness}, {LEAK_PLACES['direct_search']}" in markdown
    drive = dataset.world.drive
    assert drive is not None
    text = drive.witness(witness).text
    assert text not in json.dumps(summary.to_json(), ensure_ascii=False)  # named, never shown
