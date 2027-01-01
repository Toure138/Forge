"""What decides whether a campaign may start (spec 005, phase 6; ADR-0006; plan « Où tournent les
campagnes, et la garantie de ne jamais toucher forge », « Seuils de mémoire », « Annonce, accord,
plafond »).

- **Database** (FR-12, AC-10): a level 1 campaign runs on `forge_test` (it is a test), levels 2
  and 3 on `forge_eval`, whose URLs are the three `TEST_DATABASE_*` URLs with the database
  replaced (`eval_database_urls`: no new environment variable). `campaign_database_guard` refuses
  any other database, `forge` (the developer's) first of all, before any connection: it decides on
  the names alone.
- **Real levels never run under pytest** (AC-34, AC-49; ADR-0006, decision 3):
  `refuse_real_levels_under_pytest` refuses levels 2 and 3 when `PYTEST_CURRENT_TEST` is set,
  first of all; no `RUN_*` marker opens them.
- **Announcement and consent** (FR-37, FR-38, AC-35, AC-49): `plan_campaign` turns a request
  (level, named models, cap, reference rank) into a `CampaignPlan`; its models are `LLM_MODEL`
  (Claude) and the first `ollama:` entry not retired (`default_models`), plus the models the user
  names (Gemini and OpenAI only then). `announce` says what the campaign will do (questions,
  repetitions, models and their state, index, duration, memory, Ollama, cost by model) and gives
  the `confirmation_code`: the first 8 hexadecimal characters of the SHA-256 of the canonical plan
  (level, models, cap, dataset fingerprint, index key, reference rank, day). No key of `.env` is in
  the plan: a configured provider key is never consent. `launch` starts the campaign only with the
  code of this very plan; the agent never gives it itself (`CLAUDE.md`, decision Q7).
- **Cost cap** (FR-39, AC-36): `CostCap.before_call` stops BEFORE the call whose prudent estimate
  (`prudent_estimate`: prompt characters / 3, largest output observed or 2,000) would make the
  spending exceed the cap (5 $ by default): within the estimation error of one call.
- **Memory and Ollama** (FR-40, AC-37): `available_memory_gib` reads the available memory without
  `psutil` (`GlobalMemoryStatusEx` under Windows, `MemAvailable` under Linux); `require_memory`
  refuses a step under its threshold (`MEMORY_THRESHOLDS`); `loaded_ollama_models` asks
  `GET /api/ps` on the loopback and `require_ollama_idle` refuses a real indexing while a model is
  loaded (Ollama that does not answer has nothing loaded).

Nothing here connects to a database, builds a model or reads `.env`: the inputs are given.
"""

import ctypes
import hashlib
import ipaddress
import json
import math
import os
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from types import TracebackType
from typing import Final, Literal

import httpx
from langchain_core.messages import BaseMessage
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.agents.rag.calculating import ATTEMPTS
from app.core.config import Settings
from app.core.llm.catalog import PLATFORM_CATALOG, Catalog, ModelEntry, Provider, model_status
from app.ingestion.embedding_input import EmbeddingInputPolicy
from app.ingestion.rerank_service import MODEL_ID, MODEL_REVISION
from app.services.rerank import CANDIDATE_LIMIT
from tests.evaluations.dataset import Dataset, VersionStatus
from tests.evaluations.metrics import Cost, estimated_cost

EVAL_DATABASE: Final = "forge_eval"
TEST_DATABASE: Final = "forge_test"
# The URLs a campaign uses: the variables read by the test helpers (`tests/conftest.py`), which a
# campaign of level 2 or 3 sets to the URLs of `forge_eval` in its own process.
TEST_DATABASE_VARS: Final = (
    "TEST_DATABASE_URL",
    "TEST_DATABASE_OWNER_URL",
    "TEST_DATABASE_WORKER_URL",
)
LEVELS: Final = (1, 2, 3)
REAL_LEVELS: Final = (2, 3)


class CampaignRefused(Exception):
    """A campaign may not start (or go on); the message, in French, says why."""


class DatabaseRefused(CampaignRefused):
    """A URL of the campaign does not name its database (FR-12)."""


def expected_database(level: int) -> str:
    if level not in LEVELS:
        raise ValueError(f"unknown campaign level {level!r} (levels: 1, 2, 3)")
    return TEST_DATABASE if level == 1 else EVAL_DATABASE


def _database_of(url: str) -> str | None:
    try:
        return make_url(url).database
    except ArgumentError:
        return None


def campaign_database_guard(level: int, urls: Mapping[str, str]) -> None:
    """FR-12, AC-10: every URL in `urls` ({variable: URL}) must name `forge_test` at level 1 and
    `forge_eval` at levels 2 and 3. Called before any connection and before each `TRUNCATE`; it
    reads the names only (never a password in its message)."""
    expected = expected_database(level)
    if not urls:
        raise DatabaseRefused(
            f"Campagne de niveau {level} refusée : aucune URL de base donnée "
            f"(la base « {expected} » est exigée)."
        )
    wrong = []
    for var, url in urls.items():
        database = _database_of(url)
        if database != expected:
            shown = "illisible" if database is None else f"« {database} »"
            wrong.append(f"{var} désigne la base {shown}")
    if wrong:
        raise DatabaseRefused(
            f"Campagne de niveau {level} refusée avant toute connexion : seule la base "
            f"« {expected} » est permise ({'; '.join(wrong)}). Une campagne ne touche jamais "
            "la base du développement (FR-12)."
        )


