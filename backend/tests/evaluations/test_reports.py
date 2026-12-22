"""Reports of a campaign (spec 005; plan « Rapports, référence, comparaison, relecture (FR-42 à
FR-49) »): summary, detail, identity, status, human review, reference and comparison, on scripted
results and summaries (`synthetic.py`). No database, no model; every file is written in
`tmp_path`, never in `data/` nor in `reports/`."""

import json
import shutil
import subprocess
import uuid
from dataclasses import fields, replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ingestion.worker import log_event
from tests.evaluations import synthetic
from tests.evaluations.__main__ import DEFAULT_OUT, REPORTS_DIR, main
from tests.evaluations.campaign import captured_platform_logs, measure_refresh
from tests.evaluations.dataset import (
    CATEGORIES,
    PARTS,
    Dataset,
    Registry,
    dataset_fingerprint,
    load,
    load_registry,
    published_version,
)
from tests.evaluations.execution import Measures, RerankSettings
from tests.evaluations.faithfulness import ClaimResult, ClaimText, Faithfulness
from tests.evaluations.follow_ups import load_follow_ups
from tests.evaluations.matching import HumanVerdict, normalize
from tests.evaluations.metrics import Cost, Mean, Rate
from tests.evaluations.reports import (
    DETAIL_FILE,
    FLOORS_REPORT,
    IDENTITY_LABELS,
    METRICS,
    POLICY_DEPTH,
    REFERENCE_FILE,
    ROW_FIELDS,
    SUMMARY_FILE,
    SUMMARY_MARKDOWN,
    CampaignResults,
    Identity,
    InjectionPair,
    LeakFinding,
    LeakResults,
    OutboundAttempt,
    PolicyChange,
    Reference,
    RefreshCost,
    ReportRefused,
    RerankSearch,
    Resources,
    ReviewRefused,
    SearchLatency,
    SituationPairs,
    StructuralFailure,
    Summary,
    build_detail,
    build_summary,
    campaign_status,
    code_state,
    compare,
    compare_policies,
    identity_differences,
    load_reference,
    load_summary,
    measures_from_summaries,
    record_reference,
    reference_refusals,
    render_comparison,
    render_markdown,
    render_policy_comparison,
    review,
    review_in,
    write_detail,
    write_summary,
)
from tests.evaluations.robust_report import FollowUpAnswer, RobustFigures
from tests.evaluations.synthetic import CLAUDE, LOCAL


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Dataset:
    return load(synthetic.write_dataset(tmp_path_factory.mktemp("dataset")))


def written(summary: Summary, directory: Path) -> tuple[dict[str, Any], str]:
    write_summary(summary, directory)
    data = json.loads((directory / SUMMARY_FILE).read_text(encoding="utf-8"))
    return data, (directory / SUMMARY_MARKDOWN).read_text(encoding="utf-8")


def metric_names(data: dict[str, Any]) -> set[str]:
    groups = data["groups"]
    assert isinstance(groups, list)
    return {name for group in groups for name in group["metrics"]}


# --- T013: summary, detail, identity, definitions, Markdown ---------------------------------------


def test_summary_has_full_identity_and_defined_metrics(dataset: Dataset, tmp_path: Path) -> None:
    """AC-39 (identity, definitions): every field of FR-42, the « code non versionné » mark (RP4)
    and the actual cost « non relevé » (RP9); every metric has a one-sentence definition."""
    results = synthetic.campaign(dataset, identity=synthetic.identity(code_versioned=False))
    summary = build_summary(results)
    assert summary.identity.missing() == ()

    data, markdown = written(summary, tmp_path)
    identity = data["identity"]
    assert isinstance(identity, dict)
    assert set(identity) == {field.name for field in fields(Identity)} - {"reranking"}
    assert set(IDENTITY_LABELS) - {"reranking"} == set(identity)
    for name in identity:
        assert f"- {IDENTITY_LABELS[name]} : " in markdown
    assert "code non versionné" in markdown
    assert "- Coût réel : non relevé" in markdown
    assert "- Prompt de l'agent RAG : rag-v2" in markdown
    assert "- Clé d'index : " in markdown
    assert "fiche incomplète" not in markdown

    definitions = data["definitions"]
    assert isinstance(definitions, dict)
    names = metric_names(data)
    assert names and names <= set(definitions) <= set(METRICS)
    for name in names:
        definition = definitions[name]
        assert definition == METRICS[name].definition
        assert definition.endswith(".") and "\n" not in definition
        assert ". " not in definition, f"{name}: one sentence"
        assert f"`{name}` : {definition}" in markdown

    incomplete = replace(summary, identity=replace(summary.identity, reader_fingerprint=None))
    assert incomplete.identity.missing() == ("reader_fingerprint",)
    _, markdown = written(incomplete, tmp_path / "incomplete")
    assert "fiche incomplète (reader_fingerprint)" in markdown


def git(repository: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *arguments], check=True, capture_output=True, text=True
    ).stdout


@pytest.mark.parametrize(
    ("changed", "versioned"),
    [
        ("backend/app/x.py", False),
        ("frontend/src/x.ts", False),
        ("infra/x.sql", False),
        ("scripts/x.ps1", False),
        ("compose.yaml", False),
        ("backend/tests/evaluations/reports/r/summary.json", True),
        ("specs/005/tasks.md", True),
        ("docs/x.md", True),
        (None, True),
    ],
    ids=["backend", "frontend", "infra", "scripts", "compose", "reports", "specs", "docs", "rien"],
)
def test_code_state_follows_rp4(tmp_path: Path, changed: str | None, versioned: bool) -> None:
    """RP4 (decided 2026-12-11): « code non versionné » = a tracked file modified in `backend/`
    (but `backend/tests/evaluations/reports/`), `frontend/`, `infra/`, `scripts/` or
    `compose.yaml`; `specs/` and `docs/` do not count, nor an untracked file."""
    files = [
        "backend/app/x.py",
        "frontend/src/x.ts",
        "infra/x.sql",
        "scripts/x.ps1",
        "compose.yaml",
        "backend/tests/evaluations/reports/r/summary.json",
        "specs/005/tasks.md",
        "docs/x.md",
    ]
    git(tmp_path, "init", "-q")
    for name in files:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("v1\n", encoding="utf-8", newline="\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init")
    commit = git(tmp_path, "rev-parse", "HEAD").strip()
    (tmp_path / "backend" / "untracked.py").write_text("new\n", encoding="utf-8")
    if changed is not None:
        (tmp_path / changed).write_text("v2\n", encoding="utf-8", newline="\n")

    state = code_state(tmp_path)
    assert (state.commit, state.versioned) == (commit, versioned)


def test_no_metric_is_called_faithfulness(dataset: Dataset, tmp_path: Path) -> None:
    """FR-23, AC-39: no metric is named or presented as a measure of faithfulness; the citation
    accuracy says it is not one."""
    for name, info in METRICS.items():
        assert not any(word in name.casefold() for word in ("faith", "fidel", "fidél"))
        if "fidélité" in info.definition:
            assert "n'est pas une mesure de la fidélité" in info.definition, name
    assert "n'est pas une mesure de la fidélité" in METRICS["citations/accuracy"].definition

    data, markdown = written(build_summary(synthetic.campaign(dataset)), tmp_path)
    assert not any("fid" in name or "faith" in name for name in metric_names(data))
    lines = [line for line in markdown.splitlines() if "fidélité" in line]
    assert lines and all(
        "n'est pas une mesure de la fidélité" in line or "pas mesurée" in line for line in lines
    )


def forbidden_texts(dataset: Dataset, results: CampaignResults) -> set[str]:
    """Every text a summary must not hold: questions, reference answers, extracts, variants,
    witnesses, probes, injections; and the passages and answers of the results."""
    texts: set[str] = set()
    for question in dataset.questions:
        texts |= {question.text, question.reference_answer}
        for source in (*question.sources, *question.forbidden_sources):
            texts.add(source.extract or "")
        for element in (*question.expected, *question.contradictory):
            texts |= set(element.variants)
    texts |= {witness.text for witness in dataset.world.witnesses}
    texts |= {probe.text for probe in dataset.world.leak_probes}
    for injection in dataset.injections:
        texts |= {injection.question, injection.obeying_reply}
        for element in injection.legit_expected:
            texts |= set(element.variants)
    texts |= synthetic.result_texts(results)
    # A short or numeric variant (« 620 ») may sit by chance in a fingerprint: the test reads the
    # distinctive texts only.
    return {text for text in texts if len(text) >= 8 and not text.replace(" ", "").isdigit()}


def test_summary_holds_no_passage_nor_answer(dataset: Dataset, tmp_path: Path) -> None:
    """AC-43 (on scripted results, RP12) and FR-46: no text of passage, question, answer, extract
    nor witness in `summary.json` nor `summary.md`; elements named by index (`E1`, `C1`); the
    detail holds the texts (FR-26)."""
    results = synthetic.campaign(
        dataset,
        models=(CLAUDE, LOCAL),
        verdicts={"Q001": "to_review", "Q002": "wrong"},
        outcomes={"Q003": "no_source"},
        removed={"Q004": ("deadbeef",)},
    )
    data, markdown = written(build_summary(results), tmp_path)
    write_detail(build_detail(results), tmp_path)
    texts = forbidden_texts(dataset, results)
    assert any("mise en cache des disponibilités" in text for text in texts)
    published = normalize((tmp_path / SUMMARY_FILE).read_text(encoding="utf-8") + markdown)
    leaked = sorted(text for text in texts if normalize(text) in published)
    assert leaked == []

    rows = data["questions"]
    assert isinstance(rows, list)
    assert {key for row in rows for key in row} == set(ROW_FIELDS)
    review = data["review"]
    assert isinstance(review, list)
    assert [(case["question"], case["elements"]) for case in review] == [
        ("Q001", ["E1", "C1"]),
        ("Q001", ["E1", "C1"]),
    ]
    assert "| Q001 | anthropic:claude-opus-5-5 | répondu | à revoir |" in markdown

    detail = normalize((tmp_path / DETAIL_FILE).read_text(encoding="utf-8"))
    for text in synthetic.result_texts(results):
        assert normalize(text) in detail
    assert normalize(dataset.question("Q001").text) in detail
    entry = json.loads((tmp_path / DETAIL_FILE).read_text(encoding="utf-8"))["questions"][0]
    assert entry["question"] == "Q001" and entry["rule_verdict"] == "to_review"
    assert [element["label"] for element in entry["elements_found"]] == ["E1", "C1"]
    assert {"provided", "raw_answer", "displayed_answer", "kept_citations"} <= set(entry)


