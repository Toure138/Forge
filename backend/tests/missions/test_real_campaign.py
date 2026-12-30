"""A real campaign never starts alone (spec 032, AC-14, AC-15). Nothing here calls a model: the
announcement and the refusals only."""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import settings_for_tests
from tests.evaluations.campaign import RealProviders
from tests.evaluations.execution import CampaignRefused, MemoryReading
from tests.missions import __main__ as cli
from tests.missions import campaign, missions, results
from tests.missions.campaign import Plan, plan, start
from tests.missions.modes import MODES
from tests.missions.results import Record, Summary

DATASET = missions.load()
SETTINGS = settings_for_tests()
DAY = date(2026, 12, 29)
LABELS = {name: mode.label for name, mode in MODES.items()}


def _plan(reports: Path, **options: Any) -> Plan:
    given: dict[str, Any] = {"part": "tuning", "day": DAY, "reports": reports, **options}
    return plan(DATASET, SETTINGS, **given)


def _played(made: Plan, name: str, keys: int, reports: Path) -> Summary:
    """What a real campaign of `made` would have written, `keys` passages in."""
    records = tuple(
        Record(
            mission=mission,
            family=DATASET.mission(mission).family,
            mode=mode,
            series=series,
            at="2026-12-29T10:00:00",
            grade="success",
            reason="complete",
            found=(),
            faults=(),
            usd=0.03,
            seconds=20,
            input_tokens=1,
            output_tokens=1,
            calls=1,
            searches=0,
            readings=0,
            repeated=0,
            errors=0,
            retries=0,
            recovered=0,
            kept=0,
            removed=0,
            stopped=None,
        )
        for mission, mode, series in made.keys[:keys]
    )
    summary = Summary(replace(made.sheet, campaign=name), records)
    results.write(summary, reports / name, LABELS)
    return summary


def test_the_announcement_says_everything(tmp_path: Path) -> None:
    """AC-14: Gemini 3.8 Flash, the maximal cost, the missions, the modes, the memory."""
    made = _plan(tmp_path, memory=lambda: MemoryReading(6.0, "test"))
    told = "\n".join(made.lines)
    assert made.refusals == () and len(made.keys) == 24
    assert made.code is not None and f"Code de confirmation : {made.code}" in told
    for text in (
        "missions de réglage, jeu version 1",
        "Gemini 3.8 Flash (`google_genai:gemini-3.8-flash`)",
        "Modes : Modèle seul, Question, Analyste, Témoin",
        "Passages : 24 (6 missions, 4 modes, 1 série(s))",
        "0.20 $ et 10 minutes au plus par passage",
        "Coût maximal : 4.80 $ (plafond de la campagne : 5.00 $",
        "Durée maximale : 4.0 heures",
        "4.0 Gio libres exigés, 6.0 Gio disponibles",
    ):
        assert text in told


def test_a_mode_that_does_the_work_twice_says_so(tmp_path: Path) -> None:
    """Spec 039: the launch of a method needs the Mission that it comes from, which costs too."""
    told = "\n".join(_plan(tmp_path, modes=("graph", "replayed")).lines)
    assert "Passages : 12" in told and "Coût maximal : 3.60 $" in told
    assert "« Missions, rejouée en méthode » fait la demande deux fois" in told


def test_the_measure_waits_for_the_tuning_missions(tmp_path: Path) -> None:
    """AC-14, FR-22: the whole tuning set, in the same conditions; it then gives the estimate."""
    refused = _plan(tmp_path, part="measured")
    assert refused.code is None and "missions de réglage" in refused.refusals[0]

    tuning = _plan(tmp_path)
    _played(tuning, "tuning", 23, tmp_path)
    assert _plan(tmp_path, part="measured").code is None  # one passage is missing

    _played(tuning, "tuning", 24, tmp_path)
    made = _plan(tmp_path, part="measured")
    told = "\n".join(made.lines)
    assert made.code is not None and len(made.keys) == 192
    assert "Estimation d'après les missions de réglage : 5.76 $, 64 minutes" in told
    assert "Si tous les passages atteignaient leur limite : 38.40 $, soit 8 campagnes" in told
    assert _plan(tmp_path, part="measured", budget="capped").code is None


def test_no_call_without_the_code_of_this_campaign_and_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-14. With the right code, a test is still refused before anything."""
    touched: list[str] = []
    providers = RealProviders(
        chat_models=lambda _: pytest.fail("a model was asked for"),
        memory=lambda: touched.append("memory") or MemoryReading(6.0, "test"),  # type: ignore[func-returns-value]
        ollama_idle=lambda _: touched.append("ollama"),
    )
    made = _plan(tmp_path)
    codes = {
        _plan(tmp_path, day=DAY + timedelta(days=1)).code,
        _plan(tmp_path, cap_usd=4.0).code,
        _plan(tmp_path, modes=("witness",)).code,
    }
    assert None not in codes and made.code not in codes and len(codes) == 3
    for code in (None, "", "00000000", *codes):
        started = start(
            made,
            code,
            DATASET,
            base=SETTINGS,
            urls={},
            providers=providers,
            reports=tmp_path,
            details=tmp_path,
        )
        assert started is None
    with pytest.raises(CampaignRefused, match="pytest"):
        start(made, made.code, DATASET, base=SETTINGS, urls={}, providers=providers)
    assert touched == [] and list(tmp_path.iterdir()) == []

    # The command shows the announcement again instead of starting.
    monkeypatch.setattr(cli, "Settings", settings_for_tests)
    monkeypatch.setattr(campaign, "start", lambda *_, **__: pytest.fail("started"))
    said: list[str] = []
    assert cli.main(["run", "--real", "--confirm", "00000000"], out=said.append) == 1
    assert said[0].startswith("Aucun appel") and "Code de confirmation" in said[1]


def test_only_the_same_configuration_is_completed(tmp_path: Path) -> None:
    """AC-15: the passages that are missing, or a refusal."""
    first = _plan(tmp_path)
    _played(first, "first", 20, tmp_path)
    rest = _plan(tmp_path, completes="first")
    assert rest.keys == first.keys[20:] and rest.code is not None
    assert "Passages : 4 " in "\n".join(rest.lines)

    other = _plan(tmp_path, completes="first", modes=("witness",))
    assert other.code is None and "Configuration différente" in other.refusals[0]
    with pytest.raises(CampaignRefused, match="inconnue"):
        _plan(tmp_path, completes="absent")

    _played(rest, "second", 4, tmp_path)
    assert "déjà complète" in _plan(tmp_path, completes="first").refusals[0]
    assert _plan(tmp_path, part="measured").code is not None  # the two parts make the set


def test_an_unpublished_dataset_or_an_unknown_price_is_refused(tmp_path: Path) -> None:
    later = replace(DATASET, version=99)
    made = plan(later, SETTINGS, part="tuning", day=DAY, reports=tmp_path)
    assert made.code is None and "n'est pas publiée" in made.refusals[0]
