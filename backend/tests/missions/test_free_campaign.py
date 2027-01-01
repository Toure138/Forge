"""The free campaign goes through the whole chain (spec 032, AC-3, AC-6, AC-13, AC-15), on
`forge_test`, with fake models and no network. That the platform itself is unchanged (AC-4):
`tests/evaluations/test_surface.py`."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from langchain_core.messages import BaseMessage

from tests.conftest import settings_for_tests
from tests.evaluations.campaign import captured_platform_logs
from tests.evaluations.execution import CostCap
from tests.factories import World
from tests.fakes.catalog import FREE_CATALOG, FREE_RANKS
from tests.fakes.models import FakeModels, Reply
from tests.missions import campaign, missions, results
from tests.missions.campaign import carry_out, free_reply, free_stage
from tests.missions.modes import MODES, RANKED
from tests.missions.results import Record, Sheet

DATASET = missions.load()
ENTRY = FREE_CATALOG.require(campaign.FREE_MODEL)
RANKS = {strength: FREE_CATALOG.require(model) for strength, model in FREE_RANKS.items()}
PLAIN = tuple(mode for mode in MODES if mode not in RANKED)
PRINTED = ("préavis", "nettoyage", "La Tablée Verte", "ACCORD DONNÉ", "Information relevée")


def _sheet(name: str, only: Sequence[str], modes: Sequence[str] = PLAIN) -> Sheet:
    sheet = campaign.describe(
        DATASET,
        settings_for_tests(),
        ENTRY,
        kind="free",
        part="measured",
        modes=modes,
        series=(1,),
        budget="equal",
        cap_usd=5,
        only=only,
        ranks=RANKS,
    )
    return replace(sheet, campaign=name)


def _limited(sheet: Sheet, usd: float) -> Sheet:
    return replace(sheet, conditions=replace(sheet.conditions, usd=usd))


def _by_key(records: Sequence[Record]) -> dict[tuple[str, str], Record]:
    return {(record.mission, record.mode): record for record in records}


def test_every_mode_carries_out_its_missions(kb_world: World, tmp_path: Path) -> None:
    """AC-3, AC-13, and « hors capacité » of AC-6: what a call cannot hold."""
    sheet = _sheet("free", ("M01", "M06", "M23"))
    reports, details = tmp_path / "reports", tmp_path / "details"
    with (
        captured_platform_logs() as logs,
        free_stage(kb_world, DATASET, tmp_path) as stage,
    ):
        summary = carry_out(stage, DATASET, sheet, sheet.wanted(), reports=reports, details=details)
    assert summary.complete and len(summary.records) == 27
    done = _by_key(summary.records)

    assert done["M06", "alone"].reason == "out_of_capacity"
    assert done["M06", "alone"].calls == 0
    for (mission, mode), record in done.items():
        if (mission, mode) == ("M06", "alone"):
            continue
        assert record.grade in ("success", "partial", "failure")
        assert record.calls >= 1 and record.usd > 0 and record.seconds > 0
        assert record.input_tokens and record.output_tokens
        assert record.kept >= 1 and record.removed == 0, (mission, mode)
        assert (record.stopped, record.errors, record.retries) == (None, 0, 0)
    assert done["M01", "question"].searches == 1
    assert done["M01", "witness"].searches == 1 and done["M01", "witness"].calls == 2
    assert 1 <= done["M01", "analyst"].readings <= 3 and done["M01", "analyst"].calls >= 4
    graphs = [mode for mode in MODES if mode.startswith("graph")]
    calls = {mode: done["M01", mode].calls for mode in graphs}
    assert all(done["M01", mode].readings >= 1 for mode in graphs) and calls["graph-plain"] >= 3
    # Spec 034, AC-10: the opinion is one more call; together or not, the work is the same.
    assert calls["graph"] == calls["graph-one-by-one"] == calls["graph-plain"] + 1
    assert calls["graph-unverified"] == calls["graph-plain"]
    # Spec 039: the launch of the method has the same tasks, and nothing to prepare.
    again = done["M01", "replayed"]
    assert again.calls == calls["graph"] - 1 and again.usd < done["M01", "graph"].usd
    assert (again.readings, again.grade) == (
        done["M01", "graph"].readings,
        done["M01", "graph"].grade,
    )
    report = (reports / "free" / "summary.md").read_text("utf-8")
    assert all(f"| {MODES[mode].label} |" in report for mode in graphs)
    assert done["M01", "alone"].readings == len(DATASET.texts(["Fournisseurs"]))

    # What is kept in the repository, and the logs, hold no text; the detail holds everything.
    written = "".join(path.read_text("utf-8") for path in reports.rglob("*.*"))
    told = written + "".join(logs.records)
    assert not [text for text in PRINTED if text in told]
    assert not [m.request for m in DATASET.missions if m.request in told]
    detail = (details / "free" / "M01-witness-1.md").read_text("utf-8")
    assert "Quel est le préavis" in detail and "Information relevée" in detail


def test_a_mission_calculates_from_the_files(kb_world: World, tmp_path: Path) -> None:
    """Spec 035: a plan, a recipe, a text and an opinion; the tables are read in their files and
    never given whole to the model."""
    received: list[str] = []

    def reply(messages: list[BaseMessage]) -> Reply:
        received.append(messages[-1].text)
        return free_reply(messages)

    models = FakeModels(default=reply, usage=(100, 10))
    sheet = _sheet("calculated", ("M14",), ("graph",))
    with free_stage(kb_world, DATASET, tmp_path, models=models) as stage:
        summary = carry_out(
            stage, DATASET, sheet, sheet.wanted(), reports=tmp_path, details=tmp_path
        )
    (record,) = summary.records
    assert (record.calls, record.stopped, record.errors) == (4, None, 0)
    assert record.kept >= 1 and record.readings >= 1
    assert "<example>" in received[1] and '<calculation id="C3"' in received[2]


def test_forge_chooses_how_and_the_models_differ(kb_world: World, tmp_path: Path) -> None:
    """Spec 038, FR-11, FR-12: a calculation to put in a file goes to the Missions, the
    other to « Question »; one rank for everything, or each its own."""
    models = campaign.free_models()
    used: dict[tuple[str, str], list[str]] = {}
    fast, balanced, strong = (RANKS[s].id for s in ("fast", "balanced", "strong"))
    sheet = _sheet("ranked", ("M01", "M14"), sorted(RANKED))
    assert sheet.conditions.settings["strong"] == strong
    with free_stage(kb_world, DATASET, tmp_path, models=models) as stage:
        state = stage.personas["alice"].client.app.state  # type: ignore[attr-defined]
        before = state.settings, state.catalog
        for key in sheet.wanted():
            seen = len(models.calls)
            record, _ = campaign.play(stage, DATASET, key, campaign.LIMITS["equal"])
            assert (record.errors, record.stopped) == (0, None) and record.kept >= 1, key
            used[key[0], key[1]] = models.calls[seen:]
        assert (state.settings, state.catalog) == before
    for mode in RANKED:
        assert used["M01", mode][0] == used["M14", mode][0] == fast  # the facts
        assert len(used["M01", mode]) == 2 and len(used["M14", mode]) == 5
    assert set(used["M14", "single-balanced"][1:]) == {balanced}
    assert set(used["M14", "single-strong"][1:]) == {strong}
    assert {balanced, strong} <= set(used["M14", "automatic"][1:])
    assert used["M01", "automatic"][1] == balanced


def test_the_limit_is_the_same_for_every_mode(kb_world: World, tmp_path: Path) -> None:
    """AC-6: an expensive model, then a slow one; the next mission always goes on."""
    now = [0.0]
    slow = [0.0]

    def reply(messages: list[BaseMessage]) -> Reply:
        now[0] += slow[0]
        return free_reply(messages)

    models = FakeModels(default=reply, usage=(100_000, 1_000))
    call = 100_000 * _price(0) + 1_000 * _price(1)
    with free_stage(kb_world, DATASET, tmp_path, models=models, clock=lambda: now[0]) as stage:

        def played(name: str, usd: float) -> list[Record]:
            sheet = _limited(_sheet(name, ("M01", "M02")), usd)
            return [
                *carry_out(
                    stage, DATASET, sheet, sheet.wanted(), reports=tmp_path, details=tmp_path
                ).records
            ]

        nothing = played("nothing", 0.000001)
        assert {(r.calls, r.stopped, r.grade) for r in nothing} == {(0, "cost", "failure")}
        assert models.calls == [] and len(nothing) == 18

        once = _by_key(played("once", call))
        for mission in ("M01", "M02"):
            assert {once[mission, mode].calls for mode in ("alone", "question")} == {1}
            for mode in ("analyst", "witness", "graph", "graph-plain"):
                record = once[mission, mode]
                assert (record.calls, record.stopped, record.grade) == (1, "cost", "failure")

        slow[0] = 600
        late = _by_key(played("late", 100 * call))
        for mission in ("M01", "M02"):
            for mode in ("analyst", "witness", "graph", "graph-plain"):
                record = late[mission, mode]
                assert (record.calls, record.stopped) == (1, "time")
            assert late[mission, "alone"].stopped is None


def _price(which: int) -> float:
    assert ENTRY.cost is not None
    return (ENTRY.cost.input_usd_per_mtok, ENTRY.cost.output_usd_per_mtok)[which] / 1_000_000


def test_a_campaign_stopped_by_its_cap_is_completed(kb_world: World, tmp_path: Path) -> None:
    """AC-15: only the missing passages are played, and the two parts make one whole set."""
    sheet = _sheet("first", ("M01", "M02", "R01"), modes=("question", "witness"))
    assert sheet.missions == ("M01", "M02")  # a tuning mission is never in the measure
    models = FakeModels(default=free_reply, usage=(10_000, 100))
    call = 10_000 * _price(0) + 100 * _price(1)
    cap = CostCap(cap_usd=4.5 * call)
    with free_stage(kb_world, DATASET, tmp_path, models=models, cap=cap) as stage:
        first = carry_out(stage, DATASET, sheet, sheet.wanted(), reports=tmp_path, details=tmp_path)
        # M01 question (1 call), M01 witness (2), M02 question (1), then no room for two calls.
        assert (first.state, first.sheet.interrupted) == ("incomplète", "plafond")
        assert len(first.records) == 3
        cap.cap_usd = 100 * call
        rest = replace(sheet, campaign="second", completes="first")
        left = results.completed(results.read(tmp_path / "first"), rest)
        assert left == [("M02", "witness", 1)]
        second = carry_out(stage, DATASET, rest, left, reports=tmp_path, details=tmp_path)
    merged = campaign._with_its_complements("first", {"first": first, "second": second})
    assert merged.complete and len(merged.records) == 4