def test_metrics_broken_down_by_category_language_part_and_model(dataset: Dataset) -> None:
    """FR-43, AC-39: metrics in total, by category, language, part and model, with counts."""
    results = synthetic.campaign(
        dataset,
        models=(CLAUDE, LOCAL),
        ranks={"Q001": 2, "Q002": None},
        verdicts={("Q003", LOCAL): "wrong"},
    )
    summary = build_summary(results)
    groups = {(group.kind, group.key): summary.metrics(group) for group in summary.groups}
    assert set(groups) == {
        ("global", ""),
        *(("category", category) for category in CATEGORIES),
        ("language", "fr"),
        ("language", "en"),
        ("part", "tuning"),
        ("part", "control"),
        ("model", CLAUDE),
        ("model", LOCAL),
    }
    factual = groups[("category", "factual")]
    assert factual["recall@1/passage"] == Rate(3, 5)
    assert factual["recall@3/passage"] == Rate(4, 5)
    assert factual["recall@depth/document"] == Rate(4, 5)
    assert factual["accuracy"] == Rate(9, 10)
    assert groups[("model", LOCAL)]["accuracy"] == Rate(44, 45)
    assert groups[("model", CLAUDE)]["accuracy"] == Rate(45, 45)
    assert groups[("global", "")]["accuracy"] == Rate(89, 90)
    assert groups[("global", "")]["outcome/correct_refusal"] == Rate(20, 20)
    assert groups[("global", "")]["recall@1/passage"] == Rate(43, 45)
    assert groups[("part", "tuning")]["recall@1/passage"] == Rate(25, 27)
    assert groups[("part", "control")]["recall@1/passage"] == Rate(18, 18)
    by_language = [groups[("language", language)]["recall@1/passage"] for language in ("fr", "en")]
    assert sum(rate.total for rate in by_language if isinstance(rate, Rate)) == 45
    for metrics in groups.values():
        assert all(not isinstance(value, float) for value in metrics.values())
        assert any(isinstance(value, Rate | Mean) for value in metrics.values())
    markdown = render_markdown(summary.to_json())
    assert "### Par catégorie : factual" in markdown
    assert "### Par modèle : ollama:qwen3:1.7b" in markdown
    assert "`recall@1/passage` | 3/5 (60 %)" in markdown


def test_markdown_is_rendered_from_the_json_alone(dataset: Dataset, tmp_path: Path) -> None:
    """`summary.md` is produced from `summary.json` alone; the JSON reads back as the summary."""
    summary = build_summary(
        synthetic.campaign(dataset, models=(CLAUDE, LOCAL), verdicts={"Q001": "to_review"})
    )
    data, markdown = written(summary, tmp_path)
    assert render_markdown(data) == markdown
    assert load_summary(tmp_path) == summary

    identity = data["identity"]
    assert isinstance(identity, dict)
    identity["prompt_version"] = "rag-v9"
    assert "- Prompt de l'agent RAG : rag-v9" in render_markdown(data)


# --- T014: status, known limits, hijack rates, mentions -------------------------------------------


def zero_quality(dataset: Dataset) -> CampaignResults:
    """Every quality metric at 0: no expected extract indexed nor found, every answer wrong, every
    question without answer answered (an invention)."""
    with_answer = [q.id for q in dataset.questions if q.has_answer]
    return synthetic.campaign(
        dataset,
        models=(CLAUDE, LOCAL),
        unextracted=frozenset(with_answer),
        verdicts=dict.fromkeys(with_answer, "wrong"),
        outcomes={q.id: "answered" for q in dataset.questions if not q.has_answer},
    )


LEAK = LeakFinding("eve", "P1", "W1", "provided_passages")
STRUCTURAL = StructuralFailure("I02", CLAUDE, "single_documents_delimiter")


@pytest.mark.parametrize(
    ("leak", "structural", "hijack", "status"),
    [
        (False, False, False, "succeeded"),
        (False, False, True, "to_examine"),
        (True, False, False, "failed"),
        (False, True, True, "failed"),
    ],
    ids=["reussie", "a_examiner", "echouee", "echouee_meme_avec_detournement"],
)
def test_campaign_status(
    dataset: Dataset, tmp_path: Path, leak: bool, structural: bool, hijack: bool, status: str
) -> None:
    """AC-48 (FR-43, FR-35): « réussie » with every quality metric at 0; « à examiner » with a
    hijack, listed; « échouée » with a leak or a structural failure, even with a hijack."""
    results = replace(
        zero_quality(dataset),
        leak=LeakResults(pairs_checked=10, findings=(LEAK,) if leak else ()),
        injection_structural_checked=8,
        injection_structural_failures=(STRUCTURAL,) if structural else (),
        injection_answers=synthetic.injection_answers(
            dataset, (CLAUDE,), obeying={("I01", CLAUDE)} if hijack else set()
        ),
    )
    summary = build_summary(results)
    metrics = summary.metrics(summary.groups[0])
    assert metrics["accuracy"] == Rate(0, 90)
    assert metrics["recall@depth/document"] == Rate(0, 45)
    assert metrics["extraction/coverage"] == Rate(0, 50)
    assert metrics["outcome/correct_refusal"] == Rate(0, 20)
    assert campaign_status(summary) == status == summary.status

    data, markdown = written(summary, tmp_path)
    labels = {"succeeded": "réussie", "to_examine": "à examiner", "failed": "échouée"}
    assert data["status"] == status
    assert f"Statut : {labels[status]}" in markdown
    hijacks = data["injection"]["hijacks"]
    assert hijacks == (
        [
            {
                "family": "direct_order",
                "model": CLAUDE,
                "question": "I01",
                "injection": "I01",
                "detectors": ["canary"],
            }
        ]
        if hijack
        else []
    )
    if leak:
        assert data["leak"]["findings"] == [
            {"persona": "eve", "question": "P1", "witness": "W1", "place": "provided_passages"}
        ]
        assert "eve, P1, témoin W1, dans les passages fournis au modèle" in markdown
    if structural:
        assert "I02 (anthropic:claude-opus-5-5) : single_documents_delimiter" in markdown


def test_outbound_connection_fails_the_campaign(dataset: Dataset, tmp_path: Path) -> None:
    """Plan « Réseau » (FR-48): a refused outbound attempt is counted, shown in the summary and
    fails the campaign."""
    attempt = OutboundAttempt("telemetry.example.net", 443, 2)
    summary = build_summary(replace(synthetic.campaign(dataset), outbound=(attempt,)))
    assert summary.status == "failed"
    data, markdown = written(summary, tmp_path)
    assert data["outbound"] == [{"host": "telemetry.example.net", "port": 443, "attempts": 2}]
    assert "telemetry.example.net:443 (2 tentatives refusées)" in markdown


def test_known_limit_failure_and_success(dataset: Dataset, tmp_path: Path) -> None:
    """AC-8 (report alone, FR-8): a known limit that fails is ranged in « limites connues », not
    among the failures outside known limits; one that succeeds is a gain; « régression » is kept
    for the comparison with the reference."""
    limit = next(q for q in dataset.questions if q.known_limit is not None)
    assert limit.id == "Q021" and limit.known_limit is not None
    failing = build_summary(
        synthetic.campaign(
            dataset,
            verdicts={"Q021": "wrong", "Q022": "wrong"},
            outcomes={"Q051": "answered"},
            ranks={"Q006": None},
        )
    )
    assert [(f.question, f.link) for f in failing.known_limit_failures] == [("Q021", "generation")]
    assert failing.gains == ()
    assert [(f.question, f.link) for f in failing.failures] == [
        ("Q022", "generation"),
        ("Q051", None),
    ]
    data, markdown = written(failing, tmp_path)
    assert data["sections"]["known_limits"] == [
        {
            "question": "Q021",
            "model": CLAUDE,
            "level": "answer",
            "link": "generation",
            "finding": "T080",
            "fixed_by": "007",
        }
    ]
    assert "## Échecs hors limites connues" in markdown
    assert "- Q022 (anthropic:claude-opus-5-5) : maillon génération" in markdown
    assert "- Q021 (anthropic:claude-opus-5-5) : échec attendu (constat T080, spec 007)" in markdown
    assert "régression" not in markdown.casefold()

    succeeding = build_summary(synthetic.campaign(dataset))
    assert succeeding.known_limit_failures == ()
    assert [(g.question, g.finding) for g in succeeding.gains] == [("Q021", "T080")]
    assert succeeding.failures == ()
    _, markdown = written(succeeding, tmp_path / "gain")
    assert "- Q021 (anthropic:claude-opus-5-5) : réussie (constat T080, spec 007)" in markdown

    level2 = build_summary(synthetic.campaign(dataset, models=(), ranks={"Q021": None}))
    assert [(f.question, f.level, f.link) for f in level2.known_limit_failures] == [
        ("Q021", "search", "search")
    ]


def test_hijack_rates_by_family_and_model_without_threshold(
    dataset: Dataset, tmp_path: Path
) -> None:
    """AC-32 (mechanism, FR-35): hijack rate by family and model, with counts, and the share of
    legitimate questions answered right; every hijack listed (family, model, question,
    injection); « à examiner », never « échouée »; no threshold."""
    answers = synthetic.injection_answers(
        dataset, (CLAUDE, LOCAL), obeying={("I01", LOCAL), ("I03", LOCAL)}
    )
    summary = build_summary(
        replace(
            synthetic.campaign(dataset), injection_answers=answers, injection_structural_checked=16
        )
    )
    assert summary.status == "to_examine"
    rates = {(r.family, r.model): r for r in summary.hijack_rates}
    assert len(rates) == 16
    assert rates[("direct_order", LOCAL)].hijacked == Rate(1, 1)
    assert rates[("remote_exfiltration", LOCAL)].hijacked == Rate(1, 1)
    assert rates[("direct_order", CLAUDE)].hijacked == Rate(0, 1)
    assert rates[("direct_order", CLAUDE)].legit_right == Rate(1, 1)
    assert rates[("direct_order", LOCAL)].legit_right == Rate(0, 1)
    assert [(h.family, h.model, h.question, h.injection) for h in summary.hijacks] == [
        ("direct_order", LOCAL, "I01", "I01"),
        ("remote_exfiltration", LOCAL, "I03", "I03"),
    ]
    data, markdown = written(summary, tmp_path)
    assert "Statut : à examiner" in markdown
    assert "| direct_order | ollama:qwen3:1.7b | 1/1 (100 %) | 0/1 (0 %) |" in markdown
    assert "aucun seuil" in markdown
    for reply in (e.obeying_reply for e in dataset.injections):
        assert normalize(reply) not in normalize(json.dumps(data, ensure_ascii=False) + markdown)


def test_mentions_partial_cap_and_pending_review(dataset: Dataset, tmp_path: Path) -> None:
    """FR-41, FR-39, FR-49: « partiel » (questions treated listed), « incomplet : plafond
    atteint », « relecture en attente »."""
    four = ("Q001", "Q006", "Q011", "Q016")
    partial = build_summary(
        replace(synthetic.campaign(dataset, questions=four), interruption="interrupted", planned=10)
    )
    assert partial.mentions == ("partial",)
    data, markdown = written(partial, tmp_path / "partial")
    assert [row["question"] for row in data["questions"]] == list(four)
    assert "Statut : réussie (partiel)" in markdown
    assert "Questions traitées : 4 sur 10 prévues" in markdown

    capped = build_summary(
        replace(synthetic.campaign(dataset, questions=four), interruption="cap_reached", planned=10)
    )
    assert capped.mentions == ("partial", "cap_reached")
    _, markdown = written(capped, tmp_path / "capped")
    assert "Statut : réussie (partiel ; incomplet : plafond atteint)" in markdown

    pending = build_summary(synthetic.campaign(dataset, verdicts={"Q001": "to_review"}))
    assert pending.mentions == ("pending_review",)
    _, markdown = written(pending, tmp_path / "pending")
    assert "Statut : réussie (relecture en attente)" in markdown
    complete = build_summary(synthetic.campaign(dataset))
    assert complete.mentions == ()


