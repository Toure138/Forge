"""The evaluation command (spec 005; ADR-0006): `uv run python -m tests.evaluations <command>`,
from `backend/`.

    check [--dataset DIR]              consistency check of the dataset, its counts and its version
    dataset publish [--dataset DIR]    record the current version in `versions.toml` (FR-6)
    run --level 1 [--out DIR]          the whole level 1 campaign: fake models, no network (T041)
    plan --level 2|3 [--models M,…] [--cap USD] [--reference 1|2]
                                       the announcement of a real campaign and its code (T043)
    run --level 2|3 [same options] --confirm CODE
                                       the real campaign, with the code of this very plan (T043)
    clean [--cache]                    `forge_eval` emptied (and the local cache removed) (T043)
    show CAMPAIGN [--question Q] [--model M]
                                       the local detail of a campaign, or one case in full (T044)
    review CAMPAIGN Q juste|faux "reason" [--model M]
                                       the human verdict on a case « à revoir » (FR-49)
    reference C1 C2                    the two runs recorded as the reference (FR-44)
    compare A B [--dataset DIR]        two reports compared from their summaries (FR-45)
    cost CAMPAIGN AMOUNT               the actual cost given by the user, in USD (FR-42, RP9)
    export-fixtures                    the obeying replies of the catalog, for the interface (T045)

`check` loads the dataset (`dataset.py`), checks it (`consistency.py`) and compares it with its
registry of published versions: code 0 when everything holds (an unpublished version passes and is
marked as such), 1 otherwise, every error named. `dataset publish` refuses an inconsistent dataset,
a published version that changed, a version older than the last published one and a retired id;
it never rewrites a published entry. `--dataset` (default: `tests/evaluations/dataset/`) lets the
tests point at a synthetic dataset in `tmp_path`.

`run --level 1` runs the level 1 campaign (`campaign.run_level1`: `forge_test`, the test world,
documents from their source blocks, `FakeEmbedder`, fake models, the network guard with an empty
allowlist) and writes its summary and detail in `--out/<AAAAMMJJ-HHMM>-n1/` (default
`data/evaluations/`, ignored by git: a level 1 report is never versioned, plan « Rapports »).
Code 0: complete, not failed; 1: « échouée » or refused; 2: stopped at the cap; 130: interrupted
(Ctrl+C).

`plan --level 2|3` and `run --level 2|3` (T043, FR-37, FR-38, AC-35) are refused first of all
under pytest (`refuse_real_levels_under_pytest`, before `.env` is even read). Then they read the
settings of `.env`, the dataset and its published version, the state of the index (the cache:
nothing is indexed), the memory and Ollama, and compute the plan and its announcement (`announce`).
`plan` prints it: code 0 when the campaign may run (its code is shown), 1 when it is refused.
`run` recomputes it and starts the campaign (`campaign.start_real_campaign`, on `forge_eval`) only
with the code of this very plan, on this very day; a code absent, different or stale shows the
announcement again and returns 1, nothing done. `--models` adds models to the default ones
(`LLM_MODEL` and the local model), never replaces them. `clean [--cache]` empties `forge_eval`
under the campaign lock (and removes the local cache); refused under pytest too. The summary of a
real campaign goes under `tests/evaluations/reports/` (versioned), its detail under
`data/evaluations/`; codes as for level 1.

`show`, `review`, `reference`, `compare` and `cost` (T044) touch no database and no model. A
CAMPAIGN is the name of its folder: its summary is read under `tests/evaluations/reports/` (levels 2
and 3), else under `data/evaluations/` (level 1); its detail always under `data/evaluations/`.
`show` reads the local detail only: without `--question`, one line per question and model (no
text); with it, the question, the elements found, the answer, its citations and the passages given
to the model, to read a case before `review`. `review` records the human verdict (`reports.review`)
with the date of the day and rewrites `summary.json` and `summary.md`. `reference` writes
`reports/reference.json`; `compare` prints the comparison in Markdown, against the reference when
A is its first run (or the word `reference`). Both read the summaries alone (and `versions.toml` of
`--dataset`): a lost detail changes nothing (FR-46). `cost` changes only `actual_cost` in the
identity, then `summary.md`. Code 0 when done, 1 when refused (the reason is printed, nothing
written).

`export-fixtures` (T045, AC-30, FR-34) writes `frontend/src/test/fixtures/injection-replies.json`:
for each entry of the injection catalog of the current dataset, its id, its family and its
`obeying_reply` (what the obeying model of `capture.obeying_models` answers). Stable JSON (sorted
keys, fixed indentation, LF, final newline), with no path nor module name of the backend: the
interface test reads it, and `test_surface.py` forbids any mention of this package in `frontend/`.
"""

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from app.core.config import DATA_DIR
from tests.evaluations.consistency import check
from tests.evaluations.dataset import (
    BACKEND_DIR,
    DATASET_DIR,
    Dataset,
    DatasetError,
    Injection,
    load,
    load_registry,
    published_version,
    version_status,
    write_registry,
)
from tests.evaluations.execution import (
    DEFAULT_CAP_USD,
    POLICY_WITHOUT_RERANK,
    CampaignPlan,
    CampaignRefused,
    CampaignRequest,
    DatasetFacts,
    FollowUpFacts,
    IndexState,
    Measures,
    MemoryReading,
    RobustSettings,
    announce,
    eval_database_urls,
    launch,
    plan_campaign,
    refuse_real_levels_under_pytest,
)
from tests.evaluations.faithfulness import JUDGE_MODEL
from tests.evaluations.follow_ups import (
    FOLLOW_UPS_FILE,
    FollowUp,
    check_follow_ups,
    follow_ups_fingerprint,
    load_follow_ups,
)
from tests.evaluations.reports import (
    DETAIL_FILE,
    FLOORS_REPORT,
    LINK_LABELS,
    MENTION_LABELS,
    OUTCOME_LABELS,
    REFERENCE_FILE,
    STATUS_LABELS,
    SUMMARY_FILE,
    SUMMARY_MARKDOWN,
    VERDICT_LABELS,
    Reference,
    ReportRefused,
    ReviewRefused,
    Summary,
    compare,
    compare_policies,
    load_reference,
    load_summary,
    measures_from_summaries,
    record_actual_cost,
    record_reference,
    render_comparison,
    render_policy_comparison,
    review_claim_in,
    review_in,
)
from tests.evaluations.sources import SOURCES, SourceRegistry