def eval_database_urls(test_urls: Mapping[str, str]) -> dict[str, str]:
    """The URLs of `forge_eval`: each `TEST_DATABASE_*` URL of `test_urls` with its database
    replaced (`make_url(...).set(database="forge_eval")`); same roles, passwords, host and port."""
    missing = [var for var in TEST_DATABASE_VARS if not test_urls.get(var)]
    if missing:
        raise DatabaseRefused(
            f"URL de test absente : {', '.join(missing)} (fichier .env à la racine du dépôt ; "
            "les URL de « forge_eval » s'en déduisent)."
        )
    derived = {}
    for var in TEST_DATABASE_VARS:
        try:
            url = make_url(test_urls[var])
        except ArgumentError:
            raise DatabaseRefused(f"{var} : URL illisible.") from None
        derived[var] = url.set(database=EVAL_DATABASE).render_as_string(hide_password=False)
    return derived


def refuse_real_levels_under_pytest(level: int, environ: Mapping[str, str] | None = None) -> None:
    """AC-34: levels 2 and 3 are never run by `pytest` (hence never by `check.ps1`): refused when
    `PYTEST_CURRENT_TEST` is in `environ` (the process environment by default). No `RUN_*` variable
    changes it. Called first, before any other action of the command."""
    expected_database(level)  # an unknown level is an error
    environment = os.environ if environ is None else environ
    if level in REAL_LEVELS and "PYTEST_CURRENT_TEST" in environment:
        raise CampaignRefused(
            f"Campagne de niveau {level} refusée : elle ne tourne jamais sous pytest "
            "(PYTEST_CURRENT_TEST est défini), aucun marqueur RUN_* ne l'ouvre. Seul le niveau 1 "
            "est un test (ADR-0006)."
        )


# --- Plan of a campaign and its confirmation code (FR-37, FR-38) ----------------------------------

DEFAULT_CAP_USD: Final = 5.0  # FR-39: per campaign, all models together
REFERENCE_RUNS: Final = (1, 2)
# What the user may name with `--models`, besides a catalog id: the provider of the model.
MODEL_ALIASES: Final[Mapping[str, Provider]] = {
    "claude": "anthropic",
    "local": "ollama",
    "gemini": "google_genai",
    "openai": "openai",
}


@dataclass(frozen=True)
class RerankSettings:
    """The reranking configuration recorded in a plan and a report."""

    model: str
    revision: str
    candidates: int
    timeout_seconds: float
    minimum_memory_gib: float | None = None


POLICY_WITHOUT_RERANK: Final = (
    "La comparaison de la spec 011 garde le reclassement désactivé : --rerank ne se combine pas "
    "avec --policy context-v1."
)
POLICY_LABELS: Final[dict[str, str]] = {
    "raw-v1": "raw-v1 (texte du passage seul, témoin de la 007)",
    "context-v1": "context-v1 (nom du document et titres en tête du passage)",
}


@dataclass(frozen=True)
class CampaignRequest:
    """What the user asks for: `plan --level 2|3 [--models …] [--cap …] [--reference 1|2]`."""

    level: int
    models: tuple[str, ...] = ()  # named models: aliases (`MODEL_ALIASES`) or catalog ids
    cap_usd: float = DEFAULT_CAP_USD
    reference_run: int | None = None
    rerank: bool = False
    # spec 011: the input of the passages' vectors (`--policy`); `raw-v1` is the witness of 007
    embedding_input_policy: EmbeddingInputPolicy = "raw-v1"


JUDGE_MAX_CLAIMS: Final = 120  # per campaign: what bounds the cost of the judge
JUDGE_INPUT_TOKENS: Final = 1_200  # a claim, the passages it cites, the instructions
JUDGE_OUTPUT_TOKENS: Final = 200


@dataclass(frozen=True)
class RobustSettings:
    """Spec 008: the campaign plays the steps of the agent and its follow-up questions, and has
    the answers judged. It enters the plan, so the code the user gives covers it."""

    follow_ups: str  # the fingerprint of `follow_ups.toml`
    judge: str  # a catalog id
    max_claims: int = JUDGE_MAX_CLAIMS


def plays_steps(entry: ModelEntry, robust: "RobustSettings | None") -> bool:
    """Whether `entry` answers with the steps in phase B: they search texts that no phase A could
    embed, so bge-m3 stays loaded, which ADR-0006 forbids beside the local chat model."""
    return robust is not None and entry.provider != "ollama"


@dataclass(frozen=True)
class CampaignPlan:
    """The parameters the user consents to: their canonical form makes the confirmation code.
    Never a key, nor anything else read from `.env` besides the default model."""

    level: int
    models: tuple[str, ...]  # catalog ids, in the order of the campaign
    cap_usd: float
    dataset_fingerprint: str
    index_key: str
    reference_run: int | None
    day: date
    reranking: RerankSettings | None = None
    embedding_input_policy: EmbeddingInputPolicy = "raw-v1"
    robust: RobustSettings | None = None

    def canonical(self) -> str:
        return json.dumps(
            {
                "level": self.level,
                "models": list(self.models),
                "cap_usd": self.cap_usd,
                "dataset_fingerprint": self.dataset_fingerprint,
                "index_key": self.index_key,
                "reference_run": self.reference_run,
                "day": self.day.isoformat(),
                **({"reranking": asdict(self.reranking)} if self.reranking is not None else {}),
                # spec 011: only a non-default policy enters, so the codes of 007 stay the same
                **(
                    {"embedding_input_policy": self.embedding_input_policy}
                    if self.embedding_input_policy != "raw-v1"
                    else {}
                ),
                **({"robust": asdict(self.robust)} if self.robust is not None else {}),
            },
            sort_keys=True,
            separators=(",", ":"),
        )


def confirmation_code(plan: CampaignPlan) -> str:
    """FR-38: the first 8 hexadecimal characters of the SHA-256 of the canonical plan. Not a
    secret: it ties the consent to these parameters, on this day."""
    return hashlib.sha256(plan.canonical().encode("utf-8")).hexdigest()[:8]