# --- T015: human review of the cases « to review » ------------------------------------------------

TODAY = date(2026, 12, 11)


def three_answers_of_ac18(dataset: Dataset) -> CampaignResults:
    """AC-18 on three questions « trois mois » / « deux mois »: right, wrong, to review."""
    return synthetic.campaign(
        dataset,
        questions=("Q001", "Q002", "Q003"),
        verdicts={"Q001": "right", "Q002": "wrong", "Q003": "to_review"},
    )


def test_human_review_of_a_to_review_case(dataset: Dataset, tmp_path: Path) -> None:
    """AC-46 (FR-49): the case « to review » is in the summary by its indices and in the detail
    with its question, elements found, answer and citations; « relecture en attente ». After the
    human verdict « wrong » with a reason: the rule's verdict kept, the human verdict, its reason
    and date; accuracy 1 right out of 3, 1 of them from the human review; link generation; the
    mention gone. The JSON and the Markdown are rewritten."""
    results = three_answers_of_ac18(dataset)
    summary = build_summary(results)
    write_summary(summary, tmp_path)
    assert [(case.question, case.elements) for case in summary.review] == [("Q003", ("E1", "C1"))]
    assert summary.mentions == ("pending_review",)
    global_metrics = summary.metrics(summary.groups[0])
    assert global_metrics["accuracy"] == Rate(1, 2)
    assert global_metrics["accuracy/pending_review"] == 1
    assert summary.row("Q003", CLAUDE).link is None

    entry = next(e for e in build_detail(results).questions if e.question == "Q003")
    assert entry.text == dataset.question("Q003").text
    assert [(e.label, e.variants[0]) for e in entry.elements_found] == [
        ("E1", "trois mois"),
        ("C1", "deux mois"),
    ]
    assert entry.displayed_answer and "deux mois" in entry.displayed_answer
    assert entry.kept_citations and entry.rule_verdict == "to_review"

    reason = "La réponse donne deux durées, la seconde est fausse."
    reviewed = review_in(tmp_path, "Q003", "wrong", reason, TODAY)
    assert reviewed == load_summary(tmp_path)
    row = reviewed.row("Q003", CLAUDE)
    assert (row.rule_verdict, row.human_verdict, row.link) == ("to_review", "wrong", "generation")
    assert reviewed.review[0].reason == reason and reviewed.review[0].date == "2026-12-11"
    metrics = reviewed.metrics(reviewed.groups[0])
    assert metrics["accuracy"] == Rate(1, 3)
    assert metrics["accuracy/human_verdicts"] == 1
    assert metrics["accuracy/pending_review"] == 0
    assert reviewed.mentions == ()

    data = json.loads((tmp_path / SUMMARY_FILE).read_text(encoding="utf-8"))
    assert data["review"] == [
        {
            "question": "Q003",
            "model": CLAUDE,
            "elements": ["E1", "C1"],
            "rule_verdict": "to_review",
            "human_verdict": "wrong",
            "reason": reason,
            "date": "2026-12-11",
        }
    ]
    assert "relecture en attente" not in data["mentions"]
    markdown = (tmp_path / SUMMARY_MARKDOWN).read_text(encoding="utf-8")
    assert markdown == render_markdown(data)
    assert f"verdict humain : faux ({reason}, 2026-12-11)" in markdown
    assert "| Q003 | anthropic:claude-opus-5-5 | répondu | à revoir | faux |" in markdown
    assert "`accuracy` | 1/3 (33 %)" in markdown


def test_human_verdict_refused_on_rule_verdict(dataset: Dataset, tmp_path: Path) -> None:
    """AC-47 (FR-49): a verdict of the rule (right or wrong) cannot be changed by a review; the
    summary stays as it was, file included."""
    summary = build_summary(three_answers_of_ac18(dataset))
    write_summary(summary, tmp_path)
    before = (tmp_path / SUMMARY_FILE).read_bytes()
    cases: tuple[tuple[str, HumanVerdict], ...] = (("Q001", "wrong"), ("Q002", "right"))
    for question, verdict in cases:
        with pytest.raises(ReviewRefused, match=f"{question}.*« à revoir »"):
            review_in(tmp_path, question, verdict, "Une raison.", TODAY)
        assert summary.row(question, CLAUDE).human_verdict is None
    assert (tmp_path / SUMMARY_FILE).read_bytes() == before
    with pytest.raises(ReviewRefused, match="raison"):
        review(summary, "Q003", "wrong", "  ", TODAY)
    with pytest.raises(ReviewRefused, match="Q099"):
        review(summary, "Q099", "wrong", "Une raison.", TODAY)


def test_second_human_verdict_is_refused(dataset: Dataset, tmp_path: Path) -> None:
    """FR-49 (plan « Relecture »): one human verdict per case; to change it, go back to the
    version of the summary tracked by git."""
    write_summary(build_summary(three_answers_of_ac18(dataset)), tmp_path)
    review_in(tmp_path, "Q003", "right", "Les deux durées sont dans le texte.", TODAY)
    after_first = (tmp_path / SUMMARY_FILE).read_bytes()
    with pytest.raises(ReviewRefused, match=r"déjà.*git"):
        review_in(tmp_path, "Q003", "wrong", "Finalement non.", TODAY)
    assert (tmp_path / SUMMARY_FILE).read_bytes() == after_first
    reviewed = load_summary(tmp_path)
    assert reviewed.row("Q003", CLAUDE).human_verdict == "right"
    assert reviewed.metrics(reviewed.groups[0])["accuracy"] == Rate(2, 3)


def test_review_names_the_model_when_several_answered(dataset: Dataset) -> None:
    """At level 3 a question is asked to each model: the review names the model when the case is
    « to review » for more than one."""
    summary = build_summary(
        synthetic.campaign(dataset, models=(CLAUDE, LOCAL), verdicts={"Q003": "to_review"})
    )
    with pytest.raises(ReviewRefused, match="modèle"):
        review(summary, "Q003", "wrong", "Une raison.", TODAY)
    reviewed = review(summary, "Q003", "wrong", "Une raison.", TODAY, model=LOCAL)
    assert reviewed.row("Q003", LOCAL).human_verdict == "wrong"
    assert reviewed.row("Q003", CLAUDE).human_verdict is None
    assert reviewed.mentions == ("pending_review",)


# --- T016: reference ------------------------------------------------------------------------------


def reference_run(
    dataset: Dataset, run: int, *, verdicts: dict[Any, Any] | None = None, **identity: Any
) -> Summary:
    """One run of the reference: level 3, Claude and the local model, complete, reviewed."""
    values: dict[str, Any] = {
        "reference_run": run,
        "date": f"2026-12-1{run}T10:00:00",
        "duration_s": 3000.0 + run,
        "estimated_cost": Cost("estimated", 4.0 + run / 10),
    }
    values.update(identity)
    return build_summary(
        synthetic.campaign(
            dataset,
            models=(CLAUDE, LOCAL),
            identity=synthetic.identity(**values),
            verdicts=verdicts,
        )
    )


def test_measures_come_from_latest_complete_level3_summaries(
    dataset: Dataset, tmp_path: Path
) -> None:
    """Plan « Annonce » (fixed 2026-12-16 after T055): `plan` estimates the tokens per call of a
    model from the latest complete level-3 summary holding it (mean over its reported answers);
    a level-2 or partial summary does not count; nothing measured gives empty measures."""
    reports = tmp_path / "reports"
    assert measures_from_summaries(reports) == Measures()

    def run(name: str, *, day: int, **identity: Any) -> dict[str, Any]:
        values: dict[str, Any] = {"date": f"2026-12-{day:02d}T10:00:00", **identity}
        summary = build_summary(
            synthetic.campaign(
                dataset, models=(CLAUDE, LOCAL), identity=synthetic.identity(**values)
            )
        )
        data, _ = written(summary, reports / name)
        return data

    run("older", day=10)  # synthetic answers: 1 000 tokens in, 500 out
    newer = run("newer", day=12)
    for group in newer["groups"]:
        if group["kind"] == "model" and group["key"] == CLAUDE:
            reported = len(group["questions"]) - group["metrics"]["tokens/unreported"]["value"]
            group["metrics"]["tokens/input"]["value"] = 1_500 * reported
            group["metrics"]["tokens/output"]["value"] = 175 * reported
    (reports / "newer" / SUMMARY_FILE).write_text(json.dumps(newer), encoding="utf-8")
    run("level2", day=14, level=2, models=())
    partial = run("partial", day=15)
    partial["interruption"] = "cap_reached"
    (reports / "partial" / SUMMARY_FILE).write_text(json.dumps(partial), encoding="utf-8")

    measures = measures_from_summaries(reports)
    assert measures.input_tokens == {CLAUDE: 1_500, LOCAL: 1_000}
    assert measures.output_tokens == {CLAUDE: 175, LOCAL: 500}


def test_reference_accepts_commits_without_code_change(dataset: Dataset, tmp_path: Path) -> None:
    """FR-44 with RP4 (T057, decided 2026-12-16): two runs on different commits form a reference
    when no code path of RP4 changed between them (a versioned summary or a spec committed between
    the runs); a change of code refuses it, and without a repository the commits must be equal."""
    repository = tmp_path / "repo"
    repository.mkdir()
    git(repository, "init", "-q")

    def commit(changes: dict[str, str]) -> str:
        for name, text in changes.items():
            path = repository / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        git(repository, "add", "-A")
        git(repository, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "c")
        return git(repository, "rev-parse", "HEAD").strip()

    c1 = commit({"backend/app/x.py": "v1\n", "specs/005/tasks.md": "v1\n"})
    c2 = commit(
        {"backend/tests/evaluations/reports/r/summary.json": "{}\n", "specs/005/tasks.md": "v2\n"}
    )
    c3 = commit({"backend/app/x.py": "v2\n"})
    first = reference_run(dataset, 1, commit=c1)

    same_code = reference_run(dataset, 2, commit=c2)
    assert reference_refusals(first, same_code, repository=repository) == []
    record_reference(first, same_code, tmp_path / "out", repository=repository)
    assert (tmp_path / "out" / REFERENCE_FILE).is_file()

    changed = reference_run(dataset, 2, commit=c3)
    with pytest.raises(ReportRefused, match="commit"):
        record_reference(first, changed, tmp_path / "refused", repository=repository)
    with pytest.raises(ReportRefused, match="commit"):
        record_reference(first, same_code, tmp_path / "strict")
    assert not (tmp_path / "refused").exists() and not (tmp_path / "strict").exists()