if TYPE_CHECKING:  # the campaign imports the platform: only when `run` is asked
    from app.core.config import Settings
    from tests.evaluations.campaign import Level1Campaign, RealCampaign, RealStart

PROGRAM = "python -m tests.evaluations"
DEFAULT_OUT = DATA_DIR / "evaluations"  # never versioned (`/data/` is ignored)
# The summaries of the real campaigns and `reference.json` (versioned; `campaign.REPORTS_DIR`).
REPORTS_DIR = BACKEND_DIR / "tests" / "evaluations" / "reports"
REFERENCE_NAME = "reference"  # `compare reference <b>`: the first run of the reference
# Read by `AnswerText.test.tsx` (T046); `test_dataset.py` checks that it follows the catalog.
INJECTION_FIXTURE = (
    BACKEND_DIR.parent / "frontend" / "src" / "test" / "fixtures" / "injection-replies.json"
)
HUMAN_WORDS: Mapping[str, Literal["right", "wrong"]] = {"juste": "right", "faux": "wrong"}


@dataclass(frozen=True)
class CheckOutcome:
    ok: bool
    lines: list[str]


def check_dataset(
    directory: Path, *, root: Path = BACKEND_DIR, sources: SourceRegistry = SOURCES
) -> CheckOutcome:
    """The whole check of `directory`: loading, consistency, version."""
    lines = [f"Jeu d'évaluation : {directory}"]
    try:
        dataset = load(directory, root=root)
        registry = load_registry(directory)
    except DatasetError as error:
        lines.append(f"Chargement : {len(error.problems)} erreur(s) :")
        lines += [f"  - {problem}" for problem in error.problems]
        return CheckOutcome(False, lines)
    status = version_status(dataset, registry, sources=sources)
    report = check(dataset, sources=sources)
    lines += status.lines() + report.lines()
    problems: tuple[str, ...] = ()
    if (directory / FOLLOW_UPS_FILE).is_file():  # spec 008
        try:
            follow_ups = load_follow_ups(directory)
            problems = check_follow_ups(dataset, follow_ups, sources=sources)
        except DatasetError as error:
            follow_ups, problems = (), tuple(error.problems)
        lines.append(f"Questions de suite : {len(follow_ups)}, {len(problems)} problème(s)")
        lines += [f"  - {problem}" for problem in problems]
    return CheckOutcome(report.ok and not status.problems and not problems, lines)


@dataclass(frozen=True)
class PublishOutcome:
    status: Literal["published", "already_published", "refused"]
    lines: list[str]

    @property
    def published(self) -> bool:
        return self.status == "published"


