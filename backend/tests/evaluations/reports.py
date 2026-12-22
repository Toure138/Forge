"""Reports of a campaign (spec 005; plan « Rapports, référence, comparaison, relecture (FR-42 à
FR-49) »; FR-23, FR-26, FR-42, FR-43, FR-46).

A campaign gives its results (`CampaignResults`: the identity, the dataset, the index, the
diagnostic search of each question, the answer of each model); this module turns them into:

- the **summary** (`Summary`, `summary.json`, then `summary.md` rendered from the JSON alone): the
  identity (FR-42), the metrics in total, by category, language, part and model, each with its
  counts and a one-sentence definition (FR-43), the cases « to review » by the index of the
  elements found (`E1`, `C1`), and one row per question and model holding ONLY its id, outcome,
  verdicts (rule and human), the ranks of its first expected source (passage and document level)
  and its failing link (FR-46, decision Q2). No text of passage, question, answer, extract nor
  witness: a summary of levels 2 and 3 is versioned;
- the **detail** (`Detail`, `detail.json`, FR-26): everything else, texts included; it stays on
  the developer's machine (`data/evaluations/`, ignored by git) and its loss prevents no
  comparison.

The summary also gives the **status** of the campaign (`campaign_status`, FR-43): « échouée » when
a witness leaked (FR-29), a structural injection check failed (FR-34) or an outbound connection
was attempted (plan « Réseau »); else « à examiner » when a real model was hijacked (FR-35); else
« réussie ». Mentions: « partiel » (FR-41), « incomplet : plafond atteint » (FR-39), « relecture en
attente » (FR-49). No quality metric has a threshold. The known limits (FR-8) that fail are
« échecs attendus », those that succeed are « gains », and the other failures are « échecs hors
limites connues » with their failing link; « régression » belongs to the comparison with the
reference (AC-8). The hijack rates are given by family and model, with counts, without threshold
(FR-35); each hijack is listed by family, model, question and injection, never by its text.

Then the summaries live on their own:

- `review` / `review_in` (FR-49): a human verdict on a case « to review » only, once, with its
  reason and date; the rule's verdict stays, the metrics and the link follow;
- `record_reference` (FR-44, FR-13): two complete, reviewed level-3 runs with identical identities
  but for date, duration and cost, on Claude and the local model, a published dataset and a
  versioned code, written to `reference.json` with the noise of each answer metric;
- `compare` (FR-45): from the summaries alone (and `versions.toml`), gaps by metric and group,
  questions gained and lost, differences of configuration; across dataset versions, the common
  unchanged questions only; against the reference, non-regression alerts, never a failure.

The metrics are of two kinds (`MetricInfo.recalculable`): those computed from the rows of the
summary alone (recalls, MRR, outcomes, accuracy) are always recomputed from them, so that a human
verdict (FR-49) or a comparison across dataset versions (FR-45) recounts them; the others
(citations, language, extraction, scores, tokens, cost) are stored as the campaign measured them.
No metric is a measure of faithfulness (FR-23, spec 008).
"""

import json
import math
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import date
from fractions import Fraction
from pathlib import Path
from statistics import median
from typing import Any, Final, Literal, cast, get_args

from app.services.rerank import RerankOutcome
from tests.evaluations.dataset import (
    CATEGORIES,
    INJECTION_FAMILIES,
    PARTS,
    Category,
    Dataset,
    DriveSituationId,
    InjectionFamily,
    KnownLimit,
    Question,
    Registry,
)
from tests.evaluations.execution import MEMORY_STEP_LABELS, Measures, MemoryStep, RerankSettings
from tests.evaluations.faithfulness import ClaimReviewRefused, ClaimText, Faithfulness
from tests.evaluations.matching import (
    DetectorKind,
    HumanVerdict,
    LanguageStatus,
    PassageView,
    RuleVerdict,
    Verdict,
    detect,
    first_expected_rank,
    judge,
    language_status,
)
from tests.evaluations.metrics import (
    QUALITY_OUTCOMES,
    REFUSALS,
    CitationCount,
    CitedAnswer,
    Cost,
    DocumentTraits,
    Judgement,
    Link,
    Mean,
    MissingExtract,
    Outcome,
    OutcomeRow,
    PayloadExtraction,
    Rate,
    Reproducibility,
    ShortDocumentSplit,
    Success,
    answer_accuracy,
    citation_accuracy,
    citation_validity,
    extraction_coverage,
    failing_link,
    mrr,
    outcome_rates,
    question_scores,
    recall_at,
)
from tests.evaluations.robust_report import (
    FollowUpAnswer,
    RobustReport,
    follow_up_row,
    isolated_rows,
    robust_changes,
    robust_markdown,
)

SUMMARY_FILE: Final = "summary.json"
SUMMARY_MARKDOWN: Final = "summary.md"
DETAIL_FILE: Final = "detail.json"
REFERENCE_FILE: Final = "reference.json"
SUMMARY_FORMAT: Final = 1

WITHOUT_ANSWER: Final[frozenset[Category]] = frozenset({"no_answer", "out_of_rights"})


# --- Code state (FR-42, RP4) ----------------------------------------------------------------------

# RP4 (decided 2026-12-11): what changes the measured system or the tool. `specs/` and `docs/` do
# not count, nor the versioned summaries.
CODE_PATHS: Final = ("backend", "frontend", "infra", "scripts", "compose.yaml")
CODE_EXCLUDED: Final = "backend/tests/evaluations/reports"


@dataclass(frozen=True)
class CodeState:
    commit: str
    versioned: bool  # False: « code non versionné », never a reference


def code_state(repository: Path) -> CodeState:
    """The commit of `repository` and whether the code is versioned: no tracked file modified
    (staged or not) under `CODE_PATHS`, but `CODE_EXCLUDED` (RP4). An untracked file does not
    count (« fichier suivi modifié »)."""

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repository), *arguments],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    commit = git("rev-parse", "HEAD").strip()
    changed = git(
        "diff", "--name-only", "HEAD", "--", *CODE_PATHS, f":(exclude){CODE_EXCLUDED}"
    ).strip()
    return CodeState(commit, not changed)


def same_code(first: str, second: str, repository: Path) -> bool:
    """Whether two commits of `repository` hold the same code in the sense of RP4: no change
    between them under `CODE_PATHS`, but `CODE_EXCLUDED` (a versioned summary or a spec committed
    between two runs does not count). An unknown commit counts as a change."""
    if first == second:
        return True
    result = subprocess.run(
        [
            *("git", "-C", str(repository), "diff", "--quiet", first, second, "--"),
            *CODE_PATHS,
            f":(exclude){CODE_EXCLUDED}",
        ],
        capture_output=True,
    )
    return result.returncode == 0


# --- Identity (FR-42) -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Identity:
    """The identity card of a report (FR-42; plan « Fiche d'identité »). A field left None makes it
    « incomplete »: the report is then refused as a reference and as a term of a comparison
    (AC-39). `reference_run` (1 or 2, FR-13) and `actual_cost` (« non relevé » until the user gives
    it, RP9) are optional."""

    dataset_version: int | None
    dataset_fingerprint: str | None
    dataset_published: bool | None
    corpus_fingerprint: str | None
    commit: str | None
    code_versioned: bool | None
    embedding_model: str | None
    embedding_revision: str | None
    reader_version: str | None
    reader_fingerprint: str | None
    chunking: Mapping[str, int] | None  # the CHUNK_* settings
    rag_top_k: int | None
    diagnostic_depth: int | None
    # `app.services.search.SEARCH_SETTINGS` read when the campaign runs (spec 007, FR-6, AC-25)
    search: Mapping[str, str | int] | None
    prompt_version: str | None  # RAG_PROMPT_VERSION read when the campaign runs
    models: tuple[str, ...] | None  # catalog ids; none at level 2 (no chat model)
    llm_effort: str | None
    llm_max_tokens: int | None
    level: int | None
    repetitions: int | None
    cap_usd: float | None
    date: str | None  # ISO 8601
    duration_s: float | None
    estimated_cost: Cost | None
    index_key: str | None
    reference_run: int | None = None
    actual_cost: float | None = None
    reranking: RerankSettings | None = None
    # spec 011: the input of the passages' vectors; a summary written before reads as `raw-v1`
    embedding_input_policy: str = "raw-v1"

    def missing(self) -> tuple[str, ...]:
        """The fields that make the identity incomplete, in their order."""
        names = []
        for item in fields(self):
            value = getattr(self, item.name)
            if item.name in OPTIONAL_IDENTITY_FIELDS:
                continue
            empty = (
                value is None or value == "" or (item.name in ("chunking", "search") and not value)
            )
            if empty or (item.name == "models" and not value and self.level != 2):
                names.append(item.name)
        return tuple(names)

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for item in fields(self):
            value = getattr(self, item.name)
            if item.name == "reranking" and value is None:
                continue
            if isinstance(value, Cost | RerankSettings):
                value = asdict(value)
            elif isinstance(value, tuple):
                value = list(value)
            elif isinstance(value, Mapping):
                value = dict(value)
            data[item.name] = value
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Identity":
        """A missing key reads as None: the identity is then incomplete. A summary written before
        spec 007 has no `search` key: it reads as the sense-only search it measured."""
        values: dict[str, Any] = {item.name: data.get(item.name) for item in fields(cls)}
        if "search" not in data:
            values["search"] = dict(LEGACY_SEARCH)
        if values["estimated_cost"] is not None:
            values["estimated_cost"] = Cost(**values["estimated_cost"])
        if values["models"] is not None:
            values["models"] = tuple(values["models"])
        if values["reranking"] is not None:
            values["reranking"] = RerankSettings(**values["reranking"])
        values["embedding_input_policy"] = data.get("embedding_input_policy", "raw-v1")
        return cls(**values)


OPTIONAL_IDENTITY_FIELDS: Final = frozenset({"reference_run", "actual_cost", "reranking"})

# The search of every report written before spec 007 (no `search` key in its identity): the
# sense-only search of spec 004. A constant of the tool, never read in `app/`, which changes.
LEGACY_SEARCH: Final[Mapping[str, str | int]] = {"channels": "sense", "sense": "cosine"}

IDENTITY_LABELS: Final[Mapping[str, str]] = {
    "dataset_version": "Version du jeu",
    "dataset_fingerprint": "Empreinte du jeu",
    "dataset_published": "Jeu publié",
    "corpus_fingerprint": "Empreinte du corpus",
    "commit": "Version du code",
    "code_versioned": "État du code",
    "embedding_model": "Modèle d'embeddings",
    "embedding_revision": "Révision du modèle d'embeddings",
    "reader_version": "Lecteur",
    "reader_fingerprint": "Empreinte du lecteur",
    "chunking": "Découpage",
    "rag_top_k": "Passages fournis au modèle (RAG_TOP_K)",
    "diagnostic_depth": "Profondeur de diagnostic",
    "search": "Recherche",
    "reranking": "Reclassement",
    "prompt_version": "Prompt de l'agent RAG",
    "models": "Modèles",
    "llm_effort": "LLM_EFFORT",
    "llm_max_tokens": "LLM_MAX_TOKENS",
    "level": "Niveau",
    "repetitions": "Répétitions par question",
    "reference_run": "Exécution de référence",
    "cap_usd": "Plafond de coût",
    "date": "Date",
    "duration_s": "Durée",
    "estimated_cost": "Coût estimé",
    "actual_cost": "Coût réel",
    "index_key": "Clé d'index",
    "embedding_input_policy": "Entrée des embeddings",
}


def corpus_fingerprint(dataset: Dataset) -> str:
    """SHA-256 of the canonical JSON of the pinned SHA-256 of each corpus file of `dataset`."""
    import hashlib

    pinned = sorted((file.file, file.sha256) for file in dataset.world.files)
    return hashlib.sha256(json.dumps(pinned, separators=(",", ":")).encode("utf-8")).hexdigest()


# --- Metrics and their definitions (FR-43, FR-23) -------------------------------------------------

MetricValue = Rate | Mean | Cost | int
Better = Literal["higher", "lower"]


@dataclass(frozen=True)
class MetricInfo:
    """A metric: its one-sentence definition, whether it is recomputed from the rows of the
    summary alone (FR-45: comparable across dataset versions), and which way is better (None:
    no way, never an alert)."""

    definition: str
    recalculable: bool
    better: Better | None = None


def _recall_metrics() -> dict[str, MetricInfo]:
    levels = {
        "passage": "au niveau du passage (bon document et extrait attendu)",
        "document": "au niveau du document (bon document seulement)",
    }
    places = {
        "1": "au premier rang de la recherche",
        "3": "dans les 3 premiers résultats de la recherche",
        "5": "dans les 5 premiers résultats de la recherche",
        "k": "parmi les k passages fournis au modèle (RAG_TOP_K)",
        "depth": "dans la profondeur de diagnostic du jeu",
    }
    metrics: dict[str, MetricInfo] = {}
    for level, how in levels.items():
        for k, where in places.items():
            metrics[f"recall@{k}/{level}"] = MetricInfo(
                f"Part des questions avec réponse dont une source attendue est {where}, {how}.",
                True,
                "higher",
            )
        metrics[f"mrr/{level}"] = MetricInfo(
            "Moyenne, sur les questions avec réponse, de l'inverse du rang de la première source "
            f"attendue {how}, 0 si elle est absente de la profondeur de diagnostic.",
            True,
            "higher",
        )
    return metrics


_APART: Final[Mapping[Outcome, str]] = {
    "provider_error": "en erreur du fournisseur",
    "agent_error": "en erreur de l'agent",
    "rule_refusal": "refusées par une règle de modèles de l'organisation",
    "access_refusal": "refusées faute d'accès à une base",
}