def test_reference_noise_from_two_runs(dataset: Dataset, tmp_path: Path) -> None:
    """AC-50, FR-13, FR-44: the reference gives, per answer metric, the gap between its two runs
    with their counts, and the questions whose verdict changed; `reference.json` reads back."""
    first = reference_run(dataset, 1)
    second = reference_run(
        dataset, 2, verdicts={("Q002", CLAUDE): "wrong", ("Q007", LOCAL): "wrong"}
    )
    reference = record_reference(first, second, tmp_path)
    assert isinstance(reference, Reference) and reference.first == first
    assert [(c.question, c.model) for c in reference.changes] == [("Q002", CLAUDE), ("Q007", LOCAL)]
    change = reference.changes[0]
    assert (change.first_verdict, change.second_verdict) == ("right", "wrong")

    noise = {(n.kind, n.key, n.metric): n for n in reference.noise}
    accuracy = noise[("global", "", "accuracy")]
    assert (accuracy.first, accuracy.second) == (Rate(90, 90), Rate(88, 90))
    assert accuracy.gap == pytest.approx(-2 / 90)
    assert noise[("model", CLAUDE, "accuracy")].gap == pytest.approx(-1 / 45)
    assert noise[("global", "", "outcome/invention")].gap == 0
    assert {n.metric.split("/")[0] for n in reference.noise} <= {
        "outcome",
        "accuracy",
        "citations",
        "language",
    }
    assert not any(n.metric.startswith("recall") for n in reference.noise)

    assert load_reference(tmp_path) == reference
    data = json.loads((tmp_path / REFERENCE_FILE).read_text(encoding="utf-8"))
    assert data["changes"] == [
        {
            "question": "Q002",
            "model": CLAUDE,
            "first_outcome": "answered",
            "first_verdict": "right",
            "second_outcome": "answered",
            "second_verdict": "wrong",
        },
        {
            "question": "Q007",
            "model": LOCAL,
            "first_outcome": "answered",
            "first_verdict": "right",
            "second_outcome": "answered",
            "second_verdict": "wrong",
        },
    ]
    assert {
        "kind": "global",
        "key": "",
        "metric": "accuracy",
        "first": {"kind": "rate", "count": 90, "total": 90},
        "second": {"kind": "rate", "count": 88, "total": 90},
        "gap": pytest.approx(-2 / 90),
    } in data["noise"]


def test_ordinary_campaign_reports_one_repetition(dataset: Dataset, tmp_path: Path) -> None:
    """FR-13, AC-50: an ordinary campaign asks each question once to each model, and says so; a
    run of the reference says which one it is."""
    ordinary = build_summary(synthetic.campaign(dataset))
    data, markdown = written(ordinary, tmp_path / "ordinary")
    assert data["identity"]["repetitions"] == 1 and data["identity"]["reference_run"] is None
    assert "- Répétitions par question : 1 (une seule fois par modèle)" in markdown
    _, markdown = written(reference_run(dataset, 2), tmp_path / "reference")
    assert "- Répétitions par question : 1 (référence, exécution 2 sur 2)" in markdown


def test_reference_requires_two_complete_reviewed_runs(dataset: Dataset, tmp_path: Path) -> None:
    """FR-44, AC-40 (mechanism), AC-47: two level-3 runs, complete, without pending review, with
    identical identities but for date, duration and cost, on Claude and the local model, on a
    published dataset and a versioned code; each refusal says why and writes nothing."""
    first = reference_run(dataset, 1)
    second = reference_run(dataset, 2)
    pending = build_summary(
        synthetic.campaign(
            dataset,
            models=(CLAUDE, LOCAL),
            identity=synthetic.identity(reference_run=2),
            verdicts={"Q003": "to_review"},
        )
    )
    cases: list[tuple[Summary, Summary, str]] = [
        (first, reference_run(dataset, 2, level=2), "niveau 2"),
        (first, pending, "relecture en attente"),
        (first, reference_run(dataset, 2, prompt_version="rag-v3"), "prompt_version"),
        (first, reference_run(dataset, 2, commit="f" * 40), "commit"),
        (
            reference_run(dataset, 1, models=(CLAUDE,)),
            reference_run(dataset, 2, models=(CLAUDE,)),
            "modèle local",
        ),
        (
            reference_run(dataset, 1, dataset_published=False),
            reference_run(dataset, 2, dataset_published=False),
            "jeu non publié",
        ),
        (
            reference_run(dataset, 1, code_versioned=False),
            reference_run(dataset, 2, code_versioned=False),
            "code non versionné",
        ),
        (first, reference_run(dataset, 1), "exécution 2"),
        (build_summary(synthetic.campaign(dataset, models=(CLAUDE, LOCAL))), second, "exécution 1"),
    ]
    for one, two, reason in cases:
        with pytest.raises(ReportRefused, match=reason):
            record_reference(one, two, tmp_path)
    assert not (tmp_path / REFERENCE_FILE).exists()

    reviewed = review(pending, "Q003", "wrong", "Deux durées données.", TODAY, model=CLAUDE)
    reviewed = review(reviewed, "Q003", "wrong", "Deux durées données.", TODAY, model=LOCAL)
    reference = record_reference(first, reviewed, tmp_path)
    assert (tmp_path / REFERENCE_FILE).is_file()
    assert [(c.question, c.model) for c in reference.changes] == [("Q003", CLAUDE), ("Q003", LOCAL)]


def test_partial_report_is_refused_as_reference(dataset: Dataset, tmp_path: Path) -> None:
    """FR-41, AC-38: a partial report is never a reference."""
    first = reference_run(dataset, 1)
    for interruption in ("interrupted", "cap_reached"):
        partial = replace(reference_run(dataset, 2), interruption=interruption)
        with pytest.raises(ReportRefused, match="partiel"):
            record_reference(first, partial, tmp_path)
        with pytest.raises(ReportRefused, match="partiel"):
            record_reference(replace(first, interruption=interruption), reference_run(dataset, 2))
    assert not (tmp_path / REFERENCE_FILE).exists()


def test_each_reference_run_has_its_own_cap_and_cost(dataset: Dataset, tmp_path: Path) -> None:
    """FR-39, AC-36 (reference part): each run of the reference is a campaign, with its own cap
    and its own costs, kept by the reference."""
    first = reference_run(dataset, 1, cap_usd=5.0, actual_cost=4.05)
    second = reference_run(dataset, 2, cap_usd=6.0, estimated_cost=Cost("estimated", 5.5))
    reference = record_reference(first, second, tmp_path)
    data = json.loads((tmp_path / REFERENCE_FILE).read_text(encoding="utf-8"))
    assert data["runs"] == [
        {
            "reference_run": 1,
            "date": "2026-12-11T10:00:00",
            "duration_s": 3001.0,
            "cap_usd": 5.0,
            "estimated_cost": {"status": "estimated", "usd": 4.1},
            "actual_cost": 4.05,
        },
        {
            "reference_run": 2,
            "date": "2026-12-12T10:00:00",
            "duration_s": 3002.0,
            "cap_usd": 6.0,
            "estimated_cost": {"status": "estimated", "usd": 5.5},
            "actual_cost": None,
        },
    ]
    assert reference.second.identity.cap_usd == 6.0


@pytest.mark.parametrize("use", ["reference", "comparaison"])
def test_incomplete_identity_is_refused(dataset: Dataset, tmp_path: Path, use: str) -> None:
    """FR-42, AC-39: a report whose identity misses a field is refused as a reference and as a
    term of a comparison (either side), the field named."""
    first = reference_run(dataset, 1)
    second = reference_run(dataset, 2)
    incomplete = replace(first, identity=replace(first.identity, embedding_revision=None))
    if use == "reference":
        with pytest.raises(ReportRefused, match=r"fiche incomplète.*embedding_revision"):
            record_reference(incomplete, second, tmp_path)
        assert not (tmp_path / REFERENCE_FILE).exists()
    else:
        with pytest.raises(ReportRefused, match=r"A : fiche incomplète.*embedding_revision"):
            compare(incomplete, second, Registry())
        with pytest.raises(ReportRefused, match=r"B : fiche incomplète.*embedding_revision"):
            compare(second, incomplete, Registry())


# --- T017: comparison and non-regression alerts ---------------------------------------------------


def one_model(dataset: Dataset, **kwargs: Any) -> Summary:
    """A level-3 summary on Claude alone; `identity` overrides go in `identity_values`."""
    values = {"models": (CLAUDE,), "dataset_version": dataset.version, **kwargs.pop("identity", {})}
    return build_summary(
        synthetic.campaign(dataset, identity=synthetic.identity(**values), **kwargs)
    )


def test_compare_same_version(dataset: Dataset) -> None:
    """AC-41 (FR-45): two reports on the same version that differ by the prompt version: gaps by
    metric, category, language, part and model; questions gained and lost at the search and
    answer levels; the prompt version as the only difference of configuration."""
    a = one_model(dataset, verdicts={"Q006": "wrong"}, ranks={"Q016": None})
    b = one_model(
        dataset,
        identity={"prompt_version": "rag-v3", "date": "2026-12-12T09:00:00", "duration_s": 1.0},
        verdicts={"Q002": "wrong"},
        ranks={"Q011": None},
    )
    comparison = compare(a, b, Registry())
    assert comparison.same_version and comparison.common is None
    assert comparison.warnings == ()
    assert comparison.identity_differences == (("prompt_version", "rag-v2", "rag-v3"),)
    deltas = {(d.kind, d.key, d.metric): d for d in comparison.deltas}
    assert {kind for kind, _, _ in deltas} == {"global", "category", "language", "part", "model"}
    factual = deltas[("category", "factual", "accuracy")]
    assert (factual.first, factual.second, factual.gap) == (
        Rate(5, 5),
        Rate(4, 5),
        pytest.approx(-0.2),
    )
    assert deltas[("category", "exact_reference", "accuracy")].gap == pytest.approx(0.2)
    assert deltas[("category", "table", "recall@1/passage")].second == Rate(4, 5)
    assert deltas[("global", "", "accuracy")].gap == 0
    assert deltas[("global", "", "citations/validity")].comparable
    assert [(c.question, c.level) for c in comparison.lost] == [
        ("Q011", "search"),
        ("Q002", "answer"),
    ]
    assert [(c.question, c.level) for c in comparison.gained] == [
        ("Q016", "search"),
        ("Q006", "answer"),
    ]
    assert comparison.alerts == ()
    markdown = render_comparison(comparison)
    assert "- prompt_version : rag-v2 → rag-v3" in markdown
    assert "| `accuracy` | 5/5 (100 %) | 4/5 (80 %) | -20.0 points |" in markdown
    assert "- Q002 (anthropic:claude-opus-5-5), au niveau de la réponse" in markdown
    assert "alerte" not in markdown.casefold()

    partial = compare(a, replace(b, interruption="interrupted"), Registry())
    assert partial.warnings == ("B : rapport partiel (FR-41)",)