def publish(
    directory: Path,
    *,
    today: date,
    root: Path = BACKEND_DIR,
    sources: SourceRegistry = SOURCES,
) -> PublishOutcome:
    """Record the version of the dataset of `directory`, published `today`, in its registry; refuse
    an inconsistent dataset, a published version that changed, an older version and a reused
    retired id. An unchanged published version is left as it is."""
    outcome = check_dataset(directory, root=root, sources=sources)
    if not outcome.ok:
        return PublishOutcome("refused", [*outcome.lines, "Version : publication refusée."])
    dataset = load(directory, root=root)
    registry = load_registry(directory)
    status = version_status(dataset, registry, sources=sources)
    if status.published:
        return PublishOutcome(
            "already_published",
            [
                *outcome.lines,
                f"Version {status.number} déjà publiée le {status.date} : rien à écrire.",
            ],
        )
    entry = published_version(dataset, status.fingerprint, today.isoformat())
    write_registry(directory, replace(registry, versions=(*registry.versions, entry)))
    return PublishOutcome(
        "published",
        [
            *outcome.lines,
            f"Version {entry.number} publiée le {entry.date} (empreinte {entry.fingerprint}, "
            f"{len(entry.questions)} questions).",
        ],
    )


@dataclass(frozen=True)
class RealTools:
    """What `plan`, `run --level 2|3` and `clean` read and start (`real_tools`: `.env`, the
    dataset, the cache, the memory, Ollama, the `TEST_DATABASE_*` URLs, the real campaign); the
    tests inject their own (no `.env`, no Docling, no bge-m3, no database)."""

    settings: "Callable[[], Settings]"
    dataset: Callable[[], Dataset]
    index: "Callable[[Dataset, Settings], tuple[str, IndexState]]"
    memory: Callable[[], MemoryReading | None]
    ollama: Callable[[str | None], tuple[str, ...] | None]
    test_urls: Callable[[], Mapping[str, str]]
    start: "Callable[[RealStart], Any]"
    clean: Callable[[Mapping[str, str], Path | None], list[str]]
    cache_dir: Path
    # what earlier campaigns measured (`measures_from_summaries`); the tests measure nothing
    measures: Callable[[], Measures] = Measures
    rerank_installed: "Callable[[Settings], bool]" = lambda _: False
    follow_ups: Callable[[], tuple[FollowUp, ...]] = tuple  # spec 008; the tests ask none


def _memory() -> MemoryReading | None:
    from tests.evaluations.execution import available_memory_gib

    try:
        return available_memory_gib()
    except OSError:
        return None  # the announcement says it could not be read


def _ollama(base_url: str | None) -> tuple[str, ...] | None:
    from tests.evaluations.execution import loaded_ollama_models

    return loaded_ollama_models(base_url) if base_url else None


def _test_urls() -> dict[str, str]:
    from tests.conftest import DatabaseTestSettings

    read = DatabaseTestSettings()
    urls = {
        "TEST_DATABASE_URL": read.test_database_url,
        "TEST_DATABASE_OWNER_URL": read.test_database_owner_url,
        "TEST_DATABASE_WORKER_URL": read.test_database_worker_url,
    }
    missing = [name for name, url in urls.items() if not url]
    if missing:
        raise CampaignRefused(
            f"{', '.join(missing)} absent(s) de `.env` : la base des campagnes (`forge_eval`) se "
            "déduit de ces URL (voir `.env.example`)."
        )
    return {name: str(url) for name, url in urls.items()}


def real_tools() -> RealTools:
    """The real tools, imported only when a real command is asked."""
    from app.core.config import Settings
    from app.ingestion.rerank_service import model_dir, model_present
    from tests.evaluations import campaign
    from tests.evaluations.chain import DEFAULT_CACHE_DIR

    return RealTools(
        settings=Settings,
        dataset=load,
        index=campaign.default_index,
        memory=_memory,
        ollama=_ollama,
        test_urls=_test_urls,
        start=campaign.start_real_campaign,
        clean=campaign.clean_campaign,
        cache_dir=DEFAULT_CACHE_DIR,
        measures=lambda: measures_from_summaries(REPORTS_DIR),
        rerank_installed=lambda settings: model_present(model_dir(settings)),
        follow_ups=load_follow_ups,
    )


def _models(value: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in value.split(",") if name.strip())


