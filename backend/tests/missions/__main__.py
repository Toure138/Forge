"""The bench of the missions (spec 032): `uv run python -m tests.missions <command>`.

- `check`, `publish`: the missions, and their version.
- `run --free`: the whole chain with fake models, on `forge_test`; no network, no cost.
- `plan --part tuning|measured`: the announcement of a real campaign and its code. Free.
- `run --real --part … --confirm CODE`: that campaign, with the code the user gave for it.
- `show CAMPAIGN MISSION MODE SERIES`: the answer of a passage, kept on this machine only.
- `review CAMPAIGN MISSION MODE SERIES right|wrong --reason …`: a person decides a passage
  « à revoir ».
- `report CAMPAIGN…`: campaigns made in the same conditions, compared.
- `requests`, `conversations` (spec 038): `plan`, then `run --confirm CODE`, of the 60 requests
  whose mode or action is known, or of the 5 long conversations.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Final

from app.core.config import Settings
from tests.conftest import settings_for_tests
from tests.evaluations.__main__ import _test_urls
from tests.evaluations.campaign import empty_campaign_space, test_world
from tests.evaluations.chain import campaign_environment, campaign_lock, temporary_originals
from tests.evaluations.execution import (
    DEFAULT_CAP_USD,
    CampaignRefused,
    available_memory_gib,
    campaign_database_guard,
    eval_database_urls,
)
from tests.fakes.catalog import FREE_CATALOG, FREE_RANKS
from tests.missions import campaign, conversations, missions, requests, results
from tests.missions.meter import LIMITS
from tests.missions.missions import Dataset, DatasetError
from tests.missions.modes import MODES, STARTING

LABELS: Final = {name: mode.label for name, mode in MODES.items()}


def main(argv: Sequence[str] | None = None, *, out: Callable[[str], None] = print) -> int:
    arguments = _parser().parse_args(argv)
    try:
        return int(arguments.command(arguments, out))
    except DatasetError as error:
        out(f"Jeu invalide :\n{error}")
    except (CampaignRefused, results.NotComparable, ValueError, FileNotFoundError) as error:
        out(f"Refusé : {error}")
    return 1


def _check(_: argparse.Namespace, out: Callable[[str], None]) -> int:
    dataset = missions.load()
    problems = missions.check(dataset)
    state = "publiée" if missions.is_published(dataset) else "non publiée"
    out(f"Jeu version {dataset.version} ({state}) : {len(dataset.missions)} missions, ")
    out(f"{len(dataset.files)} documents, {len(problems)} problème(s)")
    for problem in problems:
        out(f"  - {problem}")
    return 1 if problems else 0


def _publish(_: argparse.Namespace, out: Callable[[str], None]) -> int:
    dataset = missions.load()
    missions.publish(dataset, date.today())
    out(f"Version {dataset.version} publiée.")
    return 0


def _run(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    if arguments.free:
        return _run_free(arguments, out)
    dataset, settings, made = _planned(arguments)
    if arguments.confirm is None or arguments.confirm.strip().lower() != made.code:
        out("Aucun appel : le code de cette campagne est exigé, donné par l'utilisateur.\n")
        out("\n".join(made.lines))
        return 1
    summary = campaign.start(
        made, arguments.confirm, dataset, base=settings, urls=eval_database_urls(_test_urls())
    )
    assert summary is not None
    return _told(summary, campaign.REPORTS, out)


def _run_free(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    """Its summary stays out of the repository: its grades mean nothing."""
    dataset, urls = missions.load(), _test_urls()
    entry = FREE_CATALOG.require(campaign.FREE_MODEL)
    sheet = campaign.describe(
        dataset,
        settings_for_tests(),
        entry,
        kind="free",
        part=arguments.part,
        modes=arguments.modes,
        series=(1,),
        budget=arguments.budget,
        cap_usd=DEFAULT_CAP_USD,
        ranks={strength: FREE_CATALOG.require(model) for strength, model in FREE_RANKS.items()},
    )
    sheet = replace(sheet, campaign=f"{datetime.now():%Y%m%d-%H%M}-free")
    campaign_database_guard(1, urls)
    owner = urls["TEST_DATABASE_OWNER_URL"]
    with campaign_lock(1, urls), temporary_originals() as folder, campaign_environment():
        empty_campaign_space(1, owner)
        try:
            with (
                test_world(folder) as world,
                campaign.free_stage(world, dataset, folder) as stage,
            ):
                summary = campaign.carry_out(
                    stage,
                    dataset,
                    sheet,
                    sheet.wanted(),
                    reports=campaign.DETAILS / "free",
                    details=campaign.DETAILS,
                )
        finally:
            empty_campaign_space(1, owner)
    return _told(summary, campaign.DETAILS / "free", out)


def _told(summary: results.Summary, reports: Path, out: Callable[[str], None]) -> int:
    folder = reports / summary.sheet.campaign
    out(f"Campagne {summary.sheet.campaign} : {summary.state}")
    out(f"Résumé : {folder / 'summary.md'}")
    out(f"Réponses : {campaign.DETAILS / summary.sheet.campaign}")
    return 0 if summary.state in ("complète", "à examiner") else 1


def _planned(arguments: argparse.Namespace) -> tuple[Dataset, Settings, campaign.Plan]:
    dataset, settings = missions.load(), Settings()
    made = campaign.plan(
        dataset,
        settings,
        part=arguments.part,
        day=date.today(),
        modes=arguments.modes,
        budget=arguments.budget,
        model=arguments.model,
        fast=arguments.fast,
        strong=arguments.strong,
        cap_usd=arguments.cap,
        completes=arguments.completes,
        memory=available_memory_gib,
    )
    return dataset, settings, made


def _plan(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    _, _, made = _planned(arguments)
    out("\n".join(made.lines))
    return 1 if made.refusals else 0


def _folder(name: str) -> Path:
    """The summary of a campaign, real or free; a name is never a path."""
    for reports in (campaign.REPORTS, campaign.DETAILS / "free"):
        found = next((f for f in reports.glob("*/") if f.name == name), None)
        if found is not None:
            return found
    raise ValueError(f"Campagne inconnue : {name}.")


def _show(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    folder = campaign.DETAILS / _folder(arguments.campaign).name
    name = f"{arguments.mission}-{arguments.mode}-{arguments.series}.md"
    if name not in {path.name for path in folder.glob("*.md")}:
        raise ValueError("Ce passage n'est pas gardé sur ce poste.")
    out((folder / name).read_text(encoding="utf-8"))
    return 0


def _review(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    folder = _folder(arguments.campaign)
    key = (arguments.mission, arguments.mode, arguments.series)
    decided = results.review(results.read(folder), key, arguments.verdict, arguments.reason)
    results.write(decided, folder, LABELS)
    out(f"Verdict gardé : {folder / 'summary.md'}")
    return 0


def _report(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    out(results.report([results.read(_folder(name)) for name in arguments.campaigns], LABELS))
    return 0


def _requests(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    settings = Settings()
    made = requests.plan(settings, day=date.today(), model=arguments.model)
    if not _given(arguments, made, out):
        out("\n".join(made.lines))
        return 1 if arguments.what == "run" or made.code is None else 0
    done = requests.run(made, arguments.confirm, base=settings)
    assert done is not None
    verdict, told = done
    out(f"{'Accepté' if verdict.accepted else 'Refusé'} : {told}")
    return 0


def _conversations(arguments: argparse.Namespace, out: Callable[[str], None]) -> int:
    settings, tokens = Settings(), arguments.tokens
    made = conversations.plan(
        settings, day=date.today(), model=arguments.model, summary_tokens=tokens
    )
    if not _given(arguments, made, out):
        out("\n".join(made.lines))
        return 1 if arguments.what == "run" or made.code is None else 0
    done = conversations.run(made, arguments.confirm, base=settings, summary_tokens=tokens)
    assert done is not None
    decision, told = done
    out(f"{decision.word} : {told}")
    return 0


def _given(arguments: argparse.Namespace, made: requests.Plan, out: Callable[[str], None]) -> bool:
    """Whether this very campaign is to be started."""
    if arguments.what == "plan":
        return False
    if made.code is not None and (arguments.confirm or "").strip().lower() == made.code:
        return True
    out("Aucun appel : le code de cette campagne est exigé, donné par l'utilisateur.\n")
    return False


def _modes(value: str) -> tuple[str, ...]:
    names = tuple(name.strip() for name in value.split(",") if name.strip())
    if not names or set(names) - set(MODES) or len(set(names)) != len(names):
        raise argparse.ArgumentTypeError(f"modes possibles : {', '.join(MODES)}")
    return names


def _cap(value: str) -> float:
    cap = float(value)
    if not 0 < cap <= 100:
        raise argparse.ArgumentTypeError("un plafond va de 0 à 100 $")
    return cap


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m tests.missions")
    commands = parser.add_subparsers(required=True)

    def command(
        name: str, run: Callable[[argparse.Namespace, Callable[[str], None]], int]
    ) -> argparse.ArgumentParser:
        added = commands.add_parser(name)
        added.set_defaults(command=run)
        return added

    command("check", _check)
    command("publish", _publish)
    run, plan = command("run", _run), command("plan", _plan)
    how = run.add_mutually_exclusive_group(required=True)
    how.add_argument("--free", action="store_true")
    how.add_argument("--real", action="store_true")
    run.add_argument("--confirm")
    for each in (run, plan):
        each.add_argument("--part", choices=("tuning", "measured"), default="tuning")
        each.add_argument("--modes", type=_modes, default=STARTING)
        each.add_argument("--budget", choices=tuple(LIMITS), default="equal")
        each.add_argument("--model", default=campaign.DEFAULT_MODEL)
        each.add_argument("--fast", default=campaign.DEFAULT_FAST)
        each.add_argument("--strong", default=campaign.DEFAULT_STRONG)
        each.add_argument("--cap", type=_cap, default=DEFAULT_CAP_USD)
        each.add_argument("--completes", default="")
    show, review = command("show", _show), command("review", _review)
    for each in (show, review):
        each.add_argument("campaign")
        each.add_argument("mission")
        each.add_argument("mode", choices=tuple(MODES))
        each.add_argument("series", type=int)
    review.add_argument("verdict", choices=("right", "wrong"))
    review.add_argument("--reason", required=True)
    command("report", _report).add_argument("campaigns", nargs="+")
    asked, talks = command("requests", _requests), command("conversations", _conversations)
    asked.add_argument("--model", default=requests.DEFAULT_FAST)
    talks.add_argument("--model", default=conversations.DEFAULT_MODEL)
    talks.add_argument("--tokens", type=int, default=conversations.SUMMARY_TOKENS)
    for each in (asked, talks):
        each.add_argument("what", choices=("plan", "run"))
        each.add_argument("--confirm")
    return parser


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