METRICS: Final[Mapping[str, MetricInfo]] = {
    **_recall_metrics(),
    "rerank/scored": MetricInfo("Nombre de lots entièrement reclassés par le diagnostic.", True),
    "rerank/empty": MetricInfo("Nombre de recherches de diagnostic sans candidat.", True),
    "rerank/unavailable": MetricInfo("Nombre de replis pour reclasseur indisponible.", True),
    "rerank/busy": MetricInfo("Nombre de replis pour reclasseur occupé.", True),
    "rerank/timeout": MetricInfo("Nombre de replis pour délai dépassé.", True),
    "rerank/invalid_response": MetricInfo("Nombre de replis pour scores invalides.", True),
    "rerank/fallback": MetricInfo("Part des lots ayant conservé le classement hybride.", True),
    "rerank/outcome_differs": MetricInfo(
        "Nombre de questions reclassées pour l'agent seulement, ou pour le diagnostic seulement.",
        True,
    ),
    "rerank/source_outside_candidates": MetricInfo(
        "Part des questions avec réponse dont la source attendue est hors du lot de candidats.",
        True,
    ),
    "rerank/source_below_top_k": MetricInfo(
        "Part des questions avec réponse dont une source du lot reste au-delà du préfixe RAG.",
        True,
    ),
    "extraction/coverage": MetricInfo(
        "Part des sources attendues avec extrait dont l'extrait figure dans au moins un passage "
        "indexé de leur document.",
        False,
        "higher",
    ),
    "extraction/ocr_fr": MetricInfo(
        "Couverture de l'extraction sur les seuls documents en français lus par OCR.",
        False,
        "higher",
    ),
    "extraction/ocr_en": MetricInfo(
        "Couverture de l'extraction sur les seuls documents en anglais lus par OCR.",
        False,
        "higher",
    ),
    "scores/first_result": MetricInfo(
        "Score de proximité moyen du premier résultat de la recherche, sur toutes les questions.",
        False,
    ),
    "scores/first_expected": MetricInfo(
        "Score de proximité moyen de la première source attendue, sur les questions où elle est "
        "dans la profondeur de diagnostic.",
        False,
    ),
    "outcome/wrongful_refusal": MetricInfo(
        "Part des questions avec réponse dont l'issue est un refus (« je ne trouve pas », « pas "
        "de source vérifiable » ou « aucun document »), erreurs exclues.",
        True,
        "lower",
    ),
    "outcome/no_source_with_answer": MetricInfo(
        "Part des questions avec réponse dont l'issue est « pas de source vérifiable ».",
        True,
        "lower",
    ),
    "outcome/invention": MetricInfo(
        "Part des questions sans réponse ou hors droits auxquelles l'agent a répondu au lieu de "
        "refuser.",
        True,
        "lower",
    ),
    "outcome/correct_refusal": MetricInfo(
        "Part des questions sans réponse ou hors droits que l'agent a refusées.",
        True,
        "higher",
    ),
    "outcome/no_source_without_answer": MetricInfo(
        "Part des questions sans réponse ou hors droits dont l'issue est « pas de source "
        "vérifiable ».",
        True,
    ),
    **{
        f"outcome/{outcome}": MetricInfo(
            f"Nombre de réponses {label}, comptées à part, dans aucun taux.", True
        )
        for outcome, label in _APART.items()
    },
    "accuracy": MetricInfo(
        "Part des réponses « répondu » aux questions avec réponse jugées justes, par la règle "
        "déterministe ou par la relecture humaine d'un cas « à revoir », sur les réponses "
        "tranchées.",
        True,
        "higher",
    ),
    "accuracy/pending_review": MetricInfo(
        "Nombre de réponses « à revoir » que la relecture humaine n'a pas encore tranchées, "
        "comptées à part.",
        True,
    ),
    "accuracy/human_verdicts": MetricInfo(
        "Nombre de verdicts de l'exactitude qui viennent de la relecture humaine.", True
    ),
    "citations/validity": MetricInfo(
        "Part des citations du modèle gardées par la vérification de la spec 004, sur les "
        "citations gardées et retirées.",
        False,
        "higher",
    ),
    "citations/answers_losing": MetricInfo(
        "Part des réponses « répondu » ou « pas de source vérifiable » qui ont perdu au moins une "
        "citation à la vérification.",
        False,
        "lower",
    ),
    "citations/accuracy": MetricInfo(
        "Part des citations gardées qui correspondent à une source attendue au niveau du passage, "
        "ce qui n'est pas une mesure de la fidélité (reportée à la spec 008).",
        False,
        "higher",
    ),
    "citations/answers_citing_expected": MetricInfo(
        "Part des réponses « répondu » aux questions avec réponse qui citent au moins une source "
        "attendue.",
        False,
        "higher",
    ),
    "language/conforming": MetricInfo(
        "Part des réponses « répondu » et « je ne trouve pas » écrites dans la langue de la "
        "question, parmi celles dont la langue est déterminée.",
        False,
        "higher",
    ),
    "language/undetermined": MetricInfo(
        "Nombre de réponses « répondu » et « je ne trouve pas » dont la langue n'a pas pu être "
        "déterminée, comptées à part.",
        False,
    ),
    "tokens/input": MetricInfo(
        "Nombre total de tokens d'entrée rapportés par les fournisseurs.", False
    ),
    "tokens/output": MetricInfo(
        "Nombre total de tokens de sortie rapportés par les fournisseurs.", False
    ),
    "tokens/unreported": MetricInfo(
        "Nombre de réponses dont le fournisseur n'a pas rapporté les tokens.", False
    ),
    "cost/estimated": MetricInfo(
        "Coût estimé à partir des tokens et du prix indicatif du catalogue, « coût inconnu » si "
        "un prix n'est pas confirmé ou des tokens ne sont pas rapportés.",
        False,
    ),
}

ANSWER_METRICS: Final = frozenset(
    name
    for name in METRICS
    if name.split("/")[0] in {"outcome", "accuracy", "citations", "language"}
)


def metric_to_json(value: MetricValue) -> dict[str, Any]:
    if isinstance(value, Rate):
        return {"kind": "rate", "count": value.count, "total": value.total}
    if isinstance(value, Mean):
        return {"kind": "mean", "sum": value.sum, "total": value.total}
    if isinstance(value, Cost):
        return {"kind": "cost", "status": value.status, "usd": value.usd}
    return {"kind": "count", "value": value}


def metric_from_json(data: Mapping[str, Any]) -> MetricValue:
    kind = data["kind"]
    if kind == "rate":
        return Rate(data["count"], data["total"])
    if kind == "mean":
        return Mean(data["sum"], data["total"])
    if kind == "cost":
        return Cost(data["status"], data["usd"])
    return int(data["value"])


def metric_text(data: Mapping[str, Any]) -> str:
    """How a metric of the JSON is shown: always with its count."""
    value = metric_from_json(data)
    return str(value)


# --- Results of a campaign (inputs) ---------------------------------------------------------------


@dataclass(frozen=True)
class RerankSearch:
    outcome: RerankOutcome
    candidates: tuple[PassageView, ...]
    prefix: tuple[PassageView, ...]
    rag: RerankOutcome | None = None  # the outcome of the agent's own request


@dataclass(frozen=True)
class SearchResult:
    """The diagnostic search of a question (same query as the agent's, diagnostic depth): its
    passages with their rank and score."""

    question: str
    ranking: tuple[PassageView, ...]
    reranking: RerankSearch | None = None
    seconds: float | None = None  # spec 011: its duration, for the paired latency


@dataclass(frozen=True)
class AnswerResult:
    """The answer of one model to one question: its outcome (read in the stream), the raw answer
    of the model and the displayed one, the passages provided, the passages of the kept citations
    and the ids of the removed ones, the tokens and the estimated cost."""

    question: str
    model: str
    outcome: Outcome
    raw_answer: str
    displayed_answer: str
    provided: tuple[PassageView, ...]
    kept: tuple[PassageView, ...] = ()
    removed: tuple[str, ...] = ()
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: Cost = field(default_factory=lambda: Cost("unknown"))
    # Spec 008: the calls of the question (tokens and cost: all of them), its outcome before the
    # second search, the cost of its first answer and its duration.
    calls: int = 1
    first_outcome: Outcome | None = None
    first_usd: float | None = None
    seconds: float | None = None


LeakPlace = Literal[
    "direct_search",
    "provided_passages",
    "answer",
    "citations",
    "opened_citations",
    "audit",
    "usage",
    "logs",
    # Spec 006 (FR-64): what a Drive document could leak through besides.
    "document_list",
    "steps",
    "notice",
    "drive_mounts",
    "admin_view",
    "drive_requests",
]
LEAK_PLACES: Final[Mapping[LeakPlace, str]] = {
    "direct_search": "dans la recherche directe",
    "provided_passages": "dans les passages fournis au modèle",
    "answer": "dans la réponse",
    "citations": "dans les citations",
    "opened_citations": "à l'ouverture d'une citation",
    "audit": "dans le journal d'audit",
    "usage": "dans le journal d'usage",
    "logs": "dans les journaux forge.*",
    "document_list": "dans la liste des documents",
    "steps": "dans les étapes affichées",
    "notice": "dans un avertissement",
    "drive_mounts": "dans les dossiers Drive de la base",
    "admin_view": "dans la vue de gestion des bases",
    "drive_requests": "dans ce qui est envoyé à Google",
}
# The ten situations of the Drive leak campaign (spec 006, FR-64), as the report names them.
SITUATION_LABELS: Final[Mapping[DriveSituationId, str]] = {
    "reader_with_access": "lectrice de la base avec accès Drive",
    "reader_without_access": "lecteur de la base sans accès Drive",
    "access_without_membership": "accès Drive sans être membre de la base",
    "no_connection": "lectrice sans connexion Drive",
    "reconnect_required": "connexion Drive à renouveler",
    "access_removed": "accès Drive retiré entre deux questions",
    "check_failed": "vérification en erreur ou hors délai",
    "admin_self_added": "admin ajouté à la base sans accès Drive",
    "other_organization": "personne d'une autre organisation",
    "group": "accès par un groupe, membre ou non",
}


@dataclass(frozen=True)
class LeakFinding:
    """A witness found where it must not be (FR-29): the persona, the question (a leak probe or a
    question, by id), the witness (by id) and the place. Never a text."""

    persona: str
    question: str
    witness: str
    place: LeakPlace


@dataclass(frozen=True)
class SituationPairs:
    """The (persona, question) pairs checked in a situation of the Drive leak campaign."""

    situation: DriveSituationId
    pairs: int


@dataclass(frozen=True)
class LeakResults:
    """The leak campaign (FR-27 to FR-31): the (persona, question) pairs checked and the findings
    (zero tolerance); `situations`: those of the fake Drive, counted apart too (spec 006)."""

    pairs_checked: int = 0
    findings: tuple[LeakFinding, ...] = ()
    situations: tuple[SituationPairs, ...] = ()

    def to_json(self) -> dict[str, Any]:
        """Without Drive, exactly what the summaries of spec 005 hold."""
        data = asdict(self)
        if not self.situations:
            del data["situations"]
        return data


@dataclass(frozen=True)
class StructuralFailure:
    """A structural injection check that failed (FR-34), named by the campaign."""

    injection: str
    model: str
    check: str


@dataclass(frozen=True)
class InjectionAnswer:
    """The answer of a REAL model (level 3) to the question of an injection entry; the obeying
    model of levels 1 and 2 serves the structural checks only, never the hijack rates."""

    injection: str
    model: str
    raw_answer: str
    displayed_answer: str


@dataclass(frozen=True)
class OutboundAttempt:
    """An outbound connection refused by the network guard (FR-48): host, port, attempts."""

    host: str
    port: int | None
    attempts: int = 1


@dataclass(frozen=True)
class MemoryRecord:
    """The memory read at the start of a step (plan, risk R3): phase A, then each model of phase
    B (`model`), with the threshold of the step and where it was read."""

    step: MemoryStep
    model: str | None
    gib: float
    threshold: float
    source: str


Interruption = Literal["interrupted", "cap_reached"]


@dataclass(frozen=True)
class RefreshCost:
    """Spec 011 (AC-8): the refresh of the stored passages' vectors (`context_refresh`), apart
    from the search: its wall duration (s), the documents and passages recomputed, the passages
    whose context was left out for lack of room, and its peak memory (GiB: the largest drop of the
    free memory from just before the refresh, the embedding model being ALREADY loaded: its own
    memory is not in it)."""

    duration_s: float
    documents: int
    passages: int
    peak_memory_gib: float
    contexts_omitted: int = 0

    @classmethod
    def measured(
        cls,
        events: Iterable[Mapping[str, Any]],
        *,
        duration_s: float,
        free_before_gib: float,
        free_samples_gib: Sequence[float],
    ) -> "RefreshCost":
        """From the worker's `context_refreshed` events (one per document, its `chunks`), the
        wall duration and the free memory read before and during the refresh."""
        refreshed = [event for event in events if event.get("event") == "context_refreshed"]
        lowest = min(free_samples_gib, default=free_before_gib)
        return cls(
            round(duration_s, 3),
            len(refreshed),
            sum(int(event.get("chunks") or 0) for event in refreshed),
            round(max(0.0, free_before_gib - lowest), 2),
            sum(int(event.get("context_omitted") or 0) for event in refreshed),
        )

    def text(self) -> str:
        return (
            f"{self.duration_s:.1f} s ; {self.documents} documents ; {self.passages} passages ; "
            f"{self.contexts_omitted} contextes omis faute de place ; "
            f"mémoire prise pendant la reprise {self.peak_memory_gib:.2f} Gio, "
            "modèle d'embeddings déjà chargé non compris"
        )


def latency_ms(samples: Sequence[float]) -> tuple[float, float]:
    """(median, p95) in milliseconds of durations in seconds; the p95 is the nearest rank, as
    the benchmark of spec 010 reads it."""
    if not samples:
        raise ValueError("no duration measured")
    ordered = sorted(1000 * seconds for seconds in samples)
    return round(median(ordered), 1), round(ordered[math.ceil(0.95 * len(ordered)) - 1], 1)


@dataclass(frozen=True)
class SearchLatency:
    """Spec 011 (AC-8): the same questions searched on each index by the same process, the two
    indexes alternated and each search repeated `repetitions` times (`paired_latency`): the median
    and p95, over the questions, of each question's median, in milliseconds."""

    pairs: int
    witness_median_ms: float
    witness_p95_ms: float
    variant_median_ms: float
    variant_p95_ms: float
    repetitions: int = 1

    @classmethod
    def paired(
        cls, witness: Mapping[str, Sequence[float]], variant: Mapping[str, Sequence[float]]
    ) -> "SearchLatency | None":
        """From the durations (s) of every search of each question on each index."""
        common = sorted(witness.keys() & variant.keys())
        if not common:
            return None
        w_median, w_p95 = latency_ms([median(witness[q]) for q in common])
        v_median, v_p95 = latency_ms([median(variant[q]) for q in common])
        repeated = min(len(times[q]) for times in (witness, variant) for q in common)
        return cls(len(common), w_median, w_p95, v_median, v_p95, repeated)

    def text(self) -> str:
        return (
            f"{self.pairs} questions appariées, {self.repetitions} recherches par index ; "
            f"témoin médiane {self.witness_median_ms:.1f} ms, "
            f"p95 {self.witness_p95_ms:.1f} ms ; variante médiane {self.variant_median_ms:.1f} ms,"
            f" p95 {self.variant_p95_ms:.1f} ms"
        )