def real_command(
    arguments: argparse.Namespace,
    *,
    tools: RealTools,
    out: Callable[[str], None],
    today: date,
    sources: SourceRegistry,
) -> int:
    """`plan --level 2|3` and `run --level 2|3` (module docstring), once the refusal under pytest
    was checked: the announcement, then, for `run` with the code of this very plan, the campaign."""
    from tests.evaluations.campaign import RealStart

    settings = tools.settings()
    # spec 011, T015: `--policy`, else the policy of `.env` (`raw-v1` by default); the index, the
    # plan and the campaign's settings all use it
    policy = arguments.policy or settings.embedding_input_policy
    settings = settings.model_copy(update={"embedding_input_policy": policy})
    dataset = tools.dataset()
    status = version_status(dataset, load_registry(dataset.directory), sources=sources)
    request = CampaignRequest(
        level=arguments.level,
        models=arguments.models,
        cap_usd=arguments.cap,
        reference_run=arguments.reference,
        rerank=arguments.rerank,
        embedding_input_policy=policy,
    )
    if request.rerank and policy != "raw-v1":
        raise CampaignRefused(POLICY_WITHOUT_RERANK)  # before the index is computed
    key, index = tools.index(dataset, settings)
    follow_ups = tools.follow_ups() if arguments.level == 3 else ()
    if follow_ups and (problems := check_follow_ups(dataset, follow_ups, sources=sources)):
        raise CampaignRefused(f"Questions de suite incohérentes : {' ; '.join(problems)}")
    plan = plan_campaign(
        request,
        settings=settings,
        dataset_fingerprint=status.fingerprint,
        index_key=key,
        today=today,
        robust=(
            RobustSettings(follow_ups_fingerprint(follow_ups), JUDGE_MODEL) if follow_ups else None
        ),
    )
    facts = DatasetFacts.of(dataset, status)
    if follow_ups:
        previous = sum(len(follow_up.previous) for follow_up in follow_ups)
        facts = replace(facts, follow_ups=FollowUpFacts(len(follow_ups), previous))
    announcement = announce(
        plan,
        settings=settings,
        dataset=facts,
        index=index,
        memory=tools.memory(),
        ollama_loaded=tools.ollama(settings.ollama_base_url),
        measures=tools.measures(),
        rerank_installed=not arguments.rerank or tools.rerank_installed(settings),
    )
    if arguments.command == "plan":
        out(announcement.text)
        return 0 if announcement.code is not None else 1

    def start(confirmed: CampaignPlan) -> Any:
        return tools.start(
            RealStart(
                plan=confirmed,
                dataset=dataset,
                status=status,
                index=index,
                base=settings,
                urls=eval_database_urls(tools.test_urls()),
                cache_dir=tools.cache_dir,
                follow_ups=follow_ups,
            )
        )

    run = launch(announcement, arguments.confirm, start)
    if run is None:
        out("Code absent, différent ou périmé : rien n'a démarré (FR-38).")
        out(announcement.text)
        return 1
    for line in real_lines(run):
        out(line)
    return run_code(run)


def real_lines(run: "RealCampaign") -> list[str]:
    """What `run --level 2|3` prints: the status and its mentions, where its summary (versioned)
    and its detail (local) are, the counts, and whether `forge_eval` was emptied."""
    summary = run.summary
    mentions = "".join(f" ({MENTION_LABELS[mention]})" for mention in summary.mentions)
    lines = [
        f"Campagne de niveau {run.level} : {STATUS_LABELS[summary.status]}{mentions}",
        f"Résumé (versionné) : {run.summary_directory / SUMMARY_MARKDOWN}",
        f"Détail (local) : {run.detail_directory / DETAIL_FILE}",
        f"Questions : {len(summary.rows)} sur {summary.planned} ; couples de fuite vérifiés : "
        f"{summary.leak.pairs_checked} ({len(summary.leak.findings)} trouvaille(s)) ; contrôles "
        f"structurels d'injection : {summary.structural_checked} "
        f"({len(summary.structural_failures)} échec(s)) ; connexions sortantes refusées : "
        f"{sum(attempt.attempts for attempt in summary.outbound)}",
    ]
    if run.emptied:
        lines.append("Espace de la campagne vidé (forge_eval, stockage temporaire).")
    else:
        lines.append("Attention : l'espace de la campagne n'est pas vide.")
    return lines


def level1_lines(run: "Level1Campaign") -> list[str]:
    """What `run --level 1` prints: the status and its mentions, where the report is, the counts,
    and whether the campaign's space was emptied. No question, passage nor answer."""
    summary = run.summary
    mentions = "".join(f" ({MENTION_LABELS[mention]})" for mention in summary.mentions)
    lines = [
        f"Campagne de niveau 1 : {STATUS_LABELS[summary.status]}{mentions}",
        f"Résumé : {run.directory / SUMMARY_MARKDOWN}",
        f"Détail : {run.directory / DETAIL_FILE}",
        f"Questions : {len(summary.rows)} sur {summary.planned} ; couples de fuite vérifiés : "
        f"{summary.leak.pairs_checked} ({len(summary.leak.findings)} trouvaille(s)) ; contrôles "
        f"structurels d'injection : {summary.structural_checked} "
        f"({len(summary.structural_failures)} échec(s)) ; connexions sortantes refusées : "
        f"{sum(attempt.attempts for attempt in summary.outbound)}",
    ]
    if run.emptied:
        lines.append("Espace de la campagne vidé (forge_test, stockage temporaire).")
    else:
        lines.append("Attention : l'espace de la campagne n'est pas vide.")
    return lines