def _first_of(provider: Provider, catalog: Catalog) -> ModelEntry | None:
    return next((e for e in catalog.entries if e.provider == provider and not e.retired), None)


def default_models(
    settings: Settings, catalog: Catalog = PLATFORM_CATALOG
) -> tuple[ModelEntry, ...]:
    """FR-37, AC-49: `LLM_MODEL` (Claude, the platform default) and the first `ollama:` entry of
    the catalog that is not retired."""
    models = [catalog.require(settings.llm_model)]
    local = _first_of("ollama", catalog)
    if local is not None and local not in models:
        models.append(local)
    return tuple(models)


def _named_model(name: str, settings: Settings, catalog: Catalog) -> ModelEntry:
    entry = catalog.get(name)
    if entry is not None:
        if entry.retired:
            raise CampaignRefused(f"Modèle {entry.id} : retiré du catalogue, il n'est plus évalué.")
        return entry
    provider = MODEL_ALIASES.get(name.strip().lower())
    if provider is None:
        raise CampaignRefused(
            f"Modèle inconnu : « {name} » (noms : {', '.join(MODEL_ALIASES)}, ou un identifiant du "
            f"catalogue : {', '.join(e.id for e in catalog.entries if not e.retired)})."
        )
    default = catalog.get(settings.llm_model)
    if provider == "anthropic" and default is not None and default.provider == provider:
        return default
    found = _first_of(provider, catalog)
    if found is None:
        raise CampaignRefused(f"Modèle « {name} » : aucune entrée non retirée dans le catalogue.")
    return found


def plan_campaign(
    request: CampaignRequest,
    *,
    settings: Settings,
    catalog: Catalog = PLATFORM_CATALOG,
    dataset_fingerprint: str,
    index_key: str,
    today: date,
    robust: RobustSettings | None = None,
) -> CampaignPlan:
    """The plan of a campaign of level 2 or 3 (FR-37): level 2 has no chat model; level 3 has the
    default models plus the named ones, each once. Raises `CampaignRefused` for a request that
    cannot be planned (level, unknown or retired model, reference rank, cap)."""
    level = request.level
    if level not in REAL_LEVELS:
        raise CampaignRefused(
            f"Niveau {level} : seuls les niveaux 2 et 3 s'annoncent (le niveau 1 se lance par "
            "`run --level 1`, sans accord)."
        )
    if not (math.isfinite(request.cap_usd) and request.cap_usd > 0):
        raise CampaignRefused(f"Plafond invalide : {request.cap_usd} (un montant positif en $).")
    if request.rerank and level != 2:
        raise CampaignRefused("Le reclassement réel (--rerank) est réservé au niveau 2.")
    if request.rerank and request.embedding_input_policy != "raw-v1":
        raise CampaignRefused(POLICY_WITHOUT_RERANK)
    if level == 2:
        if request.models:
            raise CampaignRefused(
                "Une campagne de niveau 2 n'appelle aucun modèle de conversation : "
                f"--models ({', '.join(request.models)}) est réservé au niveau 3."
            )
        if request.reference_run is not None:
            raise CampaignRefused("La référence (--reference) est une campagne de niveau 3.")
        models: tuple[str, ...] = ()
    else:
        if request.reference_run not in (None, *REFERENCE_RUNS):
            raise CampaignRefused(
                f"Rang de référence invalide : {request.reference_run} (1 ou 2, FR-13)."
            )
        entries = list(default_models(settings, catalog))
        for name in request.models:
            entry = _named_model(name, settings, catalog)
            if entry not in entries:
                entries.append(entry)
        models = tuple(entry.id for entry in entries)
    return CampaignPlan(
        level=level,
        models=models,
        cap_usd=float(request.cap_usd),
        dataset_fingerprint=dataset_fingerprint,
        index_key=index_key,
        reference_run=request.reference_run,
        day=today,
        reranking=(
            RerankSettings(
                MODEL_ID.rsplit("@", 1)[0],
                MODEL_REVISION,
                CANDIDATE_LIMIT,
                settings.rerank_timeout_seconds,
                MEMORY_THRESHOLDS["reranking"],
            )
            if request.rerank
            else None
        ),
        embedding_input_policy=request.embedding_input_policy,
        robust=robust if level == 3 else None,
    )


# --- Inputs of the announcement (computed by phase 7; injected in the tests) ----------------------

ReadingKind = Literal["text_pdf", "scan", "other"]
MemoryStep = Literal[
    "real_reading",
    "vectors_only",
    "replayed",
    "reranking",
    "remote_model",
    "remote_with_search",
    "local_model",
]
RERANK_MEASURED_PEAK_GIB: Final = 3.20  # 010-T019, pinned BAAI, before the 1 GiB reserve.

# Plan « Seuils de mémoire »: available memory needed before each step, in GiB (spec 004 measures).
MEMORY_THRESHOLDS: Final[Mapping[MemoryStep, float]] = {
    "real_reading": 4.0,  # phase A, Docling and bge-m3 loaded together (T073, T080 of 004)
    "vectors_only": 2.5,  # phase A, reading replayed, vectors to compute: bge-m3 alone (T037-T038)
    "replayed": 1.0,  # phase A entirely replayed: no model loaded (T001: API and worker + margin)
    "reranking": round(RERANK_MEASURED_PEAK_GIB + 1.0, 2),
    "remote_model": 1.0,  # phase B with a remote model: no model loaded
    "remote_with_search": 2.5,  # phase B, spec 008: bge-m3 alone, for the rewritten questions
    "local_model": 3.5,  # phase B with the local model: deduced (T001), to confirm (R3)
}
MEMORY_STEP_LABELS: Final[Mapping[MemoryStep, str]] = {
    "real_reading": "phase A avec lecture réelle (Docling et bge-m3 chargés ensemble)",
    "vectors_only": "phase A avec lecture rejouée et vecteurs à calculer (bge-m3 seul)",
    "replayed": "phase A entièrement rejouée (aucun modèle chargé)",
    "reranking": "phase A rejouée avec le reclasseur local",
    "remote_model": "phase B avec un modèle distant",
    "remote_with_search": "phase B avec un modèle distant et bge-m3 (questions reformulées)",
    "local_model": "phase B avec le modèle local (seuil mesuré sur ce poste)",
}

