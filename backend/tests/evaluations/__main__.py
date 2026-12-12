"""The evaluation command (spec 005; ADR-0006): `uv run python -m tests.evaluations <command>`,
from `backend/`.

    check [--dataset DIR]              consistency check of the dataset, its counts and its version
    dataset publish [--dataset DIR]    record the current version in `versions.toml` (FR-6)
    run --level 1 [--out DIR]          the whole level 1 campaign: fake models, no network (T041)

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

The later phases add the other campaign commands (`plan`, `run --level 2|3`, `show`, `review`,
`reference`, `compare`, `cost`).
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from app.core.config import DATA_DIR
from tests.evaluations.consistency import check
from tests.evaluations.dataset import (
    BACKEND_DIR,
    DATASET_DIR,
    DatasetError,
    load,
    load_registry,
    published_version,
    version_status,
    write_registry,
)
from tests.evaluations.execution import CampaignRefused
from tests.evaluations.reports import (
    DETAIL_FILE,
    MENTION_LABELS,
    STATUS_LABELS,
    SUMMARY_MARKDOWN,
)
from tests.evaluations.sources import SOURCES, SourceRegistry

if TYPE_CHECKING:  # the campaign imports the platform: only when `run` is asked
    from tests.evaluations.campaign import Level1Campaign

PROGRAM = "python -m tests.evaluations"
DEFAULT_OUT = DATA_DIR / "evaluations"  # never versioned (`/data/` is ignored)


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
    return CheckOutcome(report.ok and not status.problems, lines)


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


def run_code(run: "Level1Campaign") -> int:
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
) -> int:
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Évaluations du RAG (spec 005).")
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="contrôle de cohérence du jeu")
    check_parser.add_argument("--dataset", type=Path, default=DATASET_DIR)
    dataset_parser = commands.add_parser("dataset", help="versions du jeu")
    dataset_commands = dataset_parser.add_subparsers(dest="action", required=True)
    publish_parser = dataset_commands.add_parser("publish", help="publier la version courante")
    publish_parser.add_argument("--dataset", type=Path, default=DATASET_DIR)
    run_parser = commands.add_parser("run", help="lancer une campagne")
    run_parser.add_argument("--level", type=int, choices=(1,), required=True)
    run_parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    arguments = parser.parse_args(argv)

    if arguments.command == "run":
        if level1 is None:
            from tests.evaluations.campaign import run_level1

            level1 = run_level1
        try:
            run = level1(arguments.out)
        except CampaignRefused as refusal:
            out(str(refusal))
            return 1
        for line in level1_lines(run):
            out(line)
        return run_code(run)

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