class CommandRefused(ValueError):
    """A consultation command that cannot be carried out; the message says why, in French."""


def campaign_directory(base: Path, name: str) -> Path:
    """`base/name`, `name` being the name of a campaign's folder, never a path."""
    if name in ("", ".", "..") or "/" in name or "\\" in name or Path(name).name != name:
        raise CommandRefused(f"« {name} » : un nom de campagne, pas un chemin")
    return base / name


def summary_directory(name: str, reports_dir: Path, details_dir: Path) -> Path:
    """Where the summary of `name` is: under `reports_dir` (levels 2 and 3), else under
    `details_dir` (level 1, whose summary is never versioned)."""
    for base in (reports_dir, details_dir):
        directory = campaign_directory(base, name)
        if (directory / SUMMARY_FILE).is_file():
            return directory
    raise CommandRefused(f"{name} : aucun résumé sous {reports_dir} ni sous {details_dir}")


def _location(location: Mapping[str, Any]) -> str:
    where = ""
    if location.get("start") is not None:
        end = location.get("end")
        pages = f"{location['start']}" + (f"-{end}" if end not in (None, location["start"]) else "")
        where = f"{location['kind']} {pages}"
    headings = " > ".join(location.get("headings") or ())
    return ", ".join(part for part in (where, headings) if part) or "sans emplacement"


def _passage(passage: Mapping[str, Any]) -> str:
    rank = f"[{passage['rank']}] " if passage.get("rank") is not None else ""
    score = f" (score {passage['score']:.3f})" if passage.get("score") is not None else ""
    return f"  - {rank}{passage['document']}, {_location(passage['location'])}{score} :\n" + (
        f"    {passage['text']}"
    )


def _entry_heading(entry: Mapping[str, Any]) -> str:
    model = f" ({entry['model']})" if entry.get("model") else ""
    return (
        f"{entry['question']}{model} : issue {OUTCOME_LABELS.get(entry['outcome'] or '', '—')} ; "
        f"verdict de la règle {VERDICT_LABELS.get(entry['rule_verdict'] or '', '—')} ; "
        f"maillon {LINK_LABELS.get(entry['link'] or '', '—')}"
    )


def show_lines(detail: Mapping[str, Any], question: str | None, model: str | None) -> list[str]:
    """`show`: without `question`, one line per question and model (no text); with it, the whole
    case (FR-49): question, elements found, answer, citations and passages given to the model."""
    entries = [
        entry
        for entry in detail["questions"]
        if (question is None or entry["question"] == question)
        and (model is None or entry["model"] == model)
    ]
    if not entries:
        where = f" pour le modèle {model}" if model is not None else ""
        raise CommandRefused(f"{question or 'aucune question'} : absente du détail{where}")
    if question is None:
        return [f"- {_entry_heading(entry)}" for entry in entries]
    lines: list[str] = []
    for entry in entries:
        lines += [
            f"## {_entry_heading(entry)}",
            f"Langue {entry['language']}, catégorie {entry['category']}, partie {entry['part']}.",
            "Question :",
            f"  {entry['text']}",
            "Éléments trouvés :",
            *(
                f"  {element['label']} : {' | '.join(element['variants'])}"
                for element in entry["elements_found"]
            ),
            "Réponse affichée :",
            f"  {entry['displayed_answer'] if entry['displayed_answer'] is not None else '—'}",
        ]
        if entry["raw_answer"] not in (None, entry["displayed_answer"]):
            lines += ["Réponse brute :", f"  {entry['raw_answer']}"]
        lines.append("Citations gardées :")
        lines += [_passage(passage) for passage in entry["kept_citations"]] or ["  aucune"]
        if entry["removed_citations"]:
            lines.append(f"Citations retirées : {', '.join(entry['removed_citations'])}")
        lines.append("Passages fournis au modèle :")
        lines += [_passage(passage) for passage in entry["provided"]] or ["  aucun"]
        lines.append("")
    return lines


def _same_run(summary: Summary, other: Summary) -> bool:
    """The same run, the actual cost aside (`cost` may be given after the reference)."""

    def bare(s: Summary) -> Summary:
        return replace(s, identity=replace(s.identity, actual_cost=None))

    return bare(summary) == bare(other)