# Durations of spec 004 (T080), used when nothing was measured: reading, start of the service.
TEXT_PDF_SECONDS_PER_PAGE: Final = 4.7
SCAN_SECONDS: Final = 40.0
OTHER_FORMAT_SECONDS: Final = 3.0
SERVICE_START_SECONDS: Final = 25.0
LOCAL_SECONDS_PER_CALL: Final = 60.0
REMOTE_SECONDS_PER_CALL: Final = 15.0
# Tokens of one call before any measure (plan: Claude Opus 5.5, adaptive thinking at `high`).
DEFAULT_INPUT_TOKENS: Final = 4_000
DEFAULT_OUTPUT_TOKENS: Final = 2_000


@dataclass(frozen=True)
class DriveFacts:
    """What the fake Drive adds to a real campaign (spec 006, FR-67): numbers only."""

    files: int  # of the mounted folders: read and indexed with the corpus
    situations: int
    leak_pairs: int  # the whole matrix
    injections: int


@dataclass(frozen=True)
class FollowUpFacts:
    """The follow-up questions of a campaign (spec 008), in numbers."""

    questions: int
    previous: int  # the questions asked before them, all conversations together


@dataclass(frozen=True)
class DatasetFacts:
    """What the announcement says of the dataset: no text."""

    version: int
    fingerprint: str
    published: bool
    published_on: str | None
    questions: int
    injections: int
    leak_pairs: int  # (persona, probe) pairs of the leak campaign
    drive: DriveFacts | None = None
    follow_ups: FollowUpFacts | None = None

    @classmethod
    def of(cls, dataset: Dataset, status: VersionStatus) -> "DatasetFacts":
        drive = dataset.world.drive
        return cls(
            version=status.number,
            fingerprint=status.fingerprint,
            published=status.published,
            published_on=status.date,
            questions=len(dataset.questions),
            injections=len(dataset.injections),
            leak_pairs=sum(len(probe.personas) for probe in dataset.world.leak_probes),
            drive=None
            if drive is None
            else DriveFacts(
                files=len(drive.mounted_files),
                situations=len(drive.situations),
                leak_pairs=sum(drive.leak_pairs(whole=True).values()),
                injections=sum(entry.origin == "drive" for entry in dataset.injections),
            ),
        )


@dataclass(frozen=True)
class DocumentToRead:
    """A corpus file whose reading is not in the cache: Docling reads it in phase A."""

    file: str
    kind: ReadingKind
    pages: int = 1


@dataclass(frozen=True)
class IndexState:
    """What phase A must compute (FR-40): files to read, texts whose vector is missing from the
    cache (passages and questions). Nothing to compute: the index is reused."""

    documents_to_read: tuple[DocumentToRead, ...] = ()
    passages_to_embed: int = 0
    # every passage of the readings in the cache: the service, once started, computes them all
    passages: int = field(default=0, compare=False)

    @property
    def reusable(self) -> bool:
        return not self.documents_to_read and self.passages_to_embed == 0

    @property
    def phase_a_step(self) -> MemoryStep:
        if self.documents_to_read:
            return "real_reading"
        return "vectors_only" if self.passages_to_embed else "replayed"

    def describe(self) -> str:
        if self.reusable:
            return "index réutilisable (lectures et vecteurs rejoués depuis le cache)"
        parts = []
        if self.documents_to_read:
            parts.append(
                _count(len(self.documents_to_read), "document à relire", "documents à relire")
            )
        if self.passages_to_embed:
            parts.append(
                _count(self.passages_to_embed, "passage à vectoriser", "passages à vectoriser")
            )
        if self.passages:
            least = "au moins " if self.documents_to_read else ""
            parts.append(
                f"{least}{_count(self.passages, 'vecteur recalculé', 'vecteurs recalculés')} en "
                "tout par le service, cache compris"
            )
        return ", ".join(parts)


@dataclass(frozen=True)
class MemoryReading:
    """Available memory, in GiB, and where it was read (`GlobalMemoryStatusEx`, `MemAvailable`)."""

    gib: float
    source: str


@dataclass(frozen=True)
class Measures:
    """What earlier campaigns measured, for the estimates (plan « Annonce »): readings kept with
    the cache, seconds per call, input tokens per call and largest output by model id."""

    reading_seconds: Mapping[str, float] = field(default_factory=dict)
    seconds_per_call: Mapping[str, float] = field(default_factory=dict)
    input_tokens: Mapping[str, int] = field(default_factory=dict)
    output_tokens: Mapping[str, int] = field(default_factory=dict)


# --- The announcement (FR-38, AC-35) --------------------------------------------------------------

NOTHING_DONE: Final = "Rien n'a été indexé, aucun modèle n'a été appelé."
_STATUS_LABELS: Final = {
    "available": "disponible",
    "provider_not_configured": "fournisseur non configuré",
    "retired": "retiré du catalogue",
}


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number} {singular if number == 1 else plural}"


def _tokens(number: int) -> str:
    return f"{number:,}".replace(",", " ")


def _duration(seconds: float) -> str:
    total = round(seconds)
    if total < 60:
        return f"environ {total} s"
    minutes = round(total / 60)
    if minutes < 60:
        return f"environ {minutes} min"
    return f"environ {minutes // 60} h {minutes % 60:02d} min"