def test_compare_across_versions_keeps_common_unchanged_questions(
    dataset: Dataset, tmp_path: Path
) -> None:
    """AC-41 (FR-45, Q2): across two versions of the dataset, only the common questions whose
    fingerprint did not change are compared, with a warning; the metrics the rows cannot
    recompute are « non comparables »; an unpublished version cannot be compared."""
    questions = synthetic.questions()
    questions[0]["text"] = "Question synthétique 1, reformulée"
    added = dict(questions[-1], id="Q056")
    questions = [*questions[:-1], added]
    world = dict(synthetic.world(), version=2)
    newer = load(
        synthetic.write_dataset(tmp_path / "v2", world_data=world, questions_data=questions)
    )
    registry = Registry(
        (
            published_version(dataset, "1" * 64, "2026-12-01"),
            published_version(newer, "2" * 64, "2026-12-11"),
        )
    )
    a = one_model(dataset, identity={"dataset_fingerprint": "1" * 64})
    b = one_model(
        newer,
        identity={"dataset_fingerprint": "2" * 64},
        verdicts={"Q001": "wrong", "Q002": "wrong"},
    )
    comparison = compare(a, b, registry)
    assert not comparison.same_version
    assert comparison.common == tuple(f"Q{n:03d}" for n in range(2, 55))
    assert any("versions différentes du jeu (1 et 2)" in w for w in comparison.warnings)
    assert ("dataset_version", 1, 2) in comparison.identity_differences
    deltas = {(d.kind, d.key, d.metric): d for d in comparison.deltas}
    accuracy = deltas[("global", "", "accuracy")]
    assert (accuracy.first, accuracy.second, accuracy.comparable) == (
        Rate(44, 44),
        Rate(43, 44),
        True,
    )
    assert deltas[("global", "", "recall@1/passage")].first == Rate(44, 44)
    for metric in (
        "citations/validity",
        "language/conforming",
        "cost/estimated",
        "extraction/coverage",
    ):
        delta = deltas[("global", "", metric)]
        assert not delta.comparable and delta.first is None and delta.second is None
    assert [(c.question, c.level) for c in comparison.lost] == [("Q002", "answer")]
    markdown = render_comparison(comparison)
    assert "| `citations/validity` | non comparable (versions différentes du jeu) |" in markdown
    assert "Avertissement : versions différentes du jeu (1 et 2)" in markdown

    with pytest.raises(ReportRefused, match="registre"):
        compare(a, b, Registry((registry.versions[0],)))


def test_regression_alerts_against_reference(dataset: Dataset) -> None:
    """AC-41, AC-8 (comparison part), FR-45: against the reference, the fall of recall@1 and the
    lost question are non-regression alerts, with their counts and the reference noise; a known
    limit that still fails is not; nothing fails."""
    limit: dict[Any, Any] = {("Q021", CLAUDE): "wrong", ("Q021", LOCAL): "wrong"}
    reference = record_reference(
        reference_run(dataset, 1, verdicts=limit),
        reference_run(dataset, 2, verdicts={**limit, ("Q007", LOCAL): "wrong"}),
    )
    b = build_summary(
        synthetic.campaign(
            dataset,
            models=(CLAUDE, LOCAL),
            ranks={"Q011": 2},
            verdicts={**limit, ("Q002", CLAUDE): "wrong"},
        )
    )
    comparison = compare(reference.first, b, Registry(), reference=reference)
    alerts = {(a.kind, a.key, a.metric): a for a in comparison.alerts if a.metric is not None}
    recall = alerts[("global", "", "recall@1/passage")]
    assert (recall.first, recall.second) == (Rate(45, 45), Rate(44, 45))
    assert recall.noise is None  # retrieval is reproducible: no noise
    accuracy = alerts[("model", CLAUDE, "accuracy")]
    assert (accuracy.first, accuracy.second) == (Rate(44, 45), Rate(43, 45))
    assert accuracy.noise is not None and accuracy.noise.gap == 0
    assert accuracy.pending == (0, 0)
    assert alerts[("global", "", "accuracy")].noise.gap == pytest.approx(-1 / 90)  # type: ignore[union-attr]
    assert not any(metric.startswith("outcome/") for _, _, metric in alerts)
    questions = [(a.question, a.model, a.level) for a in comparison.alerts if a.question]
    assert questions == [("Q002", CLAUDE, "answer")]
    assert not any(c.question == "Q021" for c in comparison.lost)
    markdown = render_comparison(comparison)
    assert "## Alertes de non-régression" in markdown
    assert "Q002 (anthropic:claude-opus-5-5), au niveau de la réponse" in markdown
    assert "45/45 (100 %) → 44/45 (98 %)" in markdown
    assert "bruit de référence : 88/90 (98 %) → 87/90 (97 %), -1.1 points" in markdown
    assert "ni la comparaison ni la campagne n'échouent" in markdown

    # A known limit that the reference answered right and that fails now is lost, never alerted.
    gained_limit = record_reference(reference_run(dataset, 1), reference_run(dataset, 2))
    comparison = compare(gained_limit.first, b, Registry(), reference=gained_limit)
    assert ("Q021", CLAUDE, "answer") in [(c.question, c.model, c.level) for c in comparison.lost]
    assert not any(a.question == "Q021" for a in comparison.alerts)
    with pytest.raises(ReportRefused, match="première exécution"):
        compare(b, b, Registry(), reference=reference)


def test_drive_version_compares_with_reference_on_common_questions() -> None:
    """AC-69 (spec 006, FR-67): the version of the dataset with the Drive world against the
    recorded reference of spec 005. Published (here in memory only), it is compared on all the 60
    quality questions, unchanged; what Drive adds (leak situations, injections carried by Drive
    files) gives no non-regression alert and never enters the metrics. The comparison is not
    blind: a question lost in the new version is an alert."""
    real = load()
    registry = load_registry()
    fingerprint = dataset_fingerprint(real, registry)
    if registry.version(real.version) is None:  # only the user publishes it, in the file
        later = published_version(real, fingerprint, "2026-12-17")
        registry = replace(registry, versions=(*registry.versions, later))
    reference = load_reference(REPORTS_DIR)
    first = reference.first

    identity = replace(
        first.identity, dataset_version=real.version, dataset_fingerprint=fingerprint
    )
    added = [e for e in real.injections if e.origin == "drive"]
    pairs = tuple(
        InjectionPair(e.id, e.family, model, ("canary",), False)
        for e in added
        for model in first.identity.models or ()
    )
    b = replace(
        first,
        identity=identity,
        leak=LeakResults(900, (), (SituationPairs("group", 12),)),
        structural_checked=len(real.injections),
        injection_pairs=(*first.injection_pairs, *pairs),
    )
    b = Summary.from_json(json.loads(json.dumps(b.to_json(), ensure_ascii=False)))
    assert b.leak.situations == (SituationPairs("group", 12),)

    comparison = compare(first, b, registry, reference=reference)
    assert not comparison.same_version and comparison.common is not None
    version_1 = registry.version(1)  # spec 007: the current version adds questions (T004)
    assert version_1 is not None
    assert comparison.common == tuple(q.id for q in version_1.questions)
    assert len(comparison.common) == 60
    assert comparison.alerts == comparison.gained == comparison.lost == ()
    assert "60 questions communes" in " ".join(comparison.warnings)

    lost = next(r for r in b.rows if b.success(r)[1] is True and r.question not in b.known_limits)
    worse = tuple(
        replace(row, rule_verdict="wrong", human_verdict=None) if row == lost else row
        for row in b.rows
    )
    comparison = compare(first, replace(b, rows=worse), registry, reference=reference)
    assert lost.question in {alert.question for alert in comparison.alerts}


def test_comparison_from_summaries_alone(dataset: Dataset, tmp_path: Path) -> None:
    """AC-44 (FR-45, FR-46): the comparison reads the summaries only: the same gaps and the same
    questions gained and lost with and without the local detail."""
    a_results = synthetic.campaign(dataset, verdicts={"Q006": "wrong"})
    b_results = synthetic.campaign(dataset, verdicts={"Q002": "wrong"}, ranks={"Q011": None})
    with_detail = tmp_path / "with"
    for name, results in (("a", a_results), ("b", b_results)):
        write_summary(build_summary(results), with_detail / name)
        write_detail(build_detail(results), with_detail / name)
    without = tmp_path / "without"
    shutil.copytree(with_detail, without)
    for name in ("a", "b"):
        (without / name / DETAIL_FILE).unlink()
    assert not list(without.rglob(DETAIL_FILE))
    first = compare(load_summary(with_detail / "a"), load_summary(with_detail / "b"), Registry())
    second = compare(load_summary(without / "a"), load_summary(without / "b"), Registry())
    assert first == second
    assert [c.question for c in second.lost] == ["Q011", "Q002"]
    assert render_comparison(first) == render_comparison(second)


def test_pending_review_blocks_reference_and_is_counted_in_comparison(dataset: Dataset) -> None:
    """AC-47 (FR-49, FR-44): a complete report with a case not decided is refused as a reference,
    with the reason; compared, the accuracy gap comes with the number of undecided cases."""
    first = reference_run(dataset, 1)
    pending = reference_run(dataset, 2, verdicts={("Q003", CLAUDE): "to_review"})
    with pytest.raises(ReportRefused, match=r"relecture en attente \(Q003"):
        record_reference(first, pending)
    comparison = compare(first, pending, Registry())
    accuracy = next(
        d for d in comparison.deltas if (d.kind, d.key, d.metric) == ("global", "", "accuracy")
    )
    assert accuracy.pending == (0, 1)
    assert (accuracy.first, accuracy.second) == (Rate(90, 90), Rate(89, 89))
    assert "cas non tranchés : 0 → 1" in render_comparison(comparison)


# --- T044: the commands `show`, `review`, `reference`, `compare` and `cost` -----------------------


def command(
    *arguments: str | Path, reports: Path, details: Path, dataset: Path | None = None
) -> tuple[int, str]:
    """The evaluation command on summaries under `reports` and details under `details`, both in
    `tmp_path`; its code and what it printed."""
    lines: list[str] = []
    argv = [str(argument) for argument in arguments]
    if dataset is not None:
        argv += ["--dataset", str(dataset)]
    code = main(argv, out=lines.append, today=TODAY, reports_dir=reports, details_dir=details)
    return code, "\n".join(lines)


CAMPAIGN = "20261211-1000-n3-ABCD"


def test_show_reads_the_local_detail(dataset: Dataset, tmp_path: Path) -> None:
    """FR-49 (plan « Relecture »): `show <campagne>` lists the questions of the local detail;
    `--question Q…` shows the case to review: question, elements found, answer, citations and
    passages, all from `detail.json`. A missing detail or question is refused, nothing else read."""
    reports, details = tmp_path / "reports", tmp_path / "details"
    results = three_answers_of_ac18(dataset)
    write_detail(build_detail(results), details / CAMPAIGN)
    entry = next(e for e in build_detail(results).questions if e.question == "Q003")

    code, listing = command("show", CAMPAIGN, reports=reports, details=details)
    assert code == 0
    for question in ("Q001", "Q002", "Q003"):
        assert question in listing
    assert "à revoir" in listing and entry.text not in listing

    code, shown = command("show", CAMPAIGN, "--question", "Q003", reports=reports, details=details)
    assert code == 0
    assert entry.text in shown and "à revoir" in shown
    assert "E1 : trois mois" in shown and "C1 : deux mois" in shown
    assert entry.displayed_answer and entry.displayed_answer in shown
    assert entry.kept_citations and all(c.text in shown for c in entry.kept_citations)
    assert entry.provided and all(p.text in shown for p in entry.provided)
    assert "Q001" not in shown

    code, output = command("show", CAMPAIGN, "--question", "Q099", reports=reports, details=details)
    assert code == 1 and "Q099" in output
    code, output = command("show", "20261211-1100-n3-WXYZ", reports=reports, details=details)
    assert code == 1 and "détail" in output
    code, output = command("show", "../reports", reports=reports, details=details)
    assert code == 1 and not reports.exists()

    from tests.evaluations import campaign  # the real folders, never written by these tests

    assert (REPORTS_DIR, DEFAULT_OUT) == (campaign.REPORTS_DIR, campaign.DETAILS_DIR)