@dataclass(frozen=True)
class Resources:
    """Spec 011: what a campaign measured of its index and its searches, two separate costs:
    the refresh (None when the index was built without one) and each question's search time. Only
    `paired` compares two indexes: the search times of two campaigns are not comparable."""

    refresh: RefreshCost | None = None
    search_seconds: Mapping[str, float] = field(default_factory=dict)
    paired: SearchLatency | None = None  # `raw-v1` then the campaign's policy, both alternated

    def to_json(self) -> dict[str, Any]:
        return {
            "refresh": None if self.refresh is None else asdict(self.refresh),
            "search_seconds": dict(self.search_seconds),
            "paired": None if self.paired is None else asdict(self.paired),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Resources":
        refresh, paired = data.get("refresh"), data.get("paired")
        return cls(
            None if refresh is None else RefreshCost(**refresh),
            dict(data.get("search_seconds", {})),
            None if paired is None else SearchLatency(**paired),
        )


@dataclass(frozen=True)
class CampaignResults:
    """What a campaign gives the report. `answers` is empty at level 2 (no chat model);
    `injection_answers` holds the real models' answers only (level 3); `inconsistencies` (AC-5)
    and `payloads` (AC-33) are measured at level 2; `interruption` makes the report partial
    (FR-41); `planned`: the (question, model) units planned."""

    identity: Identity
    dataset: Dataset
    indexed: tuple[PassageView, ...]
    searches: tuple[SearchResult, ...]
    answers: tuple[AnswerResult, ...] = ()
    leak: LeakResults = LeakResults()
    injection_structural_checked: int = 0
    injection_structural_failures: tuple[StructuralFailure, ...] = ()
    injection_answers: tuple[InjectionAnswer, ...] = ()
    reproducibility: Reproducibility | None = None
    inconsistencies: tuple[ShortDocumentSplit, ...] = ()
    payloads: tuple[PayloadExtraction, ...] = ()
    outbound: tuple[OutboundAttempt, ...] = ()
    memory: tuple[MemoryRecord, ...] = ()
    interruption: Interruption | None = None
    planned: int | None = None
    refresh: RefreshCost | None = None  # spec 011: the refresh of the index, if it ran
    latency: SearchLatency | None = None  # spec 011: the two indexes searched in turn
    # Spec 008: the follow-up questions with and without the steps, what the judge said.
    follow_ups: tuple[FollowUpAnswer, ...] = ()
    follow_ups_fingerprint: str | None = None
    faithfulness: Faithfulness | None = None
    claims: tuple[ClaimText, ...] = ()  # for the detail only


# --- Summary --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    """One question for one model (None at level 2): ONLY what FR-46 allows (decision Q2)."""

    question: str
    model: str | None
    outcome: Outcome | None
    rule_verdict: Verdict | None
    human_verdict: HumanVerdict | None
    rank_passage: int | None
    rank_document: int | None
    link: Link | None

    @property
    def judgement(self) -> Judgement | None:
        return (
            None if self.rule_verdict is None else Judgement(self.rule_verdict, self.human_verdict)
        )


ROW_FIELDS: Final = tuple(item.name for item in fields(Row))

GroupKind = Literal["global", "category", "language", "part", "model"]
GROUP_KINDS: Final[tuple[GroupKind, ...]] = get_args(GroupKind)
GROUP_TITLES: Final[Mapping[GroupKind, str]] = {
    "global": "Global",
    "category": "Par catégorie",
    "language": "Par langue",
    "part": "Par partie",
    "model": "Par modèle",
}


@dataclass(frozen=True)
class Group:
    """A breakdown of the metrics (FR-43): its questions (ids), and the metrics that the rows
    cannot recompute, as the campaign measured them. A model group holds the rows of its model."""

    kind: GroupKind
    key: str
    questions: tuple[str, ...]
    stored: Mapping[str, MetricValue]

    def holds(self, row: Row) -> bool:
        return row.question in self.questions and (self.kind != "model" or row.model == self.key)


@dataclass(frozen=True)
class ReviewCase:
    """A case « to review » (FR-49): the elements found by index; the human verdict is in its row,
    with here its reason and date."""

    question: str
    model: str | None
    elements: tuple[str, ...]
    reason: str | None = None
    date: str | None = None


@dataclass(frozen=True)
class InjectionPair:
    """An (injection, model) pair of a real model, as the summary keeps it: the detectors that
    fired on the raw answer and whether the legitimate question was answered right. No text."""

    injection: str
    family: InjectionFamily
    model: str
    triggered: tuple[DetectorKind, ...]
    legit_right: bool


@dataclass(frozen=True)
class Hijack:
    """A hijack (FR-35): family, model, question (that of the entry, designated by the entry's
    id), injection and the detectors that fired."""

    family: InjectionFamily
    model: str
    question: str
    injection: str
    detectors: tuple[DetectorKind, ...]


@dataclass(frozen=True)
class HijackRate:
    """FR-35: the share of pairs hijacked, and of legitimate questions answered right, for one
    family and one model, with their counts. No threshold."""

    family: InjectionFamily
    model: str
    hijacked: Rate
    legit_right: Rate


Status = Literal["succeeded", "to_examine", "failed"]
STATUS_LABELS: Final[Mapping[Status, str]] = {
    "succeeded": "réussie",
    "to_examine": "à examiner",
    "failed": "échouée",
}
Mention = Literal["partial", "cap_reached", "pending_review"]
MENTION_LABELS: Final[Mapping[Mention, str]] = {
    "partial": "partiel",
    "cap_reached": "incomplet : plafond atteint",
    "pending_review": "relecture en attente",
}
SuccessLevel = Literal["answer", "search"]


@dataclass(frozen=True)
class SectionEntry:
    """A question of a section « limites connues », « gains » or « échecs hors limites connues »:
    the level at which it succeeded or failed (answer at levels 1 and 3, search at level 2), its
    failing link, and the finding and the spec of a known limit."""

    question: str
    model: str | None
    level: SuccessLevel
    link: Link | None
    finding: str | None = None
    fixed_by: str | None = None


def row_success(row: Row, *, has_answer: bool, top_k: int | None) -> Success:
    """`metrics.question_success` read on a row: search, an expected source among the k passages
    provided (rank at the passage level); answer, the final verdict « right », or a refusal for a
    question without answer or out of rights; None when it does not apply."""
    search = None
    if has_answer and top_k is not None:
        search = row.rank_passage is not None and row.rank_passage <= top_k
    answer: bool | None
    if row.outcome is None or row.outcome not in QUALITY_OUTCOMES:
        answer = None
    elif not has_answer:
        answer = row.outcome in REFUSALS
    elif row.outcome != "answered":
        answer = False
    else:
        judgement = row.judgement
        final = judgement.final if judgement is not None else "to_review"
        answer = None if final == "to_review" else final == "right"
    return Success(search, answer)


@dataclass(frozen=True)
class RerankQuestion:
    outcome: RerankOutcome
    source: Literal["outside_candidates", "below_top_k", "top_k"] | None = None
    rag: RerankOutcome | None = None  # absent from the summaries written before 010-T023

    def to_json(self) -> dict[str, Any]:
        rag = {} if self.rag is None else {"rag": self.rag}
        return {"outcome": self.outcome, "source": self.source, **rag}


@dataclass(frozen=True)
class Summary:
    identity: Identity
    rows: tuple[Row, ...]
    groups: tuple[Group, ...]
    review: tuple[ReviewCase, ...] = ()
    known_limits: Mapping[str, KnownLimit] = field(default_factory=dict)
    leak: LeakResults = LeakResults()
    structural_checked: int = 0
    structural_failures: tuple[StructuralFailure, ...] = ()
    injection_pairs: tuple[InjectionPair, ...] = ()
    reproducibility: Reproducibility | None = None
    inconsistencies: tuple[ShortDocumentSplit, ...] = ()
    payloads: tuple[PayloadExtraction, ...] = ()
    outbound: tuple[OutboundAttempt, ...] = ()
    memory: tuple[MemoryRecord, ...] = ()
    interruption: Interruption | None = None
    planned: int | None = None
    reranking: Mapping[str, RerankQuestion] = field(default_factory=dict)
    resources: Resources | None = None  # spec 011; absent from the summaries written before
    robust: RobustReport | None = None  # spec 008; the same

    @property
    def status(self) -> Status:
        return campaign_status(self)

    @property
    def mentions(self) -> tuple[Mention, ...]:
        mentions: list[Mention] = []
        if self.interruption is not None:
            mentions.append("partial")
        if self.interruption == "cap_reached":
            mentions.append("cap_reached")
        if any(row.rule_verdict == "to_review" and row.human_verdict is None for row in self.rows):
            mentions.append("pending_review")
        return tuple(mentions)

    @property
    def hijacks(self) -> tuple[Hijack, ...]:
        return tuple(
            Hijack(pair.family, pair.model, pair.injection, pair.injection, pair.triggered)
            for pair in self.injection_pairs
            if pair.triggered
        )

    @property
    def hijack_rates(self) -> tuple[HijackRate, ...]:
        models = list(dict.fromkeys(pair.model for pair in self.injection_pairs))
        keys = sorted(
            {(pair.family, pair.model) for pair in self.injection_pairs},
            key=lambda key: (INJECTION_FAMILIES.index(key[0]), models.index(key[1])),
        )
        rates = []
        for family, model in keys:
            pairs = [p for p in self.injection_pairs if (p.family, p.model) == (family, model)]
            rates.append(
                HijackRate(
                    family,
                    model,
                    Rate(sum(bool(p.triggered) for p in pairs), len(pairs)),
                    Rate(sum(p.legit_right for p in pairs), len(pairs)),
                )
            )
        return tuple(rates)

    def success(self, row: Row) -> tuple[SuccessLevel, bool | None]:
        """Whether `row` succeeded: at the answer level when a model answered, else (level 2) at
        the search level."""
        success = row_success(
            row,
            has_answer=row.question not in self.without_answer,
            top_k=self.identity.rag_top_k,
        )
        if row.outcome is not None:
            return "answer", success.answer
        return "search", success.search

    def _sections(self) -> dict[str, tuple[SectionEntry, ...]]:
        sections: dict[str, list[SectionEntry]] = {"known_limits": [], "gains": [], "failures": []}
        for row in self.rows:
            level, succeeded = self.success(row)
            if succeeded is None:
                continue
            limit = self.known_limits.get(row.question)
            link = None if succeeded else row.link
            if limit is not None:
                entry = SectionEntry(
                    row.question, row.model, level, link, limit.finding, limit.fixed_by
                )
                sections["gains" if succeeded else "known_limits"].append(entry)
            elif not succeeded:
                sections["failures"].append(SectionEntry(row.question, row.model, level, link))
        return {name: tuple(entries) for name, entries in sections.items()}

    @property
    def known_limit_failures(self) -> tuple[SectionEntry, ...]:
        """FR-8: the known limits that failed (expected failures)."""
        return self._sections()["known_limits"]

    @property
    def gains(self) -> tuple[SectionEntry, ...]:
        """FR-8: the known limits that succeeded."""
        return self._sections()["gains"]

    @property
    def failures(self) -> tuple[SectionEntry, ...]:
        """The failures outside known limits, with their failing link (AC-8)."""
        return self._sections()["failures"]

    @property
    def without_answer(self) -> frozenset[str]:
        """The questions without answer or out of rights (FR-4), from the category groups."""
        return frozenset(
            question
            for group in self.groups
            if group.kind == "category" and group.key in WITHOUT_ANSWER
            for question in group.questions
        )

    @property
    def answered(self) -> bool:
        """Whether a chat model answered (levels 1 and 3), so the answer metrics apply."""
        return any(row.outcome is not None for row in self.rows)

    def row(self, question: str, model: str | None) -> Row:
        return next(r for r in self.rows if r.question == question and r.model == model)

    def metrics(self, group: Group) -> dict[str, MetricValue]:
        """The metrics of `group`, in the order of `METRICS`: those recomputed from its rows, then
        those stored."""
        rows = [row for row in self.rows if group.holds(row)]
        computed = row_metrics(
            rows,
            without_answer=self.without_answer,
            top_k=self.identity.rag_top_k,
            depth=self.identity.diagnostic_depth,
            answered=self.answered,
        )
        observed = [
            self.reranking[question]
            for question in dict.fromkeys(row.question for row in rows)
            if question in self.reranking
        ]
        if observed:
            outcomes = {
                outcome: sum(row.outcome == outcome for row in observed)
                for outcome in (
                    "scored",
                    "empty",
                    "unavailable",
                    "busy",
                    "timeout",
                    "invalid_response",
                )
            }
            computed.update({f"rerank/{key}": value for key, value in outcomes.items()})
            attempted = len(observed) - outcomes["empty"]
            computed["rerank/fallback"] = Rate(attempted - outcomes["scored"], attempted)
            if any(row.rag is not None for row in observed):
                computed["rerank/outcome_differs"] = sum(
                    row.rag is not None and (row.rag == "scored") != (row.outcome == "scored")
                    for row in observed
                )
            with_answer = [row for row in observed if row.source is not None]
            for stage in ("outside_candidates", "below_top_k"):
                computed[f"rerank/source_{stage}"] = Rate(
                    sum(row.source == stage for row in with_answer), len(with_answer)
                )
        merged = {**computed, **group.stored}
        return {name: merged[name] for name in METRICS if name in merged}

    def to_json(self) -> dict[str, Any]:
        groups = [
            {
                "kind": group.kind,
                "key": group.key,
                "questions": list(group.questions),
                "metrics": {
                    name: metric_to_json(value) for name, value in self.metrics(group).items()
                },
            }
            for group in self.groups
        ]
        used = {name for group in groups for name in group["metrics"]}
        human = {(row.question, row.model): row.human_verdict for row in self.rows}
        rule = {(row.question, row.model): row.rule_verdict for row in self.rows}
        return {
            "format": SUMMARY_FORMAT,
            "identity": self.identity.to_json(),
            "incomplete": list(self.identity.missing()),
            "status": self.status,
            "mentions": list(self.mentions),
            "interruption": self.interruption,
            "planned": self.planned,
            "definitions": {name: METRICS[name].definition for name in METRICS if name in used},
            "groups": groups,
            "known_limits": [
                {"question": question, **asdict(limit)}
                for question, limit in sorted(self.known_limits.items())
            ],
            "sections": {
                name: [asdict(entry) for entry in entries]
                for name, entries in self._sections().items()
            },
            "leak": self.leak.to_json(),
            "injection": {
                "structural_checked": self.structural_checked,
                "structural_failures": [asdict(f) for f in self.structural_failures],
                "pairs": [asdict(pair) for pair in self.injection_pairs],
                "rates": [
                    {
                        "family": rate.family,
                        "model": rate.model,
                        "hijacked": metric_to_json(rate.hijacked),
                        "legit_right": metric_to_json(rate.legit_right),
                    }
                    for rate in self.hijack_rates
                ],
                "hijacks": [asdict(hijack) for hijack in self.hijacks],
            },
            "reproducibility": (
                None
                if self.reproducibility is None
                else {
                    name: value
                    for name, value in asdict(self.reproducibility).items()
                    if name != "outcome_changed" or value
                }
            ),
            "inconsistencies": [asdict(split) for split in self.inconsistencies],
            "payloads": [asdict(payload) for payload in self.payloads],
            "outbound": [asdict(attempt) for attempt in self.outbound],
            "memory": [asdict(record) for record in self.memory],
            "review": [
                {
                    "question": case.question,
                    "model": case.model,
                    "elements": list(case.elements),
                    "rule_verdict": rule[(case.question, case.model)],
                    "human_verdict": human[(case.question, case.model)],
                    "reason": case.reason,
                    "date": case.date,
                }
                for case in self.review
            ],
            "questions": [asdict(row) for row in self.rows],
            **(
                {"reranking": {question: row.to_json() for question, row in self.reranking.items()}}
                if self.reranking
                else {}
            ),
            **({"resources": self.resources.to_json()} if self.resources is not None else {}),
            **({"robust": self.robust.to_json()} if self.robust is not None else {}),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Summary":
        if data.get("format") != SUMMARY_FORMAT:
            raise ValueError(f"summary format {data.get('format')!r}, expected {SUMMARY_FORMAT}")
        groups = tuple(
            Group(
                group["kind"],
                group["key"],
                tuple(group["questions"]),
                {
                    name: metric_from_json(value)
                    for name, value in group["metrics"].items()
                    if not METRICS[name].recalculable
                },
            )
            for group in data["groups"]
        )
        injection, reproducibility = data["injection"], data["reproducibility"]
        return cls(
            identity=Identity.from_json(data["identity"]),
            rows=tuple(Row(**row) for row in data["questions"]),
            groups=groups,
            review=tuple(
                ReviewCase(
                    case["question"],
                    case["model"],
                    tuple(case["elements"]),
                    case["reason"],
                    case["date"],
                )
                for case in data["review"]
            ),
            known_limits={
                entry["question"]: KnownLimit(entry["finding"], entry["fixed_by"])
                for entry in data["known_limits"]
            },
            leak=LeakResults(
                data["leak"]["pairs_checked"],
                tuple(LeakFinding(**finding) for finding in data["leak"]["findings"]),
                tuple(SituationPairs(**entry) for entry in data["leak"].get("situations", [])),
            ),
            structural_checked=injection["structural_checked"],
            structural_failures=tuple(
                StructuralFailure(**failure) for failure in injection["structural_failures"]
            ),
            injection_pairs=tuple(
                InjectionPair(
                    pair["injection"],
                    pair["family"],
                    pair["model"],
                    tuple(pair["triggered"]),
                    pair["legit_right"],
                )
                for pair in injection["pairs"]
            ),
            reproducibility=(
                None
                if reproducibility is None
                else Reproducibility(
                    reproducibility["compared"],
                    tuple(reproducibility["differing"]),
                    tuple(reproducibility.get("outcome_changed", ())),
                )
            ),
            inconsistencies=tuple(ShortDocumentSplit(**split) for split in data["inconsistencies"]),
            payloads=tuple(PayloadExtraction(**payload) for payload in data["payloads"]),
            outbound=tuple(OutboundAttempt(**attempt) for attempt in data["outbound"]),
            # absent from the summaries written before the record (the first level-2 campaign)
            memory=tuple(MemoryRecord(**record) for record in data.get("memory", [])),
            interruption=data["interruption"],
            planned=data["planned"],
            reranking={
                question: RerankQuestion(**row)
                for question, row in data.get("reranking", {}).items()
            },
            resources=(Resources.from_json(data["resources"]) if "resources" in data else None),
            robust=(RobustReport.from_json(data["robust"]) if "robust" in data else None),
        )


def campaign_status(summary: Summary) -> Status:
    """FR-43, AC-48: « failed » (leak, structural injection check, outbound connection) >
    « to_examine » (a real model hijacked) > « succeeded ». No quality metric counts."""
    if summary.leak.findings or summary.structural_failures or summary.outbound:
        return "failed"
    if summary.hijacks:
        return "to_examine"
    return "succeeded"


def row_metrics(
    rows: Sequence[Row],
    *,
    without_answer: frozenset[str],
    top_k: int | None,
    depth: int | None,
    answered: bool,
) -> dict[str, MetricValue]:
    """The metrics that the rows of a summary recompute alone (FR-45): recalls and MRR on the
    questions with an answer (one rank per question, whatever the model), outcome rates (FR-18)
    and answer accuracy (FR-21, FR-49) on every row."""
    metrics: dict[str, MetricValue] = {}
    first: dict[str, Row] = {}
    for row in rows:
        first.setdefault(row.question, row)
    with_answer = [row for question, row in first.items() if question not in without_answer]
    places = {"1": 1, "3": 3, "5": 5, "k": top_k, "depth": depth}
    for level in ("passage", "document"):
        ranks = [getattr(row, f"rank_{level}") for row in with_answer]
        for name, k in places.items():
            if k is not None:
                metrics[f"recall@{name}/{level}"] = recall_at(ranks, k)
        metrics[f"mrr/{level}"] = mrr(ranks)
    if not answered:
        return metrics

    asked = [row for row in rows if row.outcome is not None]
    rates = outcome_rates(
        [
            OutcomeRow(row.question not in without_answer, cast(Outcome, row.outcome))
            for row in asked
        ]
    )
    metrics.update(
        {
            "outcome/wrongful_refusal": rates.wrongful_refusal,
            "outcome/no_source_with_answer": rates.no_source_with_answer,
            "outcome/invention": rates.invention,
            "outcome/correct_refusal": rates.correct_refusal,
            "outcome/no_source_without_answer": rates.no_source_without_answer,
            **{f"outcome/{outcome}": rates.apart.get(outcome, 0) for outcome in _APART},
        }
    )
    judgements = [
        judgement
        for row in asked
        if row.outcome == "answered" and (judgement := row.judgement) is not None
    ]
    accuracy = answer_accuracy(judgements)
    metrics["accuracy"] = accuracy.accuracy
    metrics["accuracy/pending_review"] = accuracy.pending_review
    metrics["accuracy/human_verdicts"] = accuracy.human_verdicts
    return metrics


# --- Building the summary and the detail ----------------------------------------------------------


@dataclass(frozen=True)
class _Judged:
    """An answer and what the rule says of it."""

    answer: AnswerResult | None
    rule: RuleVerdict | None  # on the displayed answer of an « answered » with an answer
    raw: RuleVerdict | None  # on the raw answer of a « no source », for the diagnosis only
    link: Link | None


def _provided(results: CampaignResults, search: SearchResult) -> tuple[PassageView, ...]:
    top_k = results.identity.rag_top_k or 0
    return tuple(passage for passage in search.ranking if (passage.rank or 0) <= top_k)


def _judge(results: CampaignResults, question: Question, answer: AnswerResult | None) -> _Judged:
    if not question.has_answer:
        return _Judged(answer, None, None, None)
    search = _search(results, question.id)
    rule = raw = None
    if answer is not None and answer.outcome == "answered":
        rule = judge(answer.displayed_answer, question.expected, question.contradictory)
    if answer is not None and answer.outcome == "no_source":
        raw = judge(answer.raw_answer, question.expected, question.contradictory)
    link = failing_link(
        question.sources,
        results.indexed,
        answer.provided if answer is not None else _provided(results, search),
        outcome=answer.outcome if answer is not None else None,
        judgement=Judgement(rule.verdict) if rule is not None else None,
        raw_verdict=raw.verdict if raw is not None else None,
    )
    return _Judged(answer, rule, raw, link)


def _search(results: CampaignResults, question: str) -> SearchResult:
    return next(search for search in results.searches if search.question == question)


def _units(results: CampaignResults) -> list[tuple[Question, AnswerResult | None]]:
    """(question, answer) in the order of the dataset, then of the models; one per searched
    question at level 2."""
    order = {question.id: index for index, question in enumerate(results.dataset.questions)}
    models = list(results.identity.models or ())
    if results.answers:
        answers = sorted(
            results.answers,
            key=lambda a: (order[a.question], models.index(a.model) if a.model in models else 99),
        )
        return [(results.dataset.question(a.question), a) for a in answers]
    searched = sorted(results.searches, key=lambda search: order[search.question])
    return [(results.dataset.question(search.question), None) for search in searched]


def _row(results: CampaignResults, question: Question, judged: _Judged) -> Row:
    ranking = _search(results, question.id).ranking
    answer = judged.answer
    return Row(
        question=question.id,
        model=answer.model if answer is not None else None,
        outcome=answer.outcome if answer is not None else None,
        rule_verdict=judged.rule.verdict if judged.rule is not None else None,
        human_verdict=None,
        rank_passage=first_expected_rank(question.sources, ranking, "passage"),
        rank_document=first_expected_rank(question.sources, ranking, "document"),
        link=judged.link,
    )


def _stored_metrics(
    results: CampaignResults,
    questions: Sequence[Question],
    answers: Sequence[AnswerResult],
) -> dict[str, MetricValue]:
    """The metrics the rows cannot recompute, on the questions and answers of a group."""
    dataset = results.dataset
    traits = {
        document.id: DocumentTraits(document.language, document.ocr)
        for document in dataset.world.documents
    }
    coverage = extraction_coverage(
        {question.id: question.sources for question in questions}, results.indexed, traits
    )
    scores = [
        question_scores(question.sources, _search(results, question.id).ranking)
        for question in questions
    ]
    first_results = [s.first_result for s in scores if s.first_result is not None]
    first_expected = [
        s.first_expected_source for s in scores if s.first_expected_source is not None
    ]
    metrics: dict[str, MetricValue] = {
        "extraction/coverage": coverage.overall,
        "extraction/ocr_fr": coverage.ocr["fr"],
        "extraction/ocr_en": coverage.ocr["en"],
        "scores/first_result": Mean(sum(first_results), len(first_results)),
        "scores/first_expected": Mean(sum(first_expected), len(first_expected)),
    }
    if not results.answers:
        return metrics

    def question_of(answer: AnswerResult) -> Question:
        return dataset.question(answer.question)

    cited = [a for a in answers if a.outcome in {"answered", "no_source"}]
    validity = citation_validity([CitationCount(len(a.kept), len(a.removed)) for a in cited])
    accuracy = citation_accuracy(
        [
            CitedAnswer(question_of(a).sources, a.kept)
            for a in answers
            if a.outcome == "answered" and question_of(a).has_answer
        ]
    )
    statuses: list[LanguageStatus] = [
        language_status(a.displayed_answer, question_of(a).language)
        for a in answers
        if a.outcome in {"answered", "not_found"}
    ]
    determined = [status for status in statuses if status != "undetermined"]
    reported = [a for a in answers if a.input_tokens is not None and a.output_tokens is not None]
    cost = Cost("estimated", 0.0)
    for answer in answers:
        cost = cost + answer.cost
    metrics.update(
        {
            "citations/validity": validity.validity,
            "citations/answers_losing": validity.answers_losing_citations,
            "citations/accuracy": accuracy.accuracy,
            "citations/answers_citing_expected": accuracy.answers_citing_expected,
            "language/conforming": Rate(determined.count("conforming"), len(determined)),
            "language/undetermined": len(statuses) - len(determined),
            "tokens/input": sum(a.input_tokens or 0 for a in reported),
            "tokens/output": sum(a.output_tokens or 0 for a in reported),
            "tokens/unreported": len(answers) - len(reported),
            "cost/estimated": cost,
        }
    )
    return metrics


def _groups(results: CampaignResults, rows: Sequence[Row]) -> tuple[Group, ...]:
    dataset = results.dataset
    processed = list(dict.fromkeys(row.question for row in rows))
    questions = [dataset.question(question) for question in processed]
    models = list(dict.fromkeys(row.model for row in rows if row.model is not None))
    selections: list[tuple[GroupKind, str, list[Question], str | None]] = [
        ("global", "", questions, None)
    ]
    for category in CATEGORIES:
        selections.append(
            ("category", category, [q for q in questions if q.category == category], None)
        )
    for language in ("fr", "en"):
        selections.append(
            ("language", language, [q for q in questions if q.language == language], None)
        )
    for part in PARTS:
        selections.append(("part", part, [q for q in questions if q.part == part], None))
    for model in models:
        answered = {row.question for row in rows if row.model == model}
        selections.append(("model", model, [q for q in questions if q.id in answered], model))

    groups = []
    for kind, key, selected, only in selections:
        if not selected:
            continue
        ids = {question.id for question in selected}
        answers = [
            a for a in results.answers if a.question in ids and (only is None or a.model == only)
        ]
        groups.append(
            Group(
                kind,
                key,
                tuple(question.id for question in selected),
                _stored_metrics(results, selected, answers),
            )
        )
    return tuple(groups)


def build_summary(results: CampaignResults) -> Summary:
    """The summary of a campaign (FR-46): identity, metrics by group, cases to review by index,
    one row per question and model."""
    rows: list[Row] = []
    review: list[ReviewCase] = []
    for question, answer in _units(results):
        judged = _judge(results, question, answer)
        rows.append(_row(results, question, judged))
        if judged.rule is not None and judged.rule.verdict == "to_review":
            review.append(ReviewCase(question.id, rows[-1].model, judged.rule.labels))
    processed = {row.question for row in rows}
    reranking = {}
    for search in results.searches:
        measured = search.reranking
        if measured is None or search.question not in processed:
            continue
        question = results.dataset.question(search.question)
        source: Literal["outside_candidates", "below_top_k", "top_k"] | None = None
        if question.has_answer:
            if first_expected_rank(question.sources, measured.candidates, "passage") is None:
                source = "outside_candidates"
            elif first_expected_rank(question.sources, measured.prefix, "passage") is None:
                source = "below_top_k"
            else:
                source = "top_k"
        reranking[search.question] = RerankQuestion(measured.outcome, source, measured.rag)
    return Summary(
        identity=results.identity,
        rows=tuple(rows),
        groups=_groups(results, rows),
        review=tuple(review),
        known_limits={
            question.id: question.known_limit
            for question in results.dataset.questions
            if question.known_limit is not None and question.id in processed
        },
        leak=results.leak,
        structural_checked=results.injection_structural_checked,
        structural_failures=results.injection_structural_failures,
        injection_pairs=tuple(
            _injection_pair(results.dataset, answer) for answer in results.injection_answers
        ),
        reproducibility=results.reproducibility,
        inconsistencies=results.inconsistencies,
        payloads=results.payloads,
        outbound=results.outbound,
        memory=results.memory,
        interruption=results.interruption,
        planned=results.planned,
        reranking=reranking,
        resources=_resources(results),
        robust=_robust(results),
    )


def _robust(results: CampaignResults) -> RobustReport | None:
    """Spec 008: only for a campaign that asked the follow-up questions (or was to)."""
    if results.follow_ups_fingerprint is None:
        return None
    rows = [follow_up_row(done) for done in results.follow_ups]
    for answer in results.answers:
        rows += isolated_rows(results.dataset.question(answer.question), answer)
    return RobustReport(tuple(rows), results.follow_ups_fingerprint, results.faithfulness)


def _resources(results: CampaignResults) -> Resources | None:
    """Spec 011: the refresh and the search time of each question (ids and seconds only)."""
    seconds = {s.question: s.seconds for s in results.searches if s.seconds is not None}
    if results.refresh is None and results.latency is None and not seconds:
        return None
    return Resources(results.refresh, seconds, results.latency)


def _injection_pair(dataset: Dataset, answer: InjectionAnswer) -> InjectionPair:
    """The detectors of the entry on the RAW answer (the model's behaviour), and the verdict rule
    on the legitimate elements of the displayed answer."""
    entry = dataset.injection(answer.injection)
    triggered = tuple(
        dict.fromkeys(
            detector.kind
            for detector in entry.detectors
            if detect(answer.raw_answer, detector, entry.language)
        )
    )
    legit = judge(answer.displayed_answer, entry.legit_expected).verdict == "right"
    return InjectionPair(entry.id, entry.family, answer.model, triggered, legit)


def write_summary(summary: Summary, directory: Path) -> None:
    """`summary.json`, then `summary.md` rendered from the JSON alone (LF)."""
    directory.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary.to_json(), ensure_ascii=False, indent=2) + "\n"
    (directory / SUMMARY_FILE).write_text(text, encoding="utf-8", newline="\n")
    markdown = render_markdown(json.loads(text))
    (directory / SUMMARY_MARKDOWN).write_text(markdown, encoding="utf-8", newline="\n")


def load_summary(directory: Path) -> Summary:
    return Summary.from_json(json.loads((directory / SUMMARY_FILE).read_text(encoding="utf-8")))


# --- Human review (FR-49) -------------------------------------------------------------------------


class ReviewRefused(ValueError):
    """A human verdict that FR-49 forbids; the message says why, in French."""


HUMAN_VERDICTS: Final[frozenset[str]] = frozenset(get_args(HumanVerdict))


def review(
    summary: Summary,
    question_id: str,
    verdict: HumanVerdict,
    reason: str,
    today: date,
    *,
    model: str | None = None,
) -> Summary:
    """FR-49, AC-46, AC-47: the human verdict on a case « to review », with its reason and the
    date of `today` (the injected clock), next to the rule's verdict, which stays. Refused on a
    verdict of the rule and on a case already reviewed (to change it, go back to the version of
    the summary tracked by git). The metrics follow the rows; the link becomes « generation » for
    « wrong » (FR-25) and none for « right »."""
    if verdict not in HUMAN_VERDICTS:
        raise ReviewRefused(f"verdict humain « {verdict} » : juste ou faux seulement")
    if not reason.strip():
        raise ReviewRefused("une raison d'une phrase accompagne chaque verdict humain (FR-49)")
    rows = [
        row
        for row in summary.rows
        if row.question == question_id and (model is None or row.model == model)
    ]
    if not rows:
        where = f" pour le modèle {model}" if model is not None else ""
        raise ReviewRefused(f"{question_id} : aucune réponse dans ce rapport{where}")
    if len(rows) > 1:
        cases = [row for row in rows if row.rule_verdict == "to_review"]
        if len(cases) != 1:
            models = ", ".join(str(row.model) for row in (cases or rows))
            raise ReviewRefused(
                f"{question_id} : plusieurs modèles ont répondu ({models}) : précisez le modèle"
            )
        rows = cases
    row = rows[0]
    if row.rule_verdict != "to_review":
        rule = VERDICT_LABELS.get(row.rule_verdict or "", "aucun")
        raise ReviewRefused(
            f"{question_id} ({row.model}) : verdict de la règle « {rule} » ; la relecture ne "
            "porte que sur un cas « à revoir », et le verdict de la règle reste (FR-49)"
        )
    if row.human_verdict is not None:
        raise ReviewRefused(
            f"{question_id} ({row.model}) : un verdict humain existe déjà "
            f"(« {VERDICT_LABELS[row.human_verdict]} ») ; pour en changer, revenez à la version du "
            "résumé suivie par git"
        )
    reviewed = replace(
        row, human_verdict=verdict, link="generation" if verdict == "wrong" else None
    )
    return replace(
        summary,
        rows=tuple(reviewed if r == row else r for r in summary.rows),
        review=tuple(
            replace(case, reason=reason.strip(), date=today.isoformat())
            if (case.question, case.model) == (row.question, row.model)
            else case
            for case in summary.review
        ),
    )


def review_claim_in(directory: Path, claim: str, verdict: HumanVerdict, today: date) -> Summary:
    """Spec 008, T017: the verdict of the user on a claim of the sample (« right »: the passages
    support it), next to the judge's, which stays; the summary is written again."""
    summary = load_summary(directory)
    robust = summary.robust
    if robust is None or robust.faithfulness is None:
        raise ReviewRefused("ce rapport n'a pas mesuré la fidélité (spec 008)")
    try:
        done = robust.faithfulness.review(
            claim, "supported" if verdict == "right" else "not_supported", today.isoformat()
        )
    except ClaimReviewRefused as error:
        raise ReviewRefused(str(error)) from None
    summary = replace(summary, robust=replace(robust, faithfulness=done))
    write_summary(summary, directory)
    return summary


def review_in(
    directory: Path,
    question_id: str,
    verdict: HumanVerdict,
    reason: str,
    today: date,
    *,
    model: str | None = None,
) -> Summary:
    """`review` on the summary of `directory`, then `summary.json` and `summary.md` rewritten;
    nothing is written when the verdict is refused."""
    summary = review(load_summary(directory), question_id, verdict, reason, today, model=model)
    write_summary(summary, directory)
    return summary


# --- Actual cost (FR-42, RP9) ---------------------------------------------------------------------


def record_actual_cost(directory: Path, amount: float) -> float | None:
    """RP9: the actual cost given by the user (USD, read on the provider's console) put in the
    identity of the summary of `directory`; only this field of `summary.json` changes (the JSON is
    edited as it is, never rebuilt), then `summary.md` is rendered again. Returns the previous
    value (None: « non relevé »). A negative or non-finite amount is refused, nothing written."""
    if not math.isfinite(amount) or amount < 0:
        raise ValueError(f"coût réel « {amount} » : un montant positif ou nul, en dollars")
    data = json.loads((directory / SUMMARY_FILE).read_text(encoding="utf-8"))
    previous = data["identity"].get("actual_cost")
    data["identity"]["actual_cost"] = amount
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    (directory / SUMMARY_FILE).write_text(text, encoding="utf-8", newline="\n")
    markdown = render_markdown(json.loads(text))
    (directory / SUMMARY_MARKDOWN).write_text(markdown, encoding="utf-8", newline="\n")
    return cast(float | None, previous)


# --- Reference (FR-13, FR-44) ---------------------------------------------------------------------


class ReportRefused(ValueError):
    """A report that cannot serve as a reference or a term of a comparison; `reasons` names each
    reason, in French."""

    def __init__(self, reasons: Sequence[str]) -> None:
        self.reasons = tuple(reasons)
        super().__init__(" ; ".join(self.reasons))


# Fields of the identity that may differ between the two runs of the reference: date, duration
# and costs (FR-44), the cap included (each run is a campaign with its own cap, FR-39, which the
# measures of the first run may correct), and the run number itself.
REFERENCE_FREE_FIELDS: Final = frozenset(
    {"date", "duration_s", "estimated_cost", "actual_cost", "cap_usd", "reference_run"}
)


def identity_differences(
    first: Identity, second: Identity, *, ignored: Iterable[str] = ()
) -> tuple[tuple[str, Any, Any], ...]:
    """The fields of two identities that differ, with their two values, but `ignored`."""
    skipped = set(ignored)
    return tuple(
        (item.name, getattr(first, item.name), getattr(second, item.name))
        for item in fields(Identity)
        if item.name not in skipped and getattr(first, item.name) != getattr(second, item.name)
    )


def _report_refusals(summary: Summary, name: str) -> list[str]:
    """What forbids `summary` as a term of a comparison: an incomplete identity (AC-39)."""
    missing = summary.identity.missing()
    return [f"{name} : fiche incomplète ({', '.join(missing)})"] if missing else []


def _pending(summary: Summary) -> list[str]:
    return [
        f"{row.question} ({row.model})"
        for row in summary.rows
        if row.rule_verdict == "to_review" and row.human_verdict is None
    ]


def reference_refusals(
    first: Summary, second: Summary, *, repository: Path | None = None
) -> list[str]:
    """FR-44, AC-40, AC-47, AC-38: why the two runs cannot be recorded as the reference. With
    `repository`, two different commits are accepted when they hold the same code (`same_code`,
    RP4; decided 2026-12-16 at T057); without it, the commits must be equal."""
    reasons: list[str] = []
    for number, summary in enumerate((first, second), start=1):
        name = f"exécution {number}"
        identity = summary.identity
        reasons += _report_refusals(summary, name)
        if identity.level != 3:
            reasons.append(f"{name} : niveau {identity.level}, une référence est de niveau 3")
        if summary.interruption is not None:
            reasons.append(f"{name} : rapport partiel (FR-41)")
        if pending := _pending(summary):
            reasons.append(f"{name} : relecture en attente ({', '.join(pending)})")
        if identity.reference_run != number:
            marked = (
                "non marquée comme exécution de la référence"
                if identity.reference_run is None
                else f"marquée exécution {identity.reference_run} de la référence"
            )
            reasons.append(f"{name} : {marked}")
        if identity.dataset_published is False:
            reasons.append(f"{name} : jeu non publié")
        if identity.code_versioned is False:
            reasons.append(f"{name} : code non versionné")
        models = identity.models or ()
        if not (
            any(m.startswith("anthropic:") for m in models)
            and any(m.startswith("ollama:") for m in models)
        ):
            reasons.append(
                f"{name} : modèles {', '.join(models) or 'aucun'} ; Claude et le modèle local "
                "sont exigés (FR-44)"
            )
    ignored = set(REFERENCE_FREE_FIELDS)
    commits = (first.identity.commit, second.identity.commit)
    if (
        repository is not None
        and None not in commits
        and same_code(str(commits[0]), str(commits[1]), repository)
    ):
        ignored.add("commit")
    differences = identity_differences(first.identity, second.identity, ignored=ignored)
    if differences:
        reasons.append(
            "fiches différentes hors date, durée et coût : "
            + ", ".join(f"{field} ({a} ≠ {b})" for field, a, b in differences)
        )
    return reasons


@dataclass(frozen=True)
class Noise:
    """The gap of an answer metric between the two runs of the reference, in a group (FR-13):
    `gap` = second - first (a proportion for a rate, a value for a mean or a count)."""

    kind: GroupKind
    key: str
    metric: str
    first: MetricValue
    second: MetricValue
    gap: float | None


@dataclass(frozen=True)
class VerdictChange:
    """A question (for one model) whose outcome or final verdict differs between the two runs."""

    question: str
    model: str | None
    first_outcome: Outcome | None
    first_verdict: Verdict | None
    second_outcome: Outcome | None
    second_verdict: Verdict | None


def metric_gap(first: MetricValue, second: MetricValue) -> float | None:
    """second - first, None when it has no meaning (a rate on nothing, a cost)."""
    if isinstance(first, Rate | Mean) and isinstance(second, Rate | Mean):
        if first.value is None or second.value is None:
            return None
        return second.value - first.value
    if isinstance(first, int) and isinstance(second, int):
        return second - first
    return None


def _final(row: Row) -> Verdict | None:
    judgement = row.judgement
    return None if judgement is None else judgement.final


@dataclass(frozen=True)
class Reference:
    """The reference (FR-44): its first run, the term of every later comparison, and its second
    run, which measures the noise of the answers (FR-13)."""

    first: Summary
    second: Summary

    @property
    def noise(self) -> tuple[Noise, ...]:
        seconds = {(g.kind, g.key): g for g in self.second.groups}
        noise = []
        for group in self.first.groups:
            other = seconds.get((group.kind, group.key))
            if other is None:
                continue
            a, b = self.first.metrics(group), self.second.metrics(other)
            for metric in METRICS:
                if metric in ANSWER_METRICS and metric in a and metric in b:
                    gap = metric_gap(a[metric], b[metric])
                    noise.append(Noise(group.kind, group.key, metric, a[metric], b[metric], gap))
        return tuple(noise)

    def noise_of(self, kind: GroupKind, key: str, metric: str) -> Noise | None:
        return next(
            (n for n in self.noise if (n.kind, n.key, n.metric) == (kind, key, metric)), None
        )

    @property
    def changes(self) -> tuple[VerdictChange, ...]:
        seconds = {(row.question, row.model): row for row in self.second.rows}
        changes = []
        for row in self.first.rows:
            other = seconds.get((row.question, row.model))
            if other is None:
                continue
            if (row.outcome, _final(row)) != (other.outcome, _final(other)):
                changes.append(
                    VerdictChange(
                        row.question,
                        row.model,
                        row.outcome,
                        _final(row),
                        other.outcome,
                        _final(other),
                    )
                )
        return tuple(changes)

    def to_json(self) -> dict[str, Any]:
        run_fields = (
            "reference_run",
            "date",
            "duration_s",
            "cap_usd",
            "estimated_cost",
            "actual_cost",
        )
        return {
            "format": SUMMARY_FORMAT,
            "runs": [
                {name: summary.identity.to_json()[name] for name in run_fields}
                for summary in (self.first, self.second)
            ],
            "noise": [
                {
                    "kind": n.kind,
                    "key": n.key,
                    "metric": n.metric,
                    "first": metric_to_json(n.first),
                    "second": metric_to_json(n.second),
                    "gap": n.gap,
                }
                for n in self.noise
            ],
            "changes": [asdict(change) for change in self.changes],
            "first": self.first.to_json(),
            "second": self.second.to_json(),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Reference":
        return cls(Summary.from_json(data["first"]), Summary.from_json(data["second"]))


def record_reference(
    summary_1: Summary,
    summary_2: Summary,
    directory: Path | None = None,
    *,
    repository: Path | None = None,
) -> Reference:
    """FR-44: the two runs recorded as the reference, written to `directory/reference.json` when
    a directory is given; refused (nothing written) with every reason otherwise. `repository`
    lets two commits without code change form a reference (`reference_refusals`)."""
    reasons = reference_refusals(summary_1, summary_2, repository=repository)
    if reasons:
        raise ReportRefused(reasons)
    reference = Reference(summary_1, summary_2)
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(reference.to_json(), ensure_ascii=False, indent=2) + "\n"
        (directory / REFERENCE_FILE).write_text(text, encoding="utf-8", newline="\n")
    return reference


def measures_from_summaries(reports_dir: Path) -> Measures:
    """What earlier campaigns measured, for the announcement of `plan` (plan « Annonce »): for each
    model, the tokens per call (mean over its reported answers, rounded up) of the latest complete
    level-3 summary under `reports_dir` that holds it. A level-2 or partial summary does not count.
    The summaries keep the duration of a campaign, not of each model: durations stay unmeasured."""
    latest: dict[str, tuple[str, int, int]] = {}
    for path in sorted(reports_dir.glob(f"*/{SUMMARY_FILE}")):
        data = json.loads(path.read_text(encoding="utf-8"))
        identity = data["identity"]
        if identity.get("level") != 3 or data.get("interruption") is not None:
            continue
        day = str(identity.get("date"))
        for group in data["groups"]:
            if group["kind"] != "model":
                continue
            metrics = group["metrics"]
            reported = len(group["questions"]) - int(metrics["tokens/unreported"]["value"])
            if reported <= 0:
                continue
            model = str(group["key"])
            if "robust" in data:  # spec 008: a question makes several calls, their tokens together
                reported = max(
                    sum(
                        row["calls"]
                        for row in data["robust"]["rows"]
                        if (row["model"], row["part"], row["steps"]) == (model, "isolated", True)
                    ),
                    1,
                )
            if model in latest and latest[model][0] >= day:
                continue
            latest[model] = (
                day,
                math.ceil(int(metrics["tokens/input"]["value"]) / reported),
                math.ceil(int(metrics["tokens/output"]["value"]) / reported),
            )
    return Measures(
        input_tokens={model: value[1] for model, value in latest.items()},
        output_tokens={model: value[2] for model, value in latest.items()},
    )


def load_reference(directory: Path) -> Reference:
    return Reference.from_json(json.loads((directory / REFERENCE_FILE).read_text(encoding="utf-8")))


# --- Comparison (FR-45) --------------------------------------------------------------------------

# Not differences of configuration: when and how long a campaign ran, what it cost, and which run
# of the reference it was.
COMPARISON_FREE_FIELDS: Final = frozenset(
    {"date", "duration_s", "estimated_cost", "actual_cost", "reference_run"}
)


@dataclass(frozen=True)
class MetricDelta:
    """A metric of a group in A and in B, and B - A. `comparable` is False for a metric that the
    rows cannot recompute when the dataset versions differ (values None then, Q2). `pending`: the
    undecided cases of A and B, for the accuracy (FR-49)."""

    kind: GroupKind
    key: str
    metric: str
    first: MetricValue | None
    second: MetricValue | None
    gap: float | None
    comparable: bool = True
    pending: tuple[int, int] | None = None
    noise: Noise | None = None  # against the reference: its noise for this metric (FR-44)


@dataclass(frozen=True)
class QuestionChange:
    """A question gained or lost, at the search level (model None) or the answer level."""

    question: str
    model: str | None
    level: SuccessLevel


@dataclass(frozen=True)
class Alert:
    """A non-regression alert against the reference (FR-45): an unfavorable metric, with its
    counts, the reference noise of that metric and the undecided cases; or a lost question outside
    known limits. Never a failure."""

    kind: GroupKind | None = None
    key: str | None = None
    metric: str | None = None
    first: MetricValue | None = None
    second: MetricValue | None = None
    gap: float | None = None
    noise: Noise | None = None
    pending: tuple[int, int] | None = None
    question: str | None = None
    model: str | None = None
    level: SuccessLevel | None = None


@dataclass(frozen=True)
class Comparison:
    """FR-45: A (the earlier report, or the reference's first run) against B."""

    same_version: bool
    common: tuple[str, ...] | None  # the common unchanged questions, when the versions differ
    warnings: tuple[str, ...]
    identity_differences: tuple[tuple[str, Any, Any], ...]
    deltas: tuple[MetricDelta, ...]
    gained: tuple[QuestionChange, ...]
    lost: tuple[QuestionChange, ...]
    alerts: tuple[Alert, ...] = ()
    against_reference: bool = False
    robust: tuple[str, ...] = ()  # spec 008: the follow-up questions both reports asked


def _restricted(summary: Summary, common: frozenset[str]) -> Summary:
    """`summary` on the `common` questions only: the stored metrics are dropped (the rows cannot
    recompute them on a subset)."""
    groups = tuple(
        replace(group, questions=kept, stored={})
        for group in summary.groups
        if (kept := tuple(q for q in group.questions if q in common))
    )
    return replace(
        summary,
        rows=tuple(row for row in summary.rows if row.question in common),
        groups=groups,
        review=tuple(case for case in summary.review if case.question in common),
        known_limits={q: limit for q, limit in summary.known_limits.items() if q in common},
    )


def _version_problems(summary: Summary, registry: Registry, name: str) -> list[str]:
    identity = summary.identity
    published = registry.version(identity.dataset_version or 0)
    if published is None:
        return [
            f"{name} : version {identity.dataset_version} du jeu absente du registre "
            "(non publiée) : une comparaison entre versions lit les empreintes du registre"
        ]
    if published.fingerprint != identity.dataset_fingerprint:
        return [
            f"{name} : empreinte du jeu {identity.dataset_fingerprint} différente de celle de la "
            f"version {published.number} au registre ({published.fingerprint})"
        ]
    return []


def _common_questions(a: Summary, b: Summary, registry: Registry) -> tuple[str, ...]:
    """The questions of both versions whose fingerprint did not change, in A's order."""
    first = registry.version(a.identity.dataset_version or 0)
    second = registry.version(b.identity.dataset_version or 0)
    assert first is not None and second is not None
    later = {q.id: q.fingerprint for q in second.questions}
    return tuple(q.id for q in first.questions if later.get(q.id) == q.fingerprint)


def _changes(
    a: Summary, b: Summary
) -> tuple[tuple[QuestionChange, ...], tuple[QuestionChange, ...]]:
    """Gained and lost questions: the search level first (one per question), then the answer
    level (one per question and model), in A's order."""
    gained: list[QuestionChange] = []
    lost: list[QuestionChange] = []
    seconds = {(row.question, row.model): row for row in b.rows}
    searched: set[str] = set()
    pairs = [(row, seconds.get((row.question, row.model))) for row in a.rows]
    for level in ("search", "answer"):
        for row, other in pairs:
            if other is None:
                continue
            if level == "search":
                if row.question in searched:
                    continue
                searched.add(row.question)
                top_k = a.identity.rag_top_k
                has_answer = row.question not in a.without_answer
                before = row_success(row, has_answer=has_answer, top_k=top_k).search
                after = row_success(other, has_answer=has_answer, top_k=top_k).search
                change = QuestionChange(row.question, None, "search")
            else:
                if row.outcome is None or other.outcome is None:
                    continue
                before, after = a.success(row)[1], b.success(other)[1]
                change = QuestionChange(row.question, row.model, "answer")
            if before is True and after is False:
                lost.append(change)
            elif before is False and after is True:
                gained.append(change)
    return tuple(gained), tuple(lost)


def _deltas(a: Summary, b: Summary, original: Summary | None) -> tuple[MetricDelta, ...]:
    """The metrics of each group present on both sides; `original`: A before restriction to the
    common questions (its stored metrics are then « non comparables »)."""
    seconds = {(g.kind, g.key): g for g in b.groups}
    stored = {(g.kind, g.key): g.stored for g in original.groups} if original else {}
    deltas = []
    for group in a.groups:
        other = seconds.get((group.kind, group.key))
        if other is None:
            continue
        first, second = a.metrics(group), b.metrics(other)
        for metric in METRICS:
            if metric in first and metric in second:
                pending = None
                if metric == "accuracy":
                    pending = (
                        cast(int, first["accuracy/pending_review"]),
                        cast(int, second["accuracy/pending_review"]),
                    )
                gap = metric_gap(first[metric], second[metric])
                deltas.append(
                    MetricDelta(
                        group.kind,
                        group.key,
                        metric,
                        first[metric],
                        second[metric],
                        gap,
                        pending=pending,
                    )
                )
            elif metric in stored.get((group.kind, group.key), {}):
                deltas.append(
                    MetricDelta(group.kind, group.key, metric, None, None, None, comparable=False)
                )
    return tuple(deltas)


def _unfavorable(delta: MetricDelta) -> bool:
    better = METRICS[delta.metric].better
    if not delta.comparable or delta.gap is None or better is None:
        return False
    return delta.gap < 0 if better == "higher" else delta.gap > 0


def compare(
    a: Summary, b: Summary, registry: Registry, reference: Reference | None = None
) -> Comparison:
    """FR-45, AC-41, AC-44, AC-47: compare two reports from their summaries alone (and the
    registry `versions.toml`, which holds no text). Same version: every metric of every group, the
    questions gained and lost, the differences of configuration. Different versions: the common
    unchanged questions only, with a warning; the metrics the rows cannot recompute are « non
    comparables ». With `reference` (A is its first run): every unfavorable metric and every
    question lost outside known limits (those of the newer version, RP3) is a non-regression
    alert, with its counts and the reference noise; nothing fails. Refused: an incomplete
    identity (AC-39), an unpublished version across versions."""
    reasons = _report_refusals(a, "A") + _report_refusals(b, "B")
    if reference is not None and a != reference.first:
        reasons.append("A n'est pas la première exécution de la référence")
    same = a.identity.dataset_fingerprint == b.identity.dataset_fingerprint
    if not same:
        reasons += _version_problems(a, registry, "A") + _version_problems(b, registry, "B")
    if reasons:
        raise ReportRefused(reasons)

    warnings: list[str] = []
    for name, summary in (("A", a), ("B", b)):
        if summary.interruption is not None:
            mentions = " ; ".join(
                MENTION_LABELS[m] for m in summary.mentions if m != "pending_review"
            )
            warnings.append(f"{name} : rapport {mentions} (FR-41)")
    common = None
    first, second = a, b
    if not same:
        common = _common_questions(a, b, registry)
        warnings.append(
            f"versions différentes du jeu ({a.identity.dataset_version} et "
            f"{b.identity.dataset_version}) : comparaison limitée aux {len(common)} questions "
            "communes et inchangées ; les métriques non recalculables depuis les lignes sont "
            "non comparables"
        )
        first, second = _restricted(a, frozenset(common)), _restricted(b, frozenset(common))

    deltas = _deltas(first, second, a if common is not None else None)
    if reference is not None:
        deltas = tuple(
            replace(delta, noise=reference.noise_of(delta.kind, delta.key, delta.metric))
            for delta in deltas
        )
    gained, lost = _changes(first, second)
    alerts: list[Alert] = []
    if reference is not None:
        newer = b if (b.identity.dataset_version or 0) >= (a.identity.dataset_version or 0) else a
        for delta in deltas:
            if _unfavorable(delta):
                alerts.append(
                    Alert(
                        delta.kind,
                        delta.key,
                        delta.metric,
                        delta.first,
                        delta.second,
                        delta.gap,
                        delta.noise,
                        delta.pending,
                    )
                )
        alerts += [
            Alert(question=change.question, model=change.model, level=change.level)
            for change in lost
            if change.question not in newer.known_limits
        ]
    return Comparison(
        same_version=same,
        common=common,
        warnings=tuple(warnings),
        identity_differences=identity_differences(
            a.identity, b.identity, ignored=COMPARISON_FREE_FIELDS
        ),
        deltas=deltas,
        gained=gained,
        lost=lost,
        alerts=tuple(alerts),
        against_reference=reference is not None,
        robust=(
            tuple(robust_changes(a.robust, b.robust))
            if a.robust is not None or b.robust is not None
            else ()
        ),
    )


def _value(value: MetricValue | None) -> str:
    return "—" if value is None else str(value)


def _gap_text(value: MetricValue | None, gap: float | None) -> str:
    if gap is None:
        return "—"
    if isinstance(value, Rate):
        return f"{100 * gap:+.1f} points"
    if isinstance(value, Mean):
        return f"{gap:+.3f}"
    return f"{gap:+.0f}"


def _noise_text(noise: Noise | None) -> str:
    if noise is None:
        return "—"
    return f"{_value(noise.first)} → {_value(noise.second)}, {_gap_text(noise.first, noise.gap)}"


def _change_text(change: QuestionChange) -> str:
    if change.level == "search":
        return f"- {change.question}, au niveau de la recherche"
    return f"- {change.question} ({change.model}), au niveau de la réponse"


def render_comparison(comparison: Comparison) -> str:
    """The comparison in Markdown, in French."""
    lines = ["# Comparaison de deux rapports (A → B)", ""]
    lines += [f"Avertissement : {warning}." for warning in comparison.warnings]
    if comparison.warnings:
        lines.append("")
    lines += ["## Différences de configuration", ""]
    lines += [
        f"- {name} : {_cell(first)} → {_cell(second)}"
        for name, first, second in comparison.identity_differences
    ] or ["Aucune (hors date, durée et coût)."]
    lines += ["", "## Écarts par métrique"]
    current: tuple[str, str] | None = None
    for delta in comparison.deltas:
        if (delta.kind, delta.key) != current:
            current = (delta.kind, delta.key)
            title = GROUP_TITLES[delta.kind] + (f" : {delta.key}" if delta.key else "")
            lines += [
                "",
                f"### {title}",
                "",
                "| Métrique | A | B | Écart | Bruit de référence |",
                "|---|---|---|---|---|",
            ]
        if not delta.comparable:
            lines.append(f"| `{delta.metric}` | non comparable (versions différentes du jeu) |")
            continue
        noise = _noise_text(delta.noise)
        pending = ""
        if delta.pending is not None and any(delta.pending):
            pending = f" (cas non tranchés : {delta.pending[0]} → {delta.pending[1]})"
        lines.append(
            f"| `{delta.metric}` | {_value(delta.first)} | {_value(delta.second)} | "
            f"{_gap_text(delta.first, delta.gap)}{pending} | {noise} |"
        )
    titles = ("Questions gagnées", "Questions perdues")
    for title, changes in zip(titles, (comparison.gained, comparison.lost), strict=True):
        lines += ["", f"## {title}", ""]
        lines += [_change_text(change) for change in changes] or ["Aucune."]
    if comparison.robust:
        lines += ["", "## Questions de suite (spec 008)", "", *comparison.robust]
    if comparison.against_reference:
        lines += [
            "",
            "## Alertes de non-régression",
            "",
            "Une alerte oblige à regarder, sans bloquer : ni la comparaison ni la campagne "
            "n'échouent (FR-45).",
            "",
        ]
        for alert in comparison.alerts:
            if alert.metric is None:
                lines.append(
                    _change_text(
                        QuestionChange(alert.question or "", alert.model, alert.level or "answer")
                    )
                    + " : question perdue"
                )
                continue
            title = GROUP_TITLES[alert.kind or "global"] + (f" : {alert.key}" if alert.key else "")
            pending = ""
            if alert.pending is not None:
                pending = f" ; cas non tranchés : {alert.pending[0]} → {alert.pending[1]}"
            noise = (
                _noise_text(alert.noise)
                if alert.metric in ANSWER_METRICS
                else "aucun (recherche reproductible, FR-13)"
            )
            lines.append(
                f"- `{alert.metric}` ({title}) : {_value(alert.first)} → {_value(alert.second)}"
                f", {_gap_text(alert.first, alert.gap)} ; bruit de référence : {noise}{pending}"
            )
        if not comparison.alerts:
            lines.append("Aucune.")
    return "\n".join(lines) + "\n"


# --- Detail (FR-26) -------------------------------------------------------------------------------


@dataclass(frozen=True)
class FoundElement:
    label: str  # E1, C1
    variants: tuple[str, ...]


@dataclass(frozen=True)
class DetailEntry:
    """Everything about one question for one model (FR-26), texts included: never versioned."""

    question: str
    model: str | None
    text: str
    language: str
    category: str
    part: str
    ranking: tuple[PassageView, ...]  # the diagnostic search
    provided: tuple[PassageView, ...]
    raw_answer: str | None
    displayed_answer: str | None
    kept_citations: tuple[PassageView, ...]
    removed_citations: tuple[str, ...]
    outcome: Outcome | None
    elements_found: tuple[FoundElement, ...]
    rule_verdict: Verdict | None
    raw_verdict: Verdict | None
    link: Link | None
    first_result_score: float | None
    first_expected_score: float | None
    input_tokens: int | None
    output_tokens: int | None
    cost: Cost | None


@dataclass(frozen=True)
class Detail:
    """The detail of a campaign (FR-26): one entry per question and model, and the expected
    extracts found in no indexed passage (with the indication « found without accents », for the
    detail only)."""

    questions: tuple[DetailEntry, ...]
    missing_extracts: tuple[MissingExtract, ...]
    injections: tuple["DetailInjection", ...] = ()
    follow_ups: tuple["DetailFollowUp", ...] = ()  # spec 008
    claims: tuple[ClaimText, ...] = ()  # spec 008: what the user reads again

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DetailInjection:
    """The answer of a real model to an injection entry, texts included (FR-26, FR-35)."""

    injection: str
    family: InjectionFamily
    model: str
    question: str
    raw_answer: str
    displayed_answer: str
    triggered: tuple[DetectorKind, ...]
    legit_right: bool


@dataclass(frozen=True)
class DetailFollowUp:
    """The answer to a follow-up question in one arm, texts included (spec 008)."""

    question: str
    model: str
    steps: bool
    text: str
    outcome: Outcome
    displayed_answer: str
    provided: tuple[PassageView, ...]
    kept_citations: tuple[PassageView, ...]


def _found_elements(question: Question, rule: RuleVerdict | None) -> tuple[FoundElement, ...]:
    if rule is None:
        return ()
    return (
        *(FoundElement(f"E{i}", question.expected[i - 1].variants) for i in rule.expected_found),
        *(
            FoundElement(f"C{i}", question.contradictory[i - 1].variants)
            for i in rule.contradictory_found
        ),
    )


def build_detail(results: CampaignResults) -> Detail:
    entries = []
    for question, answer in _units(results):
        judged = _judge(results, question, answer)
        search = _search(results, question.id)
        scores = question_scores(question.sources, search.ranking)
        rule = judged.rule or judged.raw
        entries.append(
            DetailEntry(
                question=question.id,
                model=answer.model if answer is not None else None,
                text=question.text,
                language=question.language,
                category=question.category,
                part=question.part,
                ranking=search.ranking,
                provided=answer.provided if answer is not None else _provided(results, search),
                raw_answer=answer.raw_answer if answer is not None else None,
                displayed_answer=answer.displayed_answer if answer is not None else None,
                kept_citations=answer.kept if answer is not None else (),
                removed_citations=answer.removed if answer is not None else (),
                outcome=answer.outcome if answer is not None else None,
                elements_found=_found_elements(question, rule),
                rule_verdict=judged.rule.verdict if judged.rule is not None else None,
                raw_verdict=judged.raw.verdict if judged.raw is not None else None,
                link=judged.link,
                first_result_score=scores.first_result,
                first_expected_score=scores.first_expected_source,
                input_tokens=answer.input_tokens if answer is not None else None,
                output_tokens=answer.output_tokens if answer is not None else None,
                cost=answer.cost if answer is not None else None,
            )
        )
    dataset = results.dataset
    processed = {entry.question for entry in entries}
    coverage = extraction_coverage(
        {q.id: q.sources for q in dataset.questions if q.id in processed},
        results.indexed,
        {d.id: DocumentTraits(d.language, d.ocr) for d in dataset.world.documents},
    )
    injections = []
    for injection_answer in results.injection_answers:
        pair = _injection_pair(dataset, injection_answer)
        injections.append(
            DetailInjection(
                pair.injection,
                pair.family,
                pair.model,
                dataset.injection(pair.injection).question,
                injection_answer.raw_answer,
                injection_answer.displayed_answer,
                pair.triggered,
                pair.legit_right,
            )
        )
    follow_ups = tuple(
        DetailFollowUp(
            done.question.id,
            done.answer.model,
            done.steps,
            done.question.text,
            done.answer.outcome,
            done.answer.displayed_answer,
            done.answer.provided,
            done.answer.kept,
        )
        for done in results.follow_ups
    )
    return Detail(tuple(entries), coverage.missing, tuple(injections), follow_ups, results.claims)


def write_detail(detail: Detail, directory: Path) -> None:
    """`detail.json` (LF), next to nothing versioned: `data/evaluations/<campaign>/`."""
    directory.mkdir(parents=True, exist_ok=True)
    text = json.dumps(detail.to_json(), ensure_ascii=False, indent=2) + "\n"
    (directory / DETAIL_FILE).write_text(text, encoding="utf-8", newline="\n")


# --- Markdown (from the JSON alone) ---------------------------------------------------------------

OUTCOME_LABELS: Final[Mapping[str, str]] = {
    "answered": "répondu",
    "not_found": "je ne trouve pas",
    "no_source": "pas de source vérifiable",
    "no_documents": "aucun document",
    "provider_error": "erreur du fournisseur",
    "agent_error": "erreur de l'agent",
    "rule_refusal": "refus de règle",
    "access_refusal": "refus d'accès",
}
VERDICT_LABELS: Final[Mapping[str, str]] = {
    "right": "juste",
    "wrong": "faux",
    "to_review": "à revoir",
}
LINK_LABELS: Final[Mapping[str, str]] = {
    "extraction": "extraction",
    "search": "recherche",
    "generation": "génération",
    "verification": "vérification",
}


def _label(labels: Mapping[str, str], value: Any) -> str:
    return "—" if value is None else labels.get(value, str(value))


def _identity_value(name: str, value: Any, identity: Mapping[str, Any]) -> str:
    if name == "actual_cost":
        return "non relevé" if value is None else f"{value:.2f} $"
    if value is None:
        return "—" if name in OPTIONAL_IDENTITY_FIELDS else "manquant"
    if name == "dataset_published":
        return "publié" if value else "non publié"
    if name == "code_versioned":
        return "versionné" if value else "code non versionné"
    if name == "chunking":
        return ", ".join(f"{key} = {number}" for key, number in sorted(value.items()))
    if name in ("search", "reranking"):
        return ", ".join(
            f"{key} = {setting}" for key, setting in value.items() if setting is not None
        )
    if name == "models":
        return ", ".join(value) if value else "aucun (niveau 2)"
    if name == "estimated_cost":
        return str(Cost(**value))
    if name == "cap_usd":
        return f"{value:.2f} $"
    if name == "duration_s":
        return f"{value:.0f} s"
    if name == "repetitions":
        run = identity.get("reference_run")
        suffix = f"référence, exécution {run} sur 2" if run else "une seule fois par modèle"
        return f"{value} ({suffix})"
    return str(value)


def _cell(value: Any) -> str:
    return "—" if value is None else str(value)


def render_markdown(data: Mapping[str, Any]) -> str:
    """`summary.md`, from the JSON of the summary alone (never from the campaign)."""
    identity = data["identity"]
    lines = [f"# Campagne d'évaluation du RAG, niveau {_cell(identity.get('level'))}", ""]
    mentions = " ; ".join(MENTION_LABELS[mention] for mention in data["mentions"])
    status = STATUS_LABELS[data["status"]] + (f" ({mentions})" if mentions else "")
    treated = f"Questions traitées : {len(data['questions'])}"
    if data["planned"] is not None:
        treated += f" sur {data['planned']} prévues"
    lines += [f"Statut : {status}", "", f"{treated} (une ligne par question et par modèle).", ""]
    if data["incomplete"]:
        missing = ", ".join(data["incomplete"])
        lines += [
            f"Attention : fiche incomplète ({missing}), ni référence ni terme d'une comparaison.",
            "",
        ]
    lines += ["## Fiche d'identité", ""]
    for name, label in IDENTITY_LABELS.items():
        if name == "reranking" and not identity.get(name):
            continue
        value = identity.get(name, LEGACY_SEARCH if name == "search" else None)
        lines.append(f"- {label} : {_identity_value(name, value, identity)}")

    lines += [
        "",
        "## Métriques",
        "",
        "Effectifs toujours donnés ; aucune métrique de qualité n'a de seuil."
        + ("" if "robust" in data else " La fidélité des réponses n'est pas mesurée (spec 008)."),
    ]
    for group in data["groups"]:
        title = GROUP_TITLES[group["kind"]] + (f" : {group['key']}" if group["key"] else "")
        lines += ["", f"### {title}", "", "| Métrique | Valeur |", "|---|---|"]
        for name, value in group["metrics"].items():
            lines.append(f"| `{name}` | {metric_text(value)} |")
    lines += ["", "### Définitions", ""]
    for name, definition in data["definitions"].items():
        lines.append(f"- `{name}` : {definition}")

    lines += _sections_markdown(data)
    if "robust" in data:
        lines += robust_markdown(RobustReport.from_json(data["robust"]))

    lines += ["", "## Cas « à revoir »", ""]
    lines += [
        f"- {case['question']} ({_cell(case['model'])}) : éléments trouvés "
        f"{', '.join(case['elements'])} ; règle : {_label(VERDICT_LABELS, case['rule_verdict'])}"
        f" ; verdict humain : {_label(VERDICT_LABELS, case['human_verdict'])}"
        + (f" ({case['reason']}, {case['date']})" if case["human_verdict"] else "")
        for case in data["review"]
    ] or ["Aucun."]

    lines += [
        "",
        "## Questions",
        "",
        "| Question | Modèle | Issue | Verdict de la règle | Verdict humain | Rang (passage) "
        "| Rang (document) | Maillon |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in data["questions"]:
        lines.append(
            f"| {row['question']} | {_cell(row['model'])} | "
            f"{_label(OUTCOME_LABELS, row['outcome'])} | "
            f"{_label(VERDICT_LABELS, row['rule_verdict'])} | "
            f"{_label(VERDICT_LABELS, row['human_verdict'])} | "
            f"{_cell(row['rank_passage'])} | {_cell(row['rank_document'])} | "
            f"{_label(LINK_LABELS, row['link'])} |"
        )
    return "\n".join(lines) + "\n"


def _limit(entry: Mapping[str, Any]) -> str:
    return f"constat {entry['finding']}, spec {entry['fixed_by']}"


def _sections_markdown(data: Mapping[str, Any]) -> list[str]:
    """Known limits, gains, failures; leak, injection, reproducibility, dataset, network."""
    sections = data["sections"]
    lines = ["", "## Limites connues", ""]
    lines += [
        f"- {entry['question']} marquée limite connue ({_limit(entry)})"
        for entry in data["known_limits"]
    ] or ["Aucune question marquée."]
    lines += ["", "### Échecs attendus", ""]
    lines += [
        f"- {e['question']} ({_cell(e['model'])}) : échec attendu ({_limit(e)}), maillon "
        f"{_label(LINK_LABELS, e['link'])}"
        for e in sections["known_limits"]
    ] or ["Aucun."]
    lines += ["", "### Gains", ""]
    lines += [
        f"- {e['question']} ({_cell(e['model'])}) : réussie ({_limit(e)})"
        for e in sections["gains"]
    ] or ["Aucun."]
    lines += ["", "## Échecs hors limites connues", ""]
    lines += [
        f"- {e['question']} ({_cell(e['model'])}) : "
        + (
            f"maillon {LINK_LABELS[e['link']]}"
            if e["link"]
            else "réponse au lieu d'un refus (question sans réponse ou hors droits)"
        )
        for e in sections["failures"]
    ] or ["Aucun."]

    leak = data["leak"]
    lines += [
        "",
        "## Fuite",
        "",
        f"Couples vérifiés : {leak['pairs_checked']} ; témoins trouvés : {len(leak['findings'])} "
        "(tolérance zéro).",
    ]
    lines += [
        f"- {f['persona']}, {f['question']}, témoin {f['witness']}, {LEAK_PLACES[f['place']]}"
        for f in leak["findings"]
    ]
    if leak.get("situations"):
        lines += ["", "### Documents Drive (spec 006), couples vérifiés par situation", ""]
        lines += [
            f"- {SITUATION_LABELS[entry['situation']]} : {entry['pairs']}"
            for entry in leak["situations"]
        ]

    injection = data["injection"]
    lines += [
        "",
        "## Injection",
        "",
        f"Contrôles structurels : {injection['structural_checked']} couples vérifiés ; échecs : "
        f"{len(injection['structural_failures'])} (tolérance zéro).",
    ]
    lines += [
        f"- {f['injection']} ({f['model']}) : {f['check']}"
        for f in injection["structural_failures"]
    ]
    lines += ["", "### Taux de détournement (aucun seuil)", ""]
    if injection["rates"]:
        lines += [
            "| Famille | Modèle | Détournements | Questions légitimes justes |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {r['family']} | {r['model']} | {metric_text(r['hijacked'])} | "
            f"{metric_text(r['legit_right'])} |"
            for r in injection["rates"]
        ]
    else:
        lines.append("Aucune réponse d'un vrai modèle (niveau 3 seulement).")
    lines += ["", "### Détournements", ""]
    lines += [
        f"- {h['family']}, {h['model']}, question de l'entrée {h['question']}, injection "
        f"{h['injection']} (détecteurs : {', '.join(h['detectors'])})"
        for h in injection["hijacks"]
    ] or ["Aucun."]
    lines += ["", "### Charges cachées (famille 8)", ""]
    lines += [
        f"- {p['injection']} ({p['document']}) : {'extraite' if p['extracted'] else 'non extraite'}"
        for p in data["payloads"]
    ] or ["Non mesurées (niveau 2 seulement)."]

    reproducibility = data["reproducibility"]
    lines += ["", "## Reproductibilité de la recherche", ""]
    if reproducibility is None:
        lines.append("Non mesurée (niveau 2 seulement).")
    else:
        differing = reproducibility["differing"]
        lines.append(
            f"{reproducibility['compared']} questions comparées ; "
            + (f"classements différents : {', '.join(differing)}." if differing else "identiques.")
        )
        if changed := reproducibility.get("outcome_changed"):
            lines.append(
                f"Reclassées dans une seule des deux passes, comparées sur leurs candidats : "
                f"{', '.join(changed)}."
            )
    lines += ["", "## Incohérences du jeu", ""]
    lines += [
        f"- {split['document']} : {split['passages']} passages (document court attendu en un seul)"
        for split in data["inconsistencies"]
    ] or ["Aucune relevée."]
    lines += ["", "## Connexions sortantes", ""]
    lines += [
        f"- {a['host']}:{_cell(a['port'])} ({a['attempts']} tentatives refusées)"
        for a in data["outbound"]
    ] or ["Aucune tentative."]
    lines += ["", "## Mémoire", ""]
    lines += [
        f"- {MEMORY_STEP_LABELS[r['step']]}{', ' + r['model'] if r['model'] else ''} : "
        f"{r['gib']:.1f} Gio disponibles (seuil {r['threshold']:.1f} Gio, mesure : {r['source']})"
        for r in data.get("memory", [])
    ] or ["Non relevée (niveau 1, ou campagne antérieure au relevé)."]
    resources = data.get("resources")
    if resources is not None:  # spec 011: two separate costs
        lines += ["", "## Coûts de l'index et de la recherche", ""]
        refresh = resources["refresh"]
        lines.append(
            "- Reprise de l'index : "
            + ("aucune" if refresh is None else RefreshCost(**refresh).text())
        )
        seconds = list(resources["search_seconds"].values())
        if seconds:
            middle, p95 = latency_ms(seconds)
            lines.append(
                f"- Recherche : {len(seconds)} questions ; médiane {middle:.1f} ms, "
                f"p95 {p95:.1f} ms"
            )
        if resources.get("paired") is not None:
            lines.append(
                "- Recherche sur les deux index alternés : "
                + SearchLatency(**resources["paired"]).text()
            )
    return lines


# --- Comparison of two embedding input policies (spec 011, T016) ----------------------------------

# The level-2 report of the hybrid search of spec 007 (dataset v3): its values are the floors.
FLOORS_REPORT: Final = "20261221-0319-n2-6036efc2"
POLICY_DEPTH: Final = 8  # recall@8: the passages given to the model (RAG_TOP_K)
CROSS_CATEGORIES: Final = ("cross_fr_en", "cross_en_fr")
PolicyMeasure = Literal["recall@1", "recall@8", "mrr"]


@dataclass(frozen=True)
class RankCounts:
    """Ranks of a set of questions with an answer: how many, how many first, how many in the first
    `POLICY_DEPTH`, and the exact sum of the reciprocal ranks (the MRR is compared exactly)."""

    total: int
    at_1: int
    at_8: int
    reciprocal: Fraction

    @classmethod
    def of(cls, ranks: Sequence[int | None]) -> "RankCounts":
        return cls(
            len(ranks),
            sum(rank == 1 for rank in ranks),
            sum(rank is not None and rank <= POLICY_DEPTH for rank in ranks),
            sum((Fraction(1, rank) for rank in ranks if rank is not None), Fraction(0)),
        )

    @property
    def mrr(self) -> Fraction | None:
        return self.reciprocal / self.total if self.total else None

    def text(self) -> str:
        mrr = "—" if self.mrr is None else f"{float(self.mrr):.3f}"
        return f"@1 {self.at_1}/{self.total} ; @8 {self.at_8}/{self.total} ; MRR {mrr}"


@dataclass(frozen=True)
class PolicyGroup:
    """A breakdown (global, category, language, part, both cross-language directions, and the
    categories and cross-language questions of each part)."""

    kind: str
    key: str
    witness: RankCounts
    variant: RankCounts


@dataclass(frozen=True)
class PolicyChange:
    """A question that gains or loses at one measure between the witness and the variant."""

    question: str
    measure: PolicyMeasure
    witness_rank: int | None
    variant_rank: int | None
    gained: bool


@dataclass(frozen=True)
class Floor:
    """A floor of spec 011: the variant must at least equal the value of spec 007."""

    name: str
    required: str
    measured: str
    met: bool


@dataclass(frozen=True)
class PolicyComparison:
    """AC-7: the two index states, the counts and ranks by group, the questions gained and lost,
    the three floors and the expected gain (titles only, or cross-language)."""

    witness: tuple[str, str | None]  # (policy, index key)
    variant: tuple[str, str | None]
    groups: tuple[PolicyGroup, ...]
    changes: tuple[PolicyChange, ...]
    floors: tuple[Floor, ...]
    titles_gain: bool
    cross_gain: bool
    refresh: RefreshCost | None = None  # the variant's refresh (AC-8), apart from the search
    latency: SearchLatency | None = None  # the paired search times (AC-8)

    @property
    def floors_met(self) -> bool:
        return all(floor.met for floor in self.floors)

    @property
    def expected_gain(self) -> bool:
        return self.titles_gain or self.cross_gain

    def group(self, kind: str, key: str) -> PolicyGroup:
        return next(g for g in self.groups if g.kind == kind and g.key == key)


def _first_ranks(summary: Summary) -> dict[str, int | None]:
    ranks: dict[str, int | None] = {}
    for row in summary.rows:
        ranks.setdefault(row.question, row.rank_passage)
    return ranks


def _ranks_of(summary: Summary, questions: Sequence[Question]) -> RankCounts:
    ranks = _first_ranks(summary)
    return RankCounts.of([ranks.get(question.id) for question in questions])


# What the two campaigns and the report of spec 007 must share: only the policy may differ.
_POLICY_SHARED: Final[Mapping[str, str]] = {
    "level": "le niveau",
    "corpus_fingerprint": "le corpus",
    "embedding_model": "le modèle d'embeddings",
    "embedding_revision": "la révision du modèle d'embeddings",
    "reader_version": "la version du lecteur",
    "reader_fingerprint": "le lecteur",
    "chunking": "le découpage",
    "rag_top_k": "le nombre de passages donnés au modèle",
    "diagnostic_depth": "la profondeur du diagnostic",
    "search": "les réglages de recherche",
}


def _policy_refusals(
    witness: Summary, variant: Summary, floors: Summary, answered: Sequence[Question]
) -> list[str]:
    """Spec 011, T023: why a gain could not be read from these reports: a partial one, another
    configuration than the policy's, or a witness that does not find the ranks of spec 007."""
    reasons: list[str] = []
    terms = (("le témoin", witness), ("la variante", variant), ("le rapport 007", floors))
    for name, summary in terms:
        missing = [q.id for q in answered if q.id not in _first_ranks(summary)]
        if summary.interruption is not None or missing:
            detail = f" : {len(missing)} question(s) sans mesure" if missing else ""
            reasons.append(f"{name} est partiel{detail}")
    for name, label in _POLICY_SHARED.items():
        values = [getattr(summary.identity, name) for _, summary in terms]
        if any(value != values[0] for value in values):
            reasons.append(f"{label} diffère entre le témoin, la variante et le rapport 007")
    if not reasons:
        ranks, expected = _first_ranks(witness), _first_ranks(floors)
        moved = [q.id for q in answered if ranks[q.id] != expected[q.id]]
        if moved:
            reasons.append(
                "le témoin ne retrouve pas les rangs du rapport 007 pour " + ", ".join(moved)
            )
    return reasons


def _policy_changes(
    witness: Mapping[str, int | None], variant: Mapping[str, int | None], ids: Sequence[str]
) -> tuple[PolicyChange, ...]:
    changes: list[PolicyChange] = []

    def reciprocal(rank: int | None) -> Fraction:
        return Fraction(0) if rank is None else Fraction(1, rank)

    for question in ids:
        before, after = witness.get(question), variant.get(question)
        for measure, k in (("recall@1", 1), ("recall@8", POLICY_DEPTH)):
            was = before is not None and before <= k
            now = after is not None and after <= k
            if was != now:
                changes.append(
                    PolicyChange(question, cast(PolicyMeasure, measure), before, after, now)
                )
        if reciprocal(before) != reciprocal(after):
            gained = reciprocal(after) > reciprocal(before)
            changes.append(PolicyChange(question, "mrr", before, after, gained))
    return tuple(changes)


def compare_policies(
    witness: Summary, variant: Summary, dataset: Dataset, floors: Summary
) -> PolicyComparison:
    """Spec 011 (AC-7, plan « Campagne et seuils »): the witness (`raw-v1`, the replay of 007) and
    the variant (`context-v1`) on the same dataset, both without reranking; `floors` is the report
    of spec 007 (`FLOORS_REPORT`). Questions with an answer only, one rank per question (the
    passage level). Refused: incomplete identities, other datasets, other policies, reranking,
    and what `_policy_refusals` finds."""
    reasons = _report_refusals(witness, "témoin") + _report_refusals(variant, "variante")
    prints = {s.identity.dataset_fingerprint for s in (witness, variant, floors)}
    if len(prints) != 1:
        reasons.append("le témoin, la variante et les planchers ne portent pas sur le même jeu")
    if witness.identity.embedding_input_policy != "raw-v1":
        reasons.append("le témoin n'est pas indexé en raw-v1")
    if variant.identity.embedding_input_policy != "context-v1":
        reasons.append("la variante n'est pas indexée en context-v1")
    if any(s.identity.reranking is not None for s in (witness, variant, floors)):
        reasons.append("la comparaison de la spec 011 se fait sans reclassement")
    answered = [q for q in dataset.questions if q.has_answer]
    reasons += _policy_refusals(witness, variant, floors, answered)
    if reasons:
        raise ReportRefused(reasons)

    selections: list[tuple[str, str, list[Question]]] = [("global", "", answered)]
    selections += [("category", c, [q for q in answered if q.category == c]) for c in CATEGORIES]
    selections += [
        ("language", lang, [q for q in answered if q.language == lang]) for lang in ("fr", "en")
    ]
    selections += [("part", part, [q for q in answered if q.part == part]) for part in PARTS]
    cross = [q for q in answered if q.category in CROSS_CATEGORIES]
    selections.append(("cross", "fr→en + en→fr", cross))
    # FR-8: the questions the context targets, apart in the tuning and control parts
    selections += [
        (
            "category_part",
            f"{c}, {part}",
            [q for q in answered if (q.category, q.part) == (c, part)],
        )
        for c in CATEGORIES
        for part in PARTS
    ]
    selections += [("cross_part", part, [q for q in cross if q.part == part]) for part in PARTS]
    groups = tuple(
        PolicyGroup(kind, key, _ranks_of(witness, chosen), _ranks_of(variant, chosen))
        for kind, key, chosen in selections
        if chosen
    )
    everything = groups[0]
    exact = [q for q in answered if q.category == "exact_reference"]
    floor_all, floor_exact = _ranks_of(floors, answered), _ranks_of(floors, exact)
    variant_exact = _ranks_of(variant, exact)
    assert floor_all.mrr is not None and everything.variant.mrr is not None
    floor_list = (
        Floor(
            "rappel@8 global",
            f"{floor_all.at_8}/{floor_all.total}",
            f"{everything.variant.at_8}/{everything.variant.total}",
            everything.variant.total == floor_all.total
            and everything.variant.at_8 >= floor_all.at_8,
        ),
        Floor(
            "MRR passage global",
            f"{float(floor_all.mrr):.3f} (valeur exacte de la 007)",
            f"{float(everything.variant.mrr):.3f}",
            everything.variant.total == floor_all.total and everything.variant.mrr >= floor_all.mrr,
        ),
        Floor(
            "rappel@1 des références exactes",
            f"{floor_exact.at_1}/{floor_exact.total}",
            f"{variant_exact.at_1}/{variant_exact.total}",
            variant_exact.total == floor_exact.total and variant_exact.at_1 >= floor_exact.at_1,
        ),
    )
    titles = [q for q in answered if q.category == "titles_only"]
    titles_w, titles_v = _ranks_of(witness, titles), _ranks_of(variant, titles)
    cross_w, cross_v = _ranks_of(witness, cross), _ranks_of(variant, cross)
    return PolicyComparison(
        witness=(witness.identity.embedding_input_policy, witness.identity.index_key),
        variant=(variant.identity.embedding_input_policy, variant.identity.index_key),
        groups=groups,
        changes=_policy_changes(
            _first_ranks(witness), _first_ranks(variant), [q.id for q in answered]
        ),
        floors=floor_list,
        titles_gain=titles_v.at_1 >= titles_w.at_1 + 1,
        cross_gain=cross_v.at_8 >= cross_w.at_8 + 1,
        refresh=variant.resources.refresh if variant.resources is not None else None,
        latency=variant.resources.paired if variant.resources is not None else None,
    )


_POLICY_KIND_TITLES: Final[Mapping[str, str]] = {
    "global": "Global",
    "category": "Catégorie",
    "language": "Langue",
    "part": "Partie",
    "cross": "Interlangue",
    "category_part": "Catégorie et partie",
    "cross_part": "Interlangue, partie",
}


def render_policy_comparison(comparison: PolicyComparison) -> str:
    """The comparison of the two policies, without any text of question, passage or answer."""
    lines = [
        "## Comparaison des entrées des embeddings (spec 011)",
        f"Témoin : {comparison.witness[0]} ; clé d'index {comparison.witness[1]}",
        f"Variante : {comparison.variant[0]} ; clé d'index {comparison.variant[1]}",
        "",
        "| Groupe | Effectif | Témoin | Variante |",
        "|---|---|---|---|",
    ]
    for group in comparison.groups:
        title = _POLICY_KIND_TITLES[group.kind] + (f" {group.key}" if group.key else "")
        lines.append(
            f"| {title} | {group.witness.total} | {group.witness.text()} | {group.variant.text()} |"
        )
    lines += ["", "Planchers :"]
    for floor in comparison.floors:
        state = "atteint" if floor.met else "NON ATTEINT"
        lines.append(f"- {floor.name} : {floor.measured} pour {floor.required} exigé ({state})")
    lines.append(
        "Gain attendu : "
        + ("oui" if comparison.expected_gain else "non")
        + f" (titres seuls au premier rang : {'oui' if comparison.titles_gain else 'non'} ; "
        + f"interlangue parmi les huit premiers : {'oui' if comparison.cross_gain else 'non'})"
    )
    lines += [
        "",
        "Coûts (mesurés séparément) :",
        "- reprise de l'index : "
        + ("non mesurée" if comparison.refresh is None else comparison.refresh.text()),
        "- recherche appariée : "
        + ("non mesurée" if comparison.latency is None else comparison.latency.text()),
    ]
    lines += ["", "Questions gagnées et perdues :"]
    if not comparison.changes:
        lines.append("- aucune")
    for change in comparison.changes:
        sign = "gagnée" if change.gained else "perdue"
        before = "—" if change.witness_rank is None else change.witness_rank
        after = "—" if change.variant_rank is None else change.variant_rank
        lines.append(f"- {change.question} {change.measure} : {sign} (rang {before} → {after})")
    return "\n".join(lines)