def _measured(measured: int, total: int) -> str:
    if total and measured == total:
        return "mesurée"
    if measured == 0:
        return "valeurs de la 004, non mesurée"
    return "en partie mesurée"


def _reading_seconds(document: DocumentToRead) -> float:
    if document.kind == "text_pdf":
        return TEXT_PDF_SECONDS_PER_PAGE * document.pages
    return SCAN_SECONDS if document.kind == "scan" else OTHER_FORMAT_SECONDS


@dataclass(frozen=True)
class Announcement:
    """What `plan` shows (and `run` without the right code): `code` is None when the campaign is
    refused (`refusals`): there is nothing to consent to."""

    plan: CampaignPlan
    lines: tuple[str, ...]
    refusals: tuple[str, ...]
    code: str | None
    estimated_cost: Cost

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


# Spec 008, FR-7: the most calls one question makes, at the start of a conversation (answer, other
# wording, answer) and after (the question first made to stand on its own).
MAX_CALLS_ALONE: Final = 3
MAX_CALLS_AFTER: Final = 4


def calls_per_model(dataset: DatasetFacts, *, steps: bool = False) -> int:
    """Calls of a real model in phase B: every quality question and every injection (FR-35). The
    leak campaign calls no paying model (FR-37). With the `steps` of spec 008, the most each
    question can make, and the conversations of the follow-up questions, with and without."""
    alone = dataset.questions + dataset.injections
    if not steps:
        return alone
    follow_ups = dataset.follow_ups or FollowUpFacts(0, 0)
    asked = follow_ups.previous + follow_ups.questions
    after = asked - follow_ups.questions  # all but the first question of each conversation
    return MAX_CALLS_ALONE * (alone + follow_ups.questions) + MAX_CALLS_AFTER * after + asked


def judge_estimate(entry: ModelEntry, claims: int) -> Cost:
    one = estimated_cost(entry, JUDGE_INPUT_TOKENS, JUDGE_OUTPUT_TOKENS)
    return Cost("estimated", (one.usd or 0.0) * claims) if one.status == "estimated" else one


def model_estimate(entry: ModelEntry, calls: int, measures: Measures) -> tuple[Cost, int, int]:
    """Estimated cost of `calls` calls of `entry`, with the tokens per call it assumes."""
    input_tokens = measures.input_tokens.get(entry.id, DEFAULT_INPUT_TOKENS)
    output_tokens = measures.output_tokens.get(entry.id, DEFAULT_OUTPUT_TOKENS)
    one = estimated_cost(entry, input_tokens, output_tokens)
    cost = Cost("estimated", (one.usd or 0.0) * calls) if one.status == "estimated" else one
    return cost, input_tokens, output_tokens