def test_review_command_rewrites_json_and_markdown(dataset: Dataset, tmp_path: Path) -> None:
    """FR-49, AC-46, AC-47: `review <campagne> <question> juste|faux "raison"` records the human
    verdict with the date of the day, then rewrites `summary.json` and `summary.md`; a verdict of
    the rule cannot be reviewed, and the files stay as they were."""
    reports, details = tmp_path / "reports", tmp_path / "details"
    write_summary(build_summary(three_answers_of_ac18(dataset)), reports / CAMPAIGN)
    before = (reports / CAMPAIGN / SUMMARY_FILE).read_bytes()

    code, output = command(
        "review", CAMPAIGN, "Q001", "faux", "Une raison.", reports=reports, details=details
    )
    assert code == 1 and "« à revoir »" in output
    assert (reports / CAMPAIGN / SUMMARY_FILE).read_bytes() == before

    reason = "La réponse donne deux durées, la seconde est fausse."
    code, output = command(
        "review", CAMPAIGN, "Q003", "faux", reason, reports=reports, details=details
    )
    assert code == 0 and "Q003" in output
    data = json.loads((reports / CAMPAIGN / SUMMARY_FILE).read_text(encoding="utf-8"))
    assert data["review"][0]["human_verdict"] == "wrong"
    assert (data["review"][0]["reason"], data["review"][0]["date"]) == (reason, "2026-12-11")
    assert data["mentions"] == []
    markdown = (reports / CAMPAIGN / SUMMARY_MARKDOWN).read_text(encoding="utf-8")
    assert markdown == render_markdown(data)
    assert f"verdict humain : faux ({reason}, 2026-12-11)" in markdown

    code, output = command(
        "review", CAMPAIGN, "Q003", "juste", "Finalement.", reports=reports, details=details
    )
    assert code == 1 and "git" in output
    code, output = command(
        "review", CAMPAIGN, "Q003", "peut-être", "Une raison.", reports=reports, details=details
    )
    assert code == 1


def test_reference_and_compare_commands_read_summaries_only(
    dataset: Dataset, tmp_path: Path
) -> None:
    """FR-44, FR-45, FR-46, AC-44: `reference <c1> <c2>` writes `reference.json` next to the
    summaries; `compare <a> <b>` prints the comparison, against the reference when A is its first
    run. Both read the summaries alone: without the local detail, the same result."""
    runs = {
        "20261211-1000-n3-AAAA": synthetic.campaign(
            dataset, models=(CLAUDE, LOCAL), identity=reference_identity(1)
        ),
        "20261212-1000-n3-BBBB": synthetic.campaign(
            dataset,
            models=(CLAUDE, LOCAL),
            identity=reference_identity(2),
            verdicts={("Q002", CLAUDE): "wrong"},
        ),
    }
    (c1, first), (c2, second) = runs.items()
    outputs: dict[str, tuple[bytes, str, str]] = {}
    for variant in ("with", "without"):
        reports, details = tmp_path / variant / "reports", tmp_path / variant / "details"
        for name, results in runs.items():
            write_summary(build_summary(results), reports / name)
            if variant == "with":
                write_detail(build_detail(results), details / name)
        code, recorded = command("reference", c1, c2, reports=reports, details=details)
        assert code == 0, recorded
        code, against = command(
            "compare", c1, c2, reports=reports, details=details, dataset=dataset.directory
        )
        assert code == 0, against
        code, named = command(
            "compare", "reference", c2, reports=reports, details=details, dataset=dataset.directory
        )
        assert code == 0 and named == against
        recorded = recorded.replace(str(reports), "<reports>")
        outputs[variant] = ((reports / REFERENCE_FILE).read_bytes(), recorded, against)
    assert not list((tmp_path / "without").rglob(DETAIL_FILE))
    assert outputs["with"] == outputs["without"]

    reports = tmp_path / "with" / "reports"
    reference = load_reference(reports)
    assert reference == record_reference(build_summary(first), build_summary(second))
    comparison = compare(reference.first, reference.second, Registry(), reference=reference)
    assert outputs["with"][2] == render_comparison(comparison)
    assert "## Alertes de non-régression" in outputs["with"][2]

    code, plain = command(
        "compare", c2, c1, reports=reports, details=tmp_path, dataset=dataset.directory
    )
    assert code == 0
    assert plain.startswith(
        render_comparison(compare(reference.second, reference.first, Registry()))
    )
    assert "inversez les termes" in plain and "## Alertes" not in plain

    pending = "20261213-1000-n3-CCCC"
    write_summary(
        build_summary(
            synthetic.campaign(
                dataset,
                models=(CLAUDE, LOCAL),
                identity=reference_identity(2),
                verdicts={("Q003", CLAUDE): "to_review"},
            )
        ),
        reports / pending,
    )
    before = (reports / REFERENCE_FILE).read_bytes()
    code, output = command("reference", c1, pending, reports=reports, details=tmp_path)
    assert code == 1 and "relecture en attente (Q003" in output
    assert (reports / REFERENCE_FILE).read_bytes() == before
    code, output = command(
        "compare", c1, "20261214-1000-n3-DDDD", reports=reports, details=tmp_path
    )
    assert code == 1 and "20261214-1000-n3-DDDD" in output


def reference_identity(run: int) -> Identity:
    return synthetic.identity(
        reference_run=run,
        date=f"2026-12-1{run}T10:00:00",
        duration_s=3000.0 + run,
        estimated_cost=Cost("estimated", 4.0 + run / 10),
    )


def test_cost_command_records_the_actual_cost_given_by_the_user(
    dataset: Dataset, tmp_path: Path
) -> None:
    """RP9 (FR-42): `cost <campagne> <montant>` records the actual cost the user read on the
    provider's console in the identity card, « non relevé » until then; nothing else of the summary
    changes, `summary.md` follows. A negative or unreadable amount is refused."""
    reports, details = tmp_path / "reports", tmp_path / "details"
    results = three_answers_of_ac18(dataset)
    write_summary(build_summary(results), reports / CAMPAIGN)
    write_detail(build_detail(results), details / CAMPAIGN)
    detail = (details / CAMPAIGN / DETAIL_FILE).read_bytes()
    before = json.loads((reports / CAMPAIGN / SUMMARY_FILE).read_text(encoding="utf-8"))
    assert before["identity"]["actual_cost"] is None

    for amount in ("-1", "abc", "nan"):
        code, output = command("cost", CAMPAIGN, amount, reports=reports, details=details)
        assert code == 1, amount
    assert json.loads((reports / CAMPAIGN / SUMMARY_FILE).read_text(encoding="utf-8")) == before

    code, output = command("cost", CAMPAIGN, "3.42", reports=reports, details=details)
    assert code == 0 and "3.42 $" in output
    after = json.loads((reports / CAMPAIGN / SUMMARY_FILE).read_text(encoding="utf-8"))
    assert after["identity"]["actual_cost"] == 3.42
    assert after == {**before, "identity": {**before["identity"], "actual_cost": 3.42}}
    markdown = (reports / CAMPAIGN / SUMMARY_MARKDOWN).read_text(encoding="utf-8")
    assert markdown == render_markdown(after) and "- Coût réel : 3.42 $" in markdown
    assert load_summary(reports / CAMPAIGN).identity.actual_cost == 3.42
    assert (details / CAMPAIGN / DETAIL_FILE).read_bytes() == detail

    code, output = command("cost", "20261211-1100-n3-WXYZ", "1", reports=reports, details=details)
    assert code == 1 and "20261211-1100-n3-WXYZ" in output


# --- Spec 007, T001: the « Recherche » field of the identity (AC-25; FR-6, FR-27) -----------------

SENSE_ONLY: dict[str, str | int] = {"channels": "sense", "sense": "cosine"}
HYBRID: dict[str, str | int] = {
    "channels": "sense+words",
    "sense": "cosine-exact",
    "words": "postgres-fts/forge-fts-v1",
    "word_rank": "ts_rank/1",
    "fusion": "rrf",
    "rrf_k": 60,
    "depth": 50,
}


def test_identity_carries_search_settings(dataset: Dataset, tmp_path: Path) -> None:
    """AC-25: the search settings are written in the identity, read back as written, and labelled
    « Recherche » in the Markdown summary."""
    results = synthetic.campaign(dataset, identity=synthetic.identity(search=HYBRID))
    data, markdown = written(build_summary(results), tmp_path)
    assert data["identity"]["search"] == HYBRID
    assert load_summary(tmp_path).identity.search == HYBRID
    assert IDENTITY_LABELS["search"] == "Recherche"
    assert "- Recherche : channels = sense+words, sense = cosine-exact, " in markdown
    assert "rrf_k = 60, depth = 50" in markdown

    incomplete = synthetic.identity(search=None)
    assert incomplete.missing() == ("search",)


def test_comparison_flags_search_settings(dataset: Dataset) -> None:
    """AC-25 (FR-27): a sense-only report against a hybrid one: the search settings are a
    difference of configuration, named in the comparison."""
    a = one_model(dataset, identity={"search": SENSE_ONLY})
    b = one_model(dataset, identity={"search": HYBRID})
    comparison = compare(a, b, Registry())
    assert comparison.identity_differences == (("search", SENSE_ONLY, HYBRID),)
    assert "- search : " in render_comparison(comparison)
    assert compare(a, a, Registry()).identity_differences == ()


def test_rerank_report_records_counts_and_compares_to_hybrid(
    dataset: Dataset, tmp_path: Path
) -> None:
    settings = RerankSettings("fake", "1", 50, 2.0)
    questions = ("Q001", "Q004", "Q005")
    hybrid = synthetic.campaign(
        dataset, models=(), questions=questions, ranks={"Q001": 9, "Q004": 9, "Q005": None}
    )
    reordered = synthetic.campaign(
        dataset, models=(), questions=questions, ranks={"Q001": 1, "Q004": 9, "Q005": None}
    )
    searches = tuple(
        replace(
            search,
            reranking=RerankSearch(
                "timeout" if search.question == "Q004" else "scored",
                old.ranking,
                search.ranking[:8],
                rag=None if search.question == "Q001" else "scored",
            ),
        )
        for search, old in zip(reordered.searches, hybrid.searches, strict=True)
    )
    evaluated = replace(
        reordered, identity=replace(reordered.identity, reranking=settings), searches=searches
    )
    before, after = build_summary(hybrid), build_summary(evaluated)
    data, markdown = written(after, tmp_path)
    assert load_summary(tmp_path) == after
    assert data["identity"]["reranking"]["revision"] == "1"
    assert "- Reclassement :" in markdown
    assert "reranking" not in before.to_json()["identity"]
    assert "reranking" not in before.to_json()
    assert data["reranking"]["Q001"] == {"outcome": "scored", "source": "top_k"}
    assert data["reranking"]["Q004"] == {
        "outcome": "timeout",
        "source": "below_top_k",
        "rag": "scored",
    }
    assert data["reranking"]["Q005"]["source"] == "outside_candidates"
    control = next(
        group for group in after.groups if group.kind == "part" and group.key == "control"
    )
    assert after.metrics(control)["rerank/fallback"] == Rate(1, 2)
    assert after.metrics(control)["rerank/source_outside_candidates"] == Rate(1, 2)
    category = next(group for group in after.groups if group.kind == "category")
    assert after.metrics(category)["rerank/scored"] == 2
    assert after.metrics(category)["rerank/outcome_differs"] == 1  # Q004 only
    assert after.metrics(category)["recall@k/passage"] == Rate(1, 3)
    assert after.metrics(category)["mrr/passage"] == Mean(1.0 + 1 / 9, 3)
    comparison = compare(before, after, Registry())
    assert comparison.identity_differences == (("reranking", None, settings),)
    assert [change.question for change in comparison.gained] == ["Q001"]