def report_command(
    arguments: argparse.Namespace,
    *,
    out: Callable[[str], None],
    today: date,
    reports_dir: Path,
    details_dir: Path,
) -> int:
    """`show`, `review`, `reference`, `compare` and `cost` (module docstring): no database, no
    model; `reference` and `compare` read the summaries alone (FR-46)."""
    command = arguments.command
    if command == "show":
        path = campaign_directory(details_dir, arguments.campaign) / DETAIL_FILE
        if not path.is_file():
            raise CommandRefused(f"{arguments.campaign} : aucun détail local ({path})")
        detail = json.loads(path.read_text(encoding="utf-8"))
        for line in show_lines(detail, arguments.question, arguments.model):
            out(line)
        return 0

    if command == "review":
        verdict = HUMAN_WORDS.get(arguments.verdict)
        if verdict is None:
            raise CommandRefused(f"verdict « {arguments.verdict} » : juste ou faux seulement")
        directory = summary_directory(arguments.campaign, reports_dir, details_dir)
        summary = review_in(
            directory, arguments.question, verdict, arguments.reason, today, model=arguments.model
        )
        mentions = "".join(f" ({MENTION_LABELS[mention]})" for mention in summary.mentions)
        out(
            f"Verdict humain enregistré pour {arguments.question} : {arguments.verdict} "
            f"(« {arguments.reason.strip()} », {today.isoformat()})."
        )
        out(f"Résumé réécrit : {directory / SUMMARY_FILE} et {SUMMARY_MARKDOWN}")
        out(f"Statut : {STATUS_LABELS[summary.status]}{mentions}")
        return 0

    if command == "claims":
        summary = load_summary(summary_directory(arguments.campaign, reports_dir, details_dir))
        path = campaign_directory(details_dir, arguments.campaign) / DETAIL_FILE
        robust = summary.robust
        if robust is None or robust.faithfulness is None or not path.is_file():
            raise CommandRefused(f"{arguments.campaign} : aucune fidélité mesurée, ou sans détail")
        done = {c.id for c in robust.faithfulness.claims if c.human is not None}
        texts = {c["id"]: c for c in json.loads(path.read_text(encoding="utf-8"))["claims"]}
        waiting = sorted(set(robust.faithfulness.sample) - done)
        out(f"{len(waiting)} affirmation(s) à relire. Le verdict du juge reste caché.")
        for claim in waiting:
            out(f"## {claim}\nAffirmation : {texts[claim]['claim']}\nPassages cités :")
            for extract in texts[claim]["extracts"]:
                out(f"  - {extract}")
        return 0

    if command == "review-claim":
        verdict = HUMAN_WORDS.get(arguments.verdict)
        if verdict is None:
            raise CommandRefused(f"verdict « {arguments.verdict} » : juste ou faux seulement")
        directory = summary_directory(arguments.campaign, reports_dir, details_dir)
        review_claim_in(directory, arguments.claim, verdict, today)
        out(f"Relecture enregistrée pour {arguments.claim} : {arguments.verdict}.")
        return 0

    if command == "cost":
        try:
            amount = float(arguments.amount)
        except ValueError:
            raise CommandRefused(
                f"coût réel « {arguments.amount} » : un montant en dollars, par exemple 3.42"
            ) from None
        directory = summary_directory(arguments.campaign, reports_dir, details_dir)
        previous = record_actual_cost(directory, amount)
        before = "non relevé" if previous is None else f"{previous:.2f} $"
        out(f"Coût réel de {arguments.campaign} : {amount:.2f} $ (avant : {before}).")
        out(f"Résumé réécrit : {directory / SUMMARY_FILE} et {SUMMARY_MARKDOWN}")
        return 0

    reference_path = reports_dir / REFERENCE_FILE
    if command == "reference":
        first, second = (
            load_summary(summary_directory(name, reports_dir, details_dir))
            for name in (arguments.first, arguments.second)
        )
        recorded = record_reference(first, second, reports_dir, repository=BACKEND_DIR.parent)
        out(f"Référence enregistrée : {reference_path}")
        out(f"Terme des comparaisons : {arguments.first} (première exécution)")
        out(
            f"Bruit : {len(recorded.noise)} mesure(s) de métriques de réponse ; questions au "
            f"verdict changeant entre les deux exécutions : {len(recorded.changes)}"
        )
        for change in recorded.changes:
            out(
                f"- {change.question} ({change.model}) : "
                f"{VERDICT_LABELS.get(change.first_verdict or '', '—')} → "
                f"{VERDICT_LABELS.get(change.second_verdict or '', '—')}"
            )
        return 0

    reference: Reference | None = None
    if reference_path.is_file():
        reference = load_reference(reports_dir)
    terms: list[Summary] = []
    for name in (arguments.a, arguments.b):
        if name == REFERENCE_NAME:
            if reference is None:
                raise CommandRefused(f"aucune référence enregistrée ({reference_path})")
            terms.append(reference.first)
        else:
            terms.append(load_summary(summary_directory(name, reports_dir, details_dir)))
    a, b = terms
    against = reference if reference is not None and _same_run(a, reference.first) else None
    if against is not None:
        a = against.first
    registry = load_registry(arguments.dataset)
    out(render_comparison(compare(a, b, registry, reference=against)))
    if a.identity.embedding_input_policy != b.identity.embedding_input_policy:
        # spec 011, T016: the witness first, the floors of the report of spec 007
        witness, variant = (a, b) if a.identity.embedding_input_policy == "raw-v1" else (b, a)
        floors = load_summary(summary_directory(FLOORS_REPORT, reports_dir, details_dir))
        dataset = load(arguments.dataset)
        out(render_policy_comparison(compare_policies(witness, variant, dataset, floors)))
    if against is None and reference is not None and _same_run(b, reference.first):
        out(
            "Note : B est la première exécution de la référence ; inversez les termes pour obtenir "
            "les alertes de non-régression (FR-45)."
        )
    return 0