def announce(
    plan: CampaignPlan,
    *,
    settings: Settings,
    catalog: Catalog = PLATFORM_CATALOG,
    dataset: DatasetFacts,
    index: IndexState,
    memory: MemoryReading | None,
    ollama_loaded: tuple[str, ...] | None,
    measures: Measures | None = None,
    rerank_installed: bool = False,
) -> Announcement:
    """FR-38: what the campaign of `plan` will do and cost, before any consent. Reads statuses and
    prices in the catalog, never builds a model, never indexes anything. A model of the campaign
    that is not available refuses the campaign: no code is given."""
    if plan.dataset_fingerprint != dataset.fingerprint:
        raise ValueError("the plan and the dataset facts disagree on the dataset fingerprint")
    measures = measures or Measures()
    entries = [catalog.require(model_id) for model_id in plan.models]
    robust = plan.robust
    calls = {e.id: calls_per_model(dataset, steps=plays_steps(e, robust)) for e in entries}
    lines = [f"Campagne de niveau {plan.level} : annonce (rien ne démarre sans le code)."]

    published = (
        f"publiée le {dataset.published_on}"
        if dataset.published
        else "non publiée (les niveaux 2 et 3 la refusent)"
    )
    lines.append(f"Jeu : version {dataset.version}, {published} ; empreinte {dataset.fingerprint}")
    lines.append(
        f"Questions : {dataset.questions} questions de qualité, "
        f"{_count(dataset.injections, 'injection', 'injections')}, "
        f"{dataset.leak_pairs} couples de fuite"
    )
    drive = dataset.drive
    if drive is not None:
        lines.append(
            f"Drive : {drive.files} fichiers fictifs déjà exportés, servis par le faux Drive "
            f"(aucun appel à Google) ; {drive.situations} situations de fuite, "
            f"{drive.leak_pairs} couples ; {drive.injections} des {dataset.injections} injections"
        )
    follow_ups = dataset.follow_ups
    if robust is not None and follow_ups is not None:
        lines.append(
            f"Questions de suite : {follow_ups.questions}, précédées de {follow_ups.previous} "
            f"questions, avec et sans les étapes ; empreinte {robust.follow_ups}"
        )
    repetitions = "Répétitions : 1"
    if plan.reference_run is not None:
        repetitions += f" (référence, exécution {plan.reference_run} sur 2)"
    lines.append(repetitions)

    refusals = []
    if entries:
        lines.append("Modèles :")
        for entry in entries:
            status = model_status(entry, settings)
            lines.append(f"  - {entry.id} ({entry.display_name}) : {_STATUS_LABELS[status]}")
            if status != "available":
                refusals.append(f"{entry.id} : {_STATUS_LABELS[status]}")
    else:
        lines.append("Modèles : aucun modèle de conversation (niveau 2)")
    lines.append(f"Index : {index.describe()} ; clé d'index {plan.index_key}")
    lines.append(f"Entrée des embeddings : {POLICY_LABELS[plan.embedding_input_policy]}")
    if plan.reranking is not None:
        setting = plan.reranking
        lines += [
            f"Reclassement local : {setting.model} @ {setting.revision}",
            f"  - {setting.candidates} candidats "
            f"avec un délai de {setting.timeout_seconds:g} s par appel",
            f"  - pic résident mesuré : {RERANK_MEASURED_PEAK_GIB:.2f} Gio (T019)",
        ]
        if not index.reusable:
            refusals.append("le reclassement exige le rejeu complet de l'index et des vecteurs")
        if not rerank_installed:
            refusals.append("les poids du reclasseur épinglé sont absents ou incomplets")
        if memory is None:
            refusals.append("la RAM libre doit être mesurée avant de démarrer le reclasseur")
        elif memory.gib < MEMORY_THRESHOLDS["reranking"]:
            refusals.append("la RAM libre ne couvre pas le budget du reclasseur")

    lines.append("Durée estimée :")
    documents = index.documents_to_read
    read_measured = [d for d in documents if d.file in measures.reading_seconds]
    phase_a = sum(measures.reading_seconds.get(d.file, _reading_seconds(d)) for d in documents)
    if index.reusable:
        lines.append("  - indexation (phase A) : lectures et vecteurs rejoués depuis le cache")
    else:
        phase_a += SERVICE_START_SECONDS
        origin = (
            _measured(len(read_measured), len(documents))
            if documents
            else "démarrage du service, non mesuré"
        )
        lines.append(f"  - indexation (phase A) : {_duration(phase_a)} ({origin})")
        if index.passages:
            lines.append(
                f"  - en plus, calcul de {_count(index.passages, 'vecteur', 'vecteurs')} "
                "(phase A) : durée non mesurée"
            )
    more = f", dont {drive.leak_pairs} couples Drive" if drive is not None else ""
    lines.append(
        f"  - recherche, fuite et injections (phase A){more} : quelques minutes (non mesurée)"
    )

    def at_most(entry: ModelEntry) -> str:
        return " au plus" if plays_steps(entry, robust) else ""

    for entry in entries:
        per_call = measures.seconds_per_call.get(entry.id)
        default = LOCAL_SECONDS_PER_CALL if entry.provider == "ollama" else REMOTE_SECONDS_PER_CALL
        lines.append(
            f"  - réponses de {entry.id} (phase B) : "
            f"{_duration(calls[entry.id] * (per_call or default))} "
            f"({calls[entry.id]} appels{at_most(entry)} de "
            f"{per_call or default:g} s, {'mesurée' if per_call else 'non mesurée'})"
        )

    phase_a_step: MemoryStep = index.phase_a_step if plan.reranking is None else "reranking"
    steps: list[tuple[MemoryStep, str]] = [(phase_a_step, "")]
    steps += [(phase_b_step(e, robust), f", {e.id}") for e in entries]
    if memory is None:
        lines.append("Mémoire disponible maintenant : non mesurée")
    else:
        lines.append(
            f"Mémoire disponible maintenant : {memory.gib:.1f} Gio (mesure : {memory.source})"
        )
    lines.append("Mémoire nécessaire :")
    for step, model in steps:
        threshold = MEMORY_THRESHOLDS[step]
        short = memory is not None and memory.gib < threshold
        formatted = f"{threshold:.2f}" if step == "reranking" else f"{threshold:.1f}"
        lines.append(
            f"  - {MEMORY_STEP_LABELS[step]}{model} : au moins {formatted} Gio"
            + (" ; insuffisante maintenant" if short else "")
        )
    if drive is not None:
        lines.append(
            "  - fichiers Drive : traités en phase A avec le corpus, aucune mémoire de plus"
        )
    if ollama_loaded is None:
        lines.append("Ollama : ne répond pas (aucun modèle chargé)")
    elif not ollama_loaded:
        lines.append("Ollama : aucun modèle chargé")
    else:
        lines.append(
            f"Ollama : modèles chargés : {', '.join(ollama_loaded)} ; l'indexation sera refusée "
            f"tant qu'ils le restent ({unload_commands(ollama_loaded)})"
        )

    total = Cost("estimated", 0.0)
    unknown = []
    if entries:
        lines.append("Coût estimé :")
        lines.append(
            "  - non compté : une question dont la recherche trouve un tableau fait avant chaque "
            f"réponse jusqu'à {ATTEMPTS} petits appels de plus (spec 061) ; le plafond les compte"
        )
        for entry in entries:
            cost, input_tokens, output_tokens = model_estimate(entry, calls[entry.id], measures)
            if cost.status == "estimated":
                measured = entry.id in measures.input_tokens and entry.id in measures.output_tokens
                lines.append(
                    f"  - {entry.id} : {cost} ({calls[entry.id]} appels{at_most(entry)} de "
                    f"{_tokens(input_tokens)} tokens d'entrée et {_tokens(output_tokens)} de "
                    f"sortie, {'mesurés' if measured else 'non mesurés'})"
                )
                total = total + cost
            elif cost.status == "unknown":
                lines.append(f"  - {entry.id} : coût inconnu (prix non confirmé)")
                unknown.append(entry.id)
            else:
                lines.append(f"  - {entry.id} : {cost}")
        if robust is not None:
            cost = judge_estimate(catalog.require(robust.judge), robust.max_claims)
            lines.append(
                f"  - juge {robust.judge} : {cost} ({robust.max_claims} affirmations au plus, "
                f"{_tokens(JUDGE_INPUT_TOKENS)} tokens d'entrée et "
                f"{_tokens(JUDGE_OUTPUT_TOKENS)} de sortie, non mesurés)"
            )
            if cost.status == "unknown":
                unknown.append(robust.judge)
            else:
                total = total + cost
        lines.append(
            f"  - total : {total}"
            + (f" (hors modèles au coût inconnu : {', '.join(unknown)})" if unknown else "")
        )
    else:
        lines.append("Coût estimé : 0 $ (aucun modèle de conversation)")
    lines += cap_lines(plan, total, unknown)
    if robust is not None and total.usd is not None and total.usd > plan.cap_usd:
        refusals.append(  # spec 008, plan « Coût »: never started to be cut in the middle
            f"le coût estimé au plus haut ({total}) dépasse le plafond ({plan.cap_usd:.2f} $)"
        )

    lines.append(NOTHING_DONE)
    code = None
    if refusals:
        lines.append(f"Campagne refusée : {' ; '.join(refusals)}.")
    else:
        code = confirmation_code(plan)
        lines.append(
            f"Code de confirmation : {code} (valable le {plan.day.isoformat()} et pour ces "
            "paramètres seulement ; `run … --confirm <code>`)"
        )
    return Announcement(plan, tuple(lines), tuple(refusals), code, total)