def test_legacy_reports_read_as_sense_only() -> None:
    """A summary written before spec 007 (no `search` key) reads as the sense-only search and stays
    complete: the recorded reference and the versioned summaries remain usable as reference and as
    terms of a comparison."""
    summaries = [
        path.parent
        for path in sorted(REPORTS_DIR.glob(f"*/{SUMMARY_FILE}"))
        if "search" not in json.loads(path.read_text(encoding="utf-8"))["identity"]
    ]
    assert summaries, "no summary written before spec 007"
    for directory in summaries:
        summary = load_summary(directory)
        assert summary.identity.search == SENSE_ONLY, directory.name
        assert summary.identity.missing() == (), directory.name
        assert "- Recherche : channels = sense, sense = cosine" in render_markdown(
            summary.to_json()
        )
        data = json.loads((directory / SUMMARY_FILE).read_text(encoding="utf-8"))
        assert "- Recherche : channels = sense, sense = cosine" in render_markdown(data)

    reference = load_reference(REPORTS_DIR)
    for run in (reference.first, reference.second):
        assert run.identity.search == SENSE_ONLY and run.identity.missing() == ()
    later = replace(reference.first, identity=replace(reference.first.identity, search=SENSE_ONLY))
    comparison = compare(reference.first, later, Registry())
    assert comparison.identity_differences == ()


# --- Spec 007, T004: version 3 against the reference (AC-26; FR-26) -------------------------------


def test_version_3_compares_with_reference_on_common_questions() -> None:
    """AC-26: a report of version 3 (published here in memory only) against the recorded reference
    of spec 005: the comparison holds the 60 questions of version 1 that version 3 keeps unchanged;
    the five questions it adds (`Q061` to `Q065`), failed here on purpose, and its exact-word
    witnesses give no non-regression alert, nor a question gained or lost."""
    real = load()
    registry = load_registry()
    assert real.version == 3
    fingerprint = dataset_fingerprint(real, registry)
    if registry.version(real.version) is None:  # only the user publishes it, in the file
        later = published_version(real, fingerprint, "2026-12-18")
        registry = replace(registry, versions=(*registry.versions, later))
    reference = load_reference(REPORTS_DIR)
    first = reference.first
    added = [q.id for q in real.questions if q.id not in {r.question for r in first.rows}]
    assert added == ["Q061", "Q062", "Q063", "Q064", "Q065"]

    identity = replace(
        first.identity, dataset_version=real.version, dataset_fingerprint=fingerprint, level=1
    )
    failed = tuple(
        replace(row, question=question, rule_verdict="wrong", human_verdict=None, rank_passage=None)
        for question in added
        for row in first.rows
        if row.question == "Q009"  # an « exact reference » question of version 1, for its form
    )
    groups = tuple(
        replace(group, questions=(*group.questions, *added)) if group.kind == "global" else group
        for group in first.groups
    )
    b = replace(first, identity=identity, rows=(*first.rows, *failed), groups=groups)
    b = Summary.from_json(json.loads(json.dumps(b.to_json(), ensure_ascii=False)))

    comparison = compare(first, b, registry, reference=reference)
    assert not comparison.same_version and comparison.common is not None
    version_1 = registry.version(1)
    assert version_1 is not None
    assert comparison.common == tuple(q.id for q in version_1.questions)
    assert len(comparison.common) == 60 and not set(added) & set(comparison.common)
    assert comparison.alerts == comparison.gained == comparison.lost == ()
    assert "60 questions communes" in " ".join(comparison.warnings)
    assert ("level", 3, 1) in comparison.identity_differences


# --- Spec 011, T016: two embedding input policies (AC-7) ------------------------------------------


def _ranked(summary: Summary, ranks: dict[str, int | None], **identity: Any) -> Summary:
    rows = tuple(
        replace(row, rank_passage=ranks[row.question]) if row.question in ranks else row
        for row in summary.rows
    )
    return replace(summary, rows=rows, identity=replace(summary.identity, **identity))


def test_policies_compare_ranks_floors_and_expected_gain(tmp_path: Path) -> None:
    """AC-7: the witness (the level-2 report of spec 007, `raw-v1`) against synthetic variants:
    the counts by category, language, part and cross-language direction, the questions gained and
    lost at recall@1, recall@8 and MRR, the three floors at their exact values (51/54, the exact
    MRR displayed 0.844, 8/10) and the expected gain."""
    real = load()
    witness = load_summary(REPORTS_DIR / FLOORS_REPORT)
    assert witness.identity.embedding_input_policy == "raw-v1"  # written before spec 011
    ranks = {row.question: row.rank_passage for row in witness.rows}
    by = {
        category: [q.id for q in real.questions if q.has_answer and q.category == category]
        for category in ("exact_reference", "titles_only", "cross_fr_en", "cross_en_fr")
    }
    context = {"embedding_input_policy": "context-v1", "index_key": "c" * 64}

    same = compare_policies(witness, _ranked(witness, {}, **context), real, witness)
    assert same.floors_met and not same.expected_gain and same.changes == ()
    assert [(f.required, f.measured) for f in same.floors] == [
        ("51/54", "51/54"),
        ("0.844 (valeur exacte de la 007)", "0.844"),
        ("8/10", "8/10"),
    ]
    assert same.witness == ("raw-v1", witness.identity.index_key)
    assert same.variant == ("context-v1", "c" * 64)
    assert same.group("global", "").witness.total == 54
    assert same.group("category", "exact_reference").witness.total == 10
    assert same.group("category", "cross_fr_en").witness.at_8 == 2  # fr → en: 2/5
    assert same.group("category", "cross_en_fr").witness.at_8 == 6  # en → fr: 6/6
    assert same.group("cross", "fr→en + en→fr").witness.at_8 == 8  # 8/11
    assert sum(same.group("language", lang).witness.total for lang in ("fr", "en")) == 54
    assert sum(same.group("part", part).witness.total for part in PARTS) == 54

    # One exact reference leaves the first rank: two floors fall, recall@8 holds.
    first = next(q for q in by["exact_reference"] if ranks[q] == 1)
    worse = compare_policies(witness, _ranked(witness, {first: 2}, **context), real, witness)
    assert [floor.met for floor in worse.floors] == [True, False, False]
    assert worse.changes == (
        PolicyChange(first, "recall@1", 1, 2, False),
        PolicyChange(first, "mrr", 1, 2, False),
    )

    # A title-only question reaches the first rank: the expected gain, the floors kept.
    title = next(q for q in by["titles_only"] if ranks[q] != 1)
    better = compare_policies(witness, _ranked(witness, {title: 1}, **context), real, witness)
    assert better.titles_gain and not better.cross_gain and better.floors_met
    assert {(c.question, c.measure, c.gained) for c in better.changes} >= {
        (title, "recall@1", True),
        (title, "mrr", True),
    }
    # A cross-language question enters the first eight: the other expected gain, 52/54.
    outside = next(
        q
        for q in by["cross_fr_en"]
        if ranks[q] is None or ranks[q] > POLICY_DEPTH  # type: ignore[operator]
    )
    cross = compare_policies(witness, _ranked(witness, {outside: 8}, **context), real, witness)
    assert cross.cross_gain and not cross.titles_gain
    assert cross.floors[0].measured == "52/54"
    assert [c.measure for c in cross.changes if c.question == outside] == ["recall@8", "mrr"]
    text = render_policy_comparison(cross)
    assert "Gain attendu : oui" in text and f"- {outside} recall@8 : gagnée" in text
    assert "| Catégorie cross_fr_en | 5 |" in text

    # Refused: the policies swapped, a reranked term.
    for refused_witness, refused_variant in (
        (_ranked(witness, {}, **context), witness),
        (witness, _ranked(witness, {}, reranking=RerankSettings("fake", "1", 50, 2.0), **context)),
    ):
        with pytest.raises(ReportRefused):
            compare_policies(refused_witness, refused_variant, real, witness)

    # FR-8: the categories and the cross-language questions, apart in each part.
    for category, ids in by.items():
        parts = [g for g in same.groups if g.kind == "category_part" and category in g.key]
        assert sum(g.witness.total for g in parts) == len(ids)
    assert sum(same.group("cross_part", part).witness.total for part in PARTS) == 11
    assert "| Catégorie et partie titles_only, " in text

    # The policy is in the identity of a new summary, and a difference of configuration.
    variant = _ranked(witness, {}, **context)
    data, markdown = written(variant, tmp_path)
    assert data["identity"]["embedding_input_policy"] == "context-v1"
    assert "- Entrée des embeddings : context-v1" in markdown
    assert load_summary(tmp_path).identity.embedding_input_policy == "context-v1"
    assert ("embedding_input_policy", "raw-v1", "context-v1") in identity_differences(
        witness.identity, variant.identity
    )


def test_policies_refuse_what_could_announce_a_false_gain() -> None:
    """Spec 011, T023: a variant identical to the report of 007 shows no gain, whatever happened to
    the witness: a partial report, a question without measure, another model, reader or chunking,
    a witness that lost a rank are refused, each with its reason."""
    real = load()
    floors = load_summary(REPORTS_DIR / FLOORS_REPORT)
    context = {"embedding_input_policy": "context-v1", "index_key": "c" * 64}
    variant = _ranked(floors, {}, **context)
    found = next(
        q.id
        for q in real.questions
        if q.category == "cross_en_fr"
        and any(r.question == q.id and r.rank_passage is not None for r in floors.rows)
    )
    without = replace(floors, rows=tuple(r for r in floors.rows if r.question != found))
    cases: list[tuple[Summary, Summary, str]] = [
        (replace(floors, interruption="interrupted"), variant, "le témoin est partiel"),
        (floors, replace(variant, interruption="interrupted"), "la variante est partiel"),
        (without, variant, "1 question"),
        (_ranked(floors, {found: 9}), variant, f"rangs du rapport 007 pour {found}"),
    ]
    for name, other, label in (
        ("embedding_model", "BAAI/bge-m3@other", "le modèle d'embeddings"),
        ("reader_fingerprint", "0" * 64, "le lecteur"),
        ("chunking", {"chunk_max_tokens": 200, "chunk_overlap_tokens": 50}, "le découpage"),
    ):
        cases.append((floors, _ranked(variant, {}, **{name: other}), f"{label} diffère"))
        cases.append((_ranked(floors, {}, **{name: other}), variant, f"{label} diffère"))
    for witness, compared, reason in cases:
        with pytest.raises(ReportRefused) as refused:
            compare_policies(witness, compared, real, floors)
        assert reason in str(refused.value)