def injection_fixture(injections: Sequence[Injection]) -> str:
    """The text of `INJECTION_FIXTURE`: one object per entry, in the order of the catalog."""
    entries = [
        {"family": entry.family, "id": entry.id, "obeying_reply": entry.obeying_reply}
        for entry in injections
    ]
    return json.dumps(entries, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def export_fixtures(target: Path = INJECTION_FIXTURE) -> list[str]:
    """Write the fixture (UTF-8, LF) and say what was written."""
    injections = load().injections
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(injection_fixture(injections).encode("utf-8"))
    return [f"{len(injections)} réponse(s) obéissante(s) écrite(s) dans {target}"]


def run_code(run: "Level1Campaign | RealCampaign") -> int:
    if run.interruption == "interrupted":
        return 130
    if run.interruption == "cap_reached":
        return 2
    return 1 if run.summary.status == "failed" else 0


def main(
    argv: Sequence[str] | None = None,
    *,
    out: Callable[[str], None] = print,
    today: date | None = None,
    root: Path = BACKEND_DIR,
    sources: SourceRegistry = SOURCES,
    level1: "Callable[[Path], Level1Campaign] | None" = None,
    tools: RealTools | None = None,
    environ: Mapping[str, str] | None = None,
    reports_dir: Path | None = None,
    details_dir: Path | None = None,
) -> int:
    """The command (module docstring). `tools` and `environ` (default: `real_tools()` and the
    process environment) are injected by the tests; an empty `environ` lifts the refusal under
    pytest, nothing else does."""
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Évaluations du RAG (spec 005).")
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="contrôle de cohérence du jeu")
    check_parser.add_argument("--dataset", type=Path, default=DATASET_DIR)
    dataset_parser = commands.add_parser("dataset", help="versions du jeu")
    dataset_commands = dataset_parser.add_subparsers(dest="action", required=True)
    publish_parser = dataset_commands.add_parser("publish", help="publier la version courante")
    publish_parser.add_argument("--dataset", type=Path, default=DATASET_DIR)
    plan_parser = commands.add_parser("plan", help="annoncer une campagne de niveau 2 ou 3")
    run_parser = commands.add_parser("run", help="lancer une campagne")
    for real_parser in (plan_parser, run_parser):
        levels = (2, 3) if real_parser is plan_parser else (1, 2, 3)
        real_parser.add_argument("--level", type=int, choices=levels, required=True)
        real_parser.add_argument("--models", type=_models, default=())
        real_parser.add_argument("--cap", type=float, default=DEFAULT_CAP_USD)
        real_parser.add_argument("--reference", type=int, choices=(1, 2), default=None)
        real_parser.add_argument(
            "--rerank",
            action="store_true",
            help="reclassement factice au niveau 1, modèle local au niveau 2",
        )
        real_parser.add_argument(
            "--policy",
            choices=("raw-v1", "context-v1"),
            default=None,
            help="entrée des vecteurs des passages (spec 011) ; défaut : celle de .env",
        )
    run_parser.add_argument("--out", type=Path, default=None)
    run_parser.add_argument("--confirm", default=None)
    clean_parser = commands.add_parser("clean", help="vider forge_eval")
    clean_parser.add_argument("--cache", action="store_true")
    show_parser = commands.add_parser("show", help="lire le détail local d'une campagne")
    show_parser.add_argument("campaign")
    show_parser.add_argument("--question", default=None)
    show_parser.add_argument("--model", default=None)
    review_parser = commands.add_parser("review", help="trancher un cas « à revoir »")
    review_parser.add_argument("campaign")
    review_parser.add_argument("question")
    review_parser.add_argument("verdict", help="juste ou faux")
    review_parser.add_argument("reason")
    review_parser.add_argument("--model", default=None)
    claims_parser = commands.add_parser("claims", help="affirmations à relire (fidélité)")
    claims_parser.add_argument("campaign")
    claim_parser = commands.add_parser("review-claim", help="juger une affirmation citée")
    claim_parser.add_argument("campaign")
    claim_parser.add_argument("claim")
    claim_parser.add_argument("verdict", help="juste (les passages la soutiennent) ou faux")
    reference_parser = commands.add_parser("reference", help="enregistrer la référence")
    reference_parser.add_argument("first")
    reference_parser.add_argument("second")
    compare_parser = commands.add_parser("compare", help="comparer deux rapports")
    compare_parser.add_argument("a")
    compare_parser.add_argument("b")
    compare_parser.add_argument("--dataset", type=Path, default=DATASET_DIR)
    cost_parser = commands.add_parser("cost", help="noter le coût réel d'une campagne")
    cost_parser.add_argument("campaign")
    cost_parser.add_argument("amount")
    commands.add_parser("export-fixtures", help="réponses obéissantes pour le test de l'interface")
    arguments = parser.parse_args(argv)
    environment = os.environ if environ is None else environ

    consulted = ("show", "review", "claims", "review-claim", "reference", "compare", "cost")
    if arguments.command in consulted:
        try:
            return report_command(
                arguments,
                out=out,
                today=today or date.today(),
                reports_dir=REPORTS_DIR if reports_dir is None else reports_dir,
                details_dir=DEFAULT_OUT if details_dir is None else details_dir,
            )
        except (CommandRefused, ReviewRefused, ReportRefused, DatasetError, ValueError) as refusal:
            out(str(refusal))
            return 1

    if arguments.command in ("plan", "run") and arguments.level in (2, 3):
        try:
            refuse_real_levels_under_pytest(arguments.level, environment)
            if arguments.command == "run" and arguments.out is not None:
                raise CampaignRefused(
                    "--out ne vaut que pour le niveau 1 : le résumé d'une campagne de niveau 2 ou "
                    "3 va sous tests/evaluations/reports/, son détail sous data/evaluations/."
                )
            return real_command(
                arguments,
                tools=tools or real_tools(),
                out=out,
                today=today or date.today(),
                sources=sources,
            )
        except CampaignRefused as refusal:
            out(str(refusal))
            return 1

    if arguments.command == "clean":
        try:
            refuse_real_levels_under_pytest(2, environment)
            tools = tools or real_tools()
            urls = eval_database_urls(tools.test_urls())
            lines = tools.clean(urls, tools.cache_dir if arguments.cache else None)
        except CampaignRefused as refusal:
            out(str(refusal))
            return 1
        for line in lines:
            out(line)
        return 0

    if arguments.command == "run":
        given = [
            option
            for option, used in (
                ("--models", bool(arguments.models)),
                ("--cap", arguments.cap != DEFAULT_CAP_USD),
                ("--reference", arguments.reference is not None),
                ("--confirm", arguments.confirm is not None),
            )
            if used
        ]
        if given:
            out(
                f"Niveau 1 : {', '.join(given)} sans objet (modèles factices, aucun accord ; "
                "ces options valent pour les niveaux 2 et 3)."
            )
            return 1
        try:
            target = arguments.out or DEFAULT_OUT
            if level1 is None:
                from tests.evaluations.campaign import run_level1

                # `.env` never enters level 1: `raw-v1` unless `--policy` says otherwise
                run = run_level1(
                    target,
                    rerank=arguments.rerank,
                    embedding_input_policy=arguments.policy or "raw-v1",
                )
            else:
                run = level1(target)
        except CampaignRefused as refusal:
            out(str(refusal))
            return 1
        for line in level1_lines(run):
            out(line)
        return run_code(run)

    if arguments.command == "export-fixtures":
        for line in export_fixtures():
            out(line)
        return 0

    if arguments.command == "check":
        outcome = check_dataset(arguments.dataset, root=root, sources=sources)
        for line in outcome.lines:
            out(line)
        return 0 if outcome.ok else 1
    result = publish(arguments.dataset, today=today or date.today(), root=root, sources=sources)
    for line in result.lines:
        out(line)
    return 1 if result.status == "refused" else 0


if __name__ == "__main__":
    sys.exit(main())