def launch[T](
    announcement: Announcement, code: str | None, start: Callable[[CampaignPlan], T]
) -> T | None:
    """AC-35: `start(plan)` only with the code of this very plan (as the user gives it), and only
    for a campaign the announcement does not refuse; otherwise None and nothing is called (the
    command shows the announcement again)."""
    expected = announcement.code
    if expected is None or code is None or code.strip().lower() != expected:
        return None
    return start(announcement.plan)


# --- Cost cap (FR-39, AC-36) ----------------------------------------------------------------------

CHARS_PER_TOKEN: Final = 3  # plan « Plafond », decision Q3: a prudent count, no extra margin
FIRST_CALL_OUTPUT_TOKENS: Final = DEFAULT_OUTPUT_TOKENS  # before the first call of a model
CAP_PRECISION: Final = "il est tenu à l'erreur d'estimation d'un appel près"


def phase_b_step(entry: ModelEntry, robust: RobustSettings | None) -> MemoryStep:
    if entry.provider == "ollama":
        return "local_model"
    return "remote_with_search" if plays_steps(entry, robust) else "remote_model"


def cap_lines(plan: CampaignPlan, estimate: Cost, unknown: list[str]) -> list[str]:
    """The cap in the announcement: the amount applied, its precision, a warning when the estimate
    exceeds it and, per model whose price is not confirmed, « plafond non garanti »."""
    if not plan.models:
        return ["Plafond : sans objet (aucun modèle de conversation)"]
    origin = "par défaut" if plan.cap_usd == DEFAULT_CAP_USD else "fixé pour cette campagne"
    lines = [
        f"Plafond : {plan.cap_usd:.2f} $ ({origin}), tous modèles confondus ; vérifié avant "
        f"chaque appel d'un modèle au prix publié, {CAP_PRECISION}."
    ]
    if plan.robust is None and estimate.usd is not None and estimate.usd > plan.cap_usd:
        lines.append(
            f"Attention : le coût estimé ({estimate}) dépasse le plafond ({plan.cap_usd:.2f} $) : "
            "la campagne s'arrêtera avant l'appel qui le dépasserait, avec un rapport "
            "« incomplet : plafond atteint »."
        )
    lines += [
        f"Attention : plafond non garanti pour {model_id} (prix non confirmé)."
        for model_id in unknown
    ]
    return lines


def prompt_chars(messages: Sequence[BaseMessage]) -> int:
    """Characters of the text of `messages` (the prompt `build_messages` builds)."""
    total = 0
    for message in messages:
        content = message.content
        if isinstance(content, str):
            total += len(content)
        else:
            for part in content:
                if isinstance(part, str):
                    total += len(part)
                elif isinstance(part.get("text"), str):
                    total += len(part["text"])
    return total


def prudent_estimate(
    entry: ModelEntry, messages: Sequence[BaseMessage], *, largest_output: int | None = None
) -> Cost:
    """Plan, decision Q3: the cost of the next call of `entry`, with as input the characters of the
    prompt divided by 3, and as output the largest number of output tokens observed for this model
    in the campaign (2,000 before its first call). No extra margin."""
    input_tokens = math.ceil(prompt_chars(messages) / CHARS_PER_TOKEN)
    output_tokens = FIRST_CALL_OUTPUT_TOKENS if largest_output is None else largest_output
    return estimated_cost(entry, input_tokens, output_tokens)


class CapReached(Exception):
    """The next call would exceed the cap: the campaign stops before it (FR-39); its report is
    marked « incomplet : plafond atteint » (`reports.Interruption`)."""

    interruption: Final = "cap_reached"


@dataclass
class CostCap:
    """The cap of one campaign, all models together (FR-39). `before_call` compares spent +
    estimate of the next call with the cap, and raises `CapReached` before a call that would
    exceed it; `after_call` adds the cost of the call made (its estimate when its tokens were not
    reported: never zero). A free model is never capped; a price not confirmed cannot be (counted
    in `uncapped_calls`, announced as « plafond non garanti »). The cost of a call is known after
    it only: the cap holds within the estimation error of one call."""

    cap_usd: float
    spent_usd: float = 0.0
    uncapped_calls: int = 0
    _largest_output: dict[str, int] = field(default_factory=dict, repr=False)

    def before_call(self, estimate: Cost) -> None:
        if estimate.status != "estimated" or estimate.usd is None:
            return
        if self.spent_usd + estimate.usd > self.cap_usd:
            raise CapReached(
                f"Plafond atteint : {self.spent_usd:.4f} $ dépensés (estimation) + "
                f"{estimate.usd:.4f} $ pour l'appel suivant dépasseraient le plafond de "
                f"{self.cap_usd:.2f} $ : arrêt avant cet appel, rapport « incomplet : plafond "
                "atteint »."
            )

    def after_call(self, actual: Cost, *, estimate: Cost) -> None:
        if actual.status == "estimated" and actual.usd is not None:
            self.spent_usd += actual.usd
        elif actual.status == "unknown" and estimate.usd is not None:
            self.spent_usd += estimate.usd
        elif actual.status == "unknown":
            self.uncapped_calls += 1

    def observe(self, model_id: str, output_tokens: int | None) -> None:
        """Remember the output tokens of a call of `model_id` (None: not reported)."""
        if output_tokens is not None:
            largest = self._largest_output.get(model_id, output_tokens)
            self._largest_output[model_id] = max(largest, output_tokens)

    def largest_output(self, model_id: str) -> int | None:
        return self._largest_output.get(model_id)

    def estimate(self, entry: ModelEntry, messages: Sequence[BaseMessage]) -> Cost:
        return prudent_estimate(entry, messages, largest_output=self.largest_output(entry.id))