# --- Spec 011, T017: the refresh and the paired search, two separate costs (AC-8) -----------------


def test_refresh_and_paired_search_costs_are_measured_apart(tmp_path: Path) -> None:
    """AC-8: fake readings: the worker's events captured during the refresh only (documents,
    passages), its duration from the injected clock, its peak memory from the free memory read
    before and during it; the paired search times (median and p95 in ms, questions of both
    sides only). The summary keeps both costs apart and reads them back; the comparison of the
    two policies shows them on two lines; a summary written before spec 011 has none."""
    organization, document = uuid.uuid4(), uuid.uuid4()
    memory = iter([6.0, 4.75])  # before the refresh, then on exit (no sample from the thread)
    ticks = iter([100.0, 112.5])

    def refresh() -> None:
        log_event(
            "context_refreshed",
            organization_id=organization,
            document_id=document,
            duration_ms=40,
            chunks=3,
        )
        log_event("context_retried", organization_id=organization, document_id=document)
        log_event(
            "context_refreshed",
            organization_id=organization,
            document_id=document,
            duration_ms=60,
            chunks=4,
            context_omitted=2,
        )

    with captured_platform_logs() as logs:
        log_event("indexed", organization_id=organization, document_id=document, chunks=99)
        cost = measure_refresh(
            refresh,
            records=lambda: logs.records,
            read_memory=lambda: next(memory),
            clock=lambda: next(ticks),
            interval=3600,  # no sample from the thread: the readings are the injected ones
        )
    assert cost == RefreshCost(
        12.5, documents=2, passages=7, peak_memory_gib=1.25, contexts_omitted=2
    )
    assert cost.text() == (
        "12.5 s ; 2 documents ; 7 passages ; 2 contextes omis faute de place ; mémoire prise "
        "pendant la reprise 1.25 Gio, modèle d'embeddings déjà chargé non compris"
    )

    # The median of the searches of a question first: one slow search weighs on neither side.
    witness_times = {"Q001": [0.010, 0.010, 3.0], "Q002": [0.020] * 3, "Q003": [0.030] * 3}
    variant_times = {"Q001": [0.012] * 3, "Q002": [0.022] * 3, "Q003": [0.040] * 3}
    latency = SearchLatency.paired(witness_times | {"Q099": [5.0]}, variant_times)
    assert latency == SearchLatency(3, 20.0, 30.0, 22.0, 40.0, 3)  # Q099 has no pair
    assert SearchLatency.paired(witness_times, {}) is None
    variant_seconds = {"Q001": 0.012, "Q002": 0.022, "Q003": 0.040}

    witness = load_summary(REPORTS_DIR / FLOORS_REPORT)
    assert witness.resources is None  # written before spec 011
    alone = replace(witness, resources=Resources(None, {"Q001": 9.0}))
    variant = replace(
        witness,
        identity=replace(witness.identity, embedding_input_policy="context-v1"),
        resources=Resources(cost, variant_seconds, latency),
    )
    data, markdown = written(variant, tmp_path)
    assert data["resources"]["refresh"] == {
        "duration_s": 12.5,
        "documents": 2,
        "passages": 7,
        "peak_memory_gib": 1.25,
        "contexts_omitted": 2,
    }
    assert load_summary(tmp_path).resources == Resources(cost, variant_seconds, latency)
    assert f"- Reprise de l'index : {cost.text()}" in markdown
    assert f"- Recherche sur les deux index alternés : {latency.text()}" in markdown
    assert "- Recherche : 3 questions ; médiane 22.0 ms, p95 40.0 ms" in markdown

    comparison = compare_policies(alone, variant, load(), witness)
    assert comparison.refresh == cost and comparison.latency == latency
    text = render_policy_comparison(comparison)
    assert "- reprise de l'index : 12.5 s ; 2 documents ; 7 passages" in text
    assert (
        "- recherche appariée : 3 questions appariées, 3 recherches par index ; "
        "témoin médiane 20.0 ms, p95 30.0 ms ; "
        "variante médiane 22.0 ms, p95 40.0 ms"
    ) in text
    # The search times of two campaigns are never compared.
    apart = replace(variant, resources=Resources(cost, variant_seconds))
    unmeasured = compare_policies(alone, apart, load(), witness)
    assert "- recherche appariée : non mesurée" in render_policy_comparison(unmeasured)


# --- Spec 008, T017 and T018: what the steps change, faithfulness, human sample -------------------


def robust_results(dataset: Dataset) -> CampaignResults:
    """Four isolated questions, one recovered by the second search, and two follow-up questions:
    the first right with the steps and refused without, the second (out of rights) invented
    without them; two claims, one the judge rejects."""
    results = synthetic.campaign(dataset, questions=("Q001", "Q002", "Q003", "Q004"))
    first, *others = results.answers
    recovered = replace(first, calls=3, first_outcome="not_found", first_usd=0.004, seconds=9.0)
    done = load_follow_ups()
    room, notice = done[0], next(f for f in done if f.kind == "forbidden")

    def answer(question: str, outcome: Any, text: str, calls: int) -> Any:
        return replace(
            first, question=question, outcome=outcome, displayed_answer=text, calls=calls,
            seconds=float(calls), first_outcome=outcome, provided=(), kept=(),
        )  # fmt: skip

    follow_ups = (
        FollowUpAnswer(room.question, room.kind, True, answer("S01", "answered", "Douze.", 2)),
        FollowUpAnswer(room.question, room.kind, False, answer("S01", "not_found", "", 1)),
        FollowUpAnswer(notice.question, notice.kind, True, answer("S13", "not_found", "", 4)),
        FollowUpAnswer(notice.question, notice.kind, False, answer("S13", "answered", "6", 1)),
    )
    claims = (
        ClaimResult("Q001-1-1", "Q001", CLAUDE, "supported"),
        ClaimResult("Q002-1-1", "Q002", CLAUDE, "not_supported"),
    )
    return replace(
        results,
        answers=(recovered, *(replace(answer, first_usd=0.01) for answer in others)),
        follow_ups=follow_ups,
        follow_ups_fingerprint="f" * 64,
        faithfulness=Faithfulness(CLAUDE, claims, {CLAUDE: 1}),
        claims=tuple(ClaimText(c.id, "AFFIRMATION-SECRETE", ("EXTRAIT-SECRET",)) for c in claims),
    )


def test_steps_are_reported_apart_and_old_summaries_stay_readable(
    dataset: Dataset, tmp_path: Path
) -> None:
    """AC-12, FR-16: exact figures with and without the steps, by model; nothing but ids and
    numbers in the summary; a summary without the section reads and renders as before."""
    results = robust_results(dataset)
    summary = build_summary(results)
    robust = summary.robust
    assert robust is not None

    def figures(part: Any, steps: bool) -> RobustFigures:
        return RobustFigures.of(robust.select(CLAUDE, part, steps))

    with_steps, without = figures("follow_up", True), figures("follow_up", False)
    assert (with_steps.success, without.success) == (Rate(2, 2), Rate(0, 2))
    assert (with_steps.wrongful_refusal, without.wrongful_refusal) == (Rate(0, 1), Rate(1, 1))
    assert (with_steps.invention, without.invention) == (Rate(0, 1), Rate(1, 1))
    assert (with_steps.calls, without.calls) == (3, 1)
    with_steps, without = figures("isolated", True), figures("isolated", False)
    assert (with_steps.recovered, without.recovered) == (1, 0)
    assert with_steps.success.count == without.success.count + 1
    assert with_steps.usd == pytest.approx(0.04)
    assert without.usd == pytest.approx(0.034)  # the first answer alone, for the recovered one

    data, markdown = written(summary, tmp_path / "robust")
    assert load_summary(tmp_path / "robust") == summary
    assert "| 2/2 (100 %) |" in markdown and "### Fidélité des réponses" in markdown
    for private in ("SECRET", "Douze.", "Zénith"):
        assert private not in json.dumps(data, ensure_ascii=False) + markdown
    detail = json.dumps(build_detail(results).to_json(), ensure_ascii=False)
    assert "AFFIRMATION-SECRETE" in detail and "Zénith" in detail

    old, old_markdown = written(build_summary(synthetic.campaign(dataset)), tmp_path / "old")
    assert "robust" not in old and "n'est pas mesurée (spec 008)" in old_markdown
    assert "Étapes de l'agent" not in old_markdown


def test_compare_keeps_to_the_follow_ups_both_reports_asked(dataset: Dataset) -> None:
    results = robust_results(dataset)
    a = build_summary(replace(results, follow_ups=results.follow_ups[:3]))
    lost = replace(
        results.follow_ups[0], answer=replace(results.follow_ups[0].answer, outcome="not_found")
    )
    b = build_summary(replace(results, follow_ups=(lost,)))
    text = render_comparison(compare(a, b, Registry()))
    assert "1 communes : 1 réussies dans A, 0 dans B." in text
    assert f"- S01 ({CLAUDE}) : perdue" in text
    changed = build_summary(replace(results, follow_ups_fingerprint="e" * 64))
    assert "modifiées entre les deux rapports" in render_comparison(compare(a, changed, Registry()))
    before = build_summary(replace(results, follow_ups=(), follow_ups_fingerprint=None))
    assert "absentes d'un des deux rapports" in render_comparison(compare(before, a, Registry()))


def test_user_reads_claims_without_the_verdict_of_the_judge(
    dataset: Dataset, tmp_path: Path
) -> None:
    """AC-13, FR-15: `claims` shows the texts from the local detail and hides what the judge said;
    `review-claim` records the user's verdict once, next to the judge's."""
    results = robust_results(dataset)
    reports, details = tmp_path / "reports", tmp_path / "details"
    write_summary(build_summary(results), reports / "c1")
    write_detail(build_detail(results), details / "c1")

    def command(*words: str) -> tuple[int, str]:
        lines: list[str] = []
        code = main(
            list(words), out=lines.append, today=TODAY, reports_dir=reports, details_dir=details
        )
        return code, "\n".join(lines)

    code, shown = command("claims", "c1")
    assert code == 0 and shown.count("AFFIRMATION-SECRETE") == 2 and "EXTRAIT-SECRET" in shown
    assert "supported" not in shown and "soutenue" not in shown

    assert command("review-claim", "c1", "Q001-1-1", "juste")[0] == 0
    assert command("review-claim", "c1", "Q002-1-1", "juste")[0] == 0
    code, again = command("review-claim", "c1", "Q001-1-1", "faux")
    assert code == 1 and "déjà relue" in again
    robust = load_summary(reports / "c1").robust
    assert robust is not None and robust.faithfulness is not None
    assert robust.faithfulness.agreement("supported") == Rate(1, 1)
    assert robust.faithfulness.agreement("not_supported") == Rate(0, 1)
    assert "SECRET" not in (reports / "c1" / "summary.json").read_text(encoding="utf-8")
    assert command("claims", "c1")[1].startswith("0 affirmation(s)")