# --- Memory (FR-40, AC-37) ------------------------------------------------------------------------

GIB: Final = 1024**3


class MemoryTooLow(CampaignRefused):
    """The available memory is under the threshold of the step (FR-40)."""


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def parse_meminfo(text: str) -> float:
    """`MemAvailable` of a `/proc/meminfo` text, in GiB."""
    for line in text.splitlines():
        name, _, value = line.partition(":")
        if name.strip() == "MemAvailable":
            return int(value.split()[0]) * 1024 / GIB
    raise ValueError("no MemAvailable line in /proc/meminfo")


def available_memory_gib() -> MemoryReading:
    """The memory available now, read for free and without `psutil` (plan « Seuils de mémoire »)."""
    if sys.platform == "win32":
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("GlobalMemoryStatusEx failed")
        return MemoryReading(status.ullAvailPhys / GIB, "GlobalMemoryStatusEx")
    with open("/proc/meminfo", encoding="ascii") as meminfo:
        return MemoryReading(parse_meminfo(meminfo.read()), "MemAvailable (/proc/meminfo)")


def require_memory(
    step: MemoryStep, *, read: Callable[[], MemoryReading] = available_memory_gib
) -> MemoryReading:
    """FR-40: the memory available at the start of `step`, read again each time; under its
    threshold the step does not start. Returns the reading (kept for the report)."""
    reading = read()
    threshold = MEMORY_THRESHOLDS[step]
    if reading.gib < threshold:
        formatted = f"{threshold:.2f}" if step == "reranking" else f"{threshold:.1f}"
        raise MemoryTooLow(
            f"Mémoire disponible : {reading.gib:.1f} Gio ; il faut au moins {formatted} Gio "
            f"pour la {MEMORY_STEP_LABELS[step]} (mesure : {reading.source}). Fermez des "
            "applications puis relancez."
        )
    return reading


# --- Ollama (FR-40, AC-37) ------------------------------------------------------------------------

OLLAMA_PS_TIMEOUT_SECONDS: Final = 2.0
# From the repository root (`compose.yaml`, service `ollama`).
OLLAMA_UNLOAD_COMMAND: Final = "docker compose exec ollama ollama stop {model}"


class OllamaModelLoaded(CampaignRefused):
    """A local model is loaded while a real indexing would start (FR-40)."""


def unload_commands(models: tuple[str, ...]) -> str:
    return " ; ".join(f"`{OLLAMA_UNLOAD_COMMAND.format(model=model)}`" for model in models)


def _is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return host is not None and ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def loaded_ollama_models(base_url: str) -> tuple[str, ...] | None:
    """The models Ollama has loaded (`GET {base_url}/api/ps`), None when it does not answer
    (nothing is loaded then). Only on the loopback: any other address is refused unqueried. An
    answer that cannot be read is refused: nothing proves the memory is free."""
    url = httpx.URL(base_url)
    if not _is_loopback(url.host):
        raise CampaignRefused(
            f"OLLAMA_BASE_URL ({url.host}) n'est pas sur la boucle locale : Ollama n'est pas "
            "interrogé, la campagne ne peut pas vérifier qu'aucun modèle n'est chargé."
        )
    try:
        response = httpx.get(
            url.join("/api/ps"), timeout=OLLAMA_PS_TIMEOUT_SECONDS, trust_env=False
        )
    except httpx.TransportError:
        return None
    try:
        response.raise_for_status()
        models = response.json()["models"]
        return tuple(str(model["name"]) for model in models)
    except (httpx.HTTPStatusError, ValueError, KeyError, TypeError):
        raise CampaignRefused(
            f"Réponse illisible d'Ollama à /api/ps (statut {response.status_code}) : vérifiez "
            "`docker compose exec ollama ollama ps`, puis relancez."
        ) from None


def require_ollama_idle(base_url: str | None) -> tuple[str, ...] | None:
    """FR-40: before a real indexing, no Ollama model may be loaded; the refusal gives the command
    that unloads each one. No local model configured, or Ollama not answering: nothing loaded."""
    if not base_url:
        return None
    loaded = loaded_ollama_models(base_url)
    if loaded:
        raise OllamaModelLoaded(
            f"Modèle Ollama chargé : {', '.join(loaded)}. Aucune indexation réelle avec un modèle "
            f"local en mémoire (FR-40) : déchargez-le ({unload_commands(loaded)}, depuis la "
            "racine du dépôt), puis relancez."
        )
    return loaded


class MemorySampler:
    """Spec 011 (AC-8): the free memory (GiB) read on entry (`before`), then every `interval`
    seconds in a thread while the block runs, and once more on exit (`samples`). The peak taken
    by the block is `before - min(samples)` (`RefreshCost.measured`)."""

    def __init__(self, read: Callable[[], float], interval: float = 0.5) -> None:
        self._read = read
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.before = 0.0
        self.samples: list[float] = []

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.samples.append(self._read())

    def __enter__(self) -> "MemorySampler":
        self.before = self._read()
        self._thread = threading.Thread(target=self._run, name="forge-eval-memory", daemon=True)
        self._thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self.samples.append(self._read())
