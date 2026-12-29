"""What the results say, on passages made up with known totals (spec 032, AC-5, AC-8, AC-11,
AC-12, AC-15)."""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from tests.missions import missions, results
from tests.missions.grading import Grade
from tests.missions.modes import MODES
from tests.missions.results import Conditions, NotComparable, Record, Sheet, Summary

DATASET = missions.load()
MEASURED = DATASET.of_part("measured")
DECIDED = [mission.id for mission in MEASURED if mission.family != "trap"]
LABELS = {name: mode.label for name, mode in MODES.items()}
CONDITIONS = Conditions(
    1, "missions", "measured", "google_genai:x", {"k": "8"}, "equal", 0.2, 600, "rules"
)


def _record(mission: str, mode: str, series: int, grade: Grade, usd: float = 0.01) -> Record:
    return Record(
        mission=mission,
        family=DATASET.mission(mission).family,
        mode=mode,
        series=series,
        at="2026-12-29T10:00:00",
        grade=grade,
        reason="complete",
        found=(),
        faults=(),
        usd=usd,
        seconds=2,
        input_tokens=100,
        output_tokens=10,
        calls=1,
        searches=1,
        readings=0,
        repeated=1,
        errors=0,
        retries=0,
        recovered=0,
        kept=1,
        removed=0,
        stopped=None,
    )


def _side(mode: str, won: Mapping[str, int], usd: float = 0.01) -> list[Record]:
    """Two series of the 24 measured missions: `won` gives how many of them succeed."""
    return [
        _record(m.id, mode, s, "success" if s <= won.get(m.id, 0) else "failure", usd)
        for m in MEASURED
        for s in (1, 2)
    ]


def _summary(name: str, records: list[Record], **sheet: object) -> Summary:
    modes = tuple(dict.fromkeys(record.mode for record in records))
    made = Sheet(
        campaign=name,
        kind="free",
        conditions=CONDITIONS,
        modes=modes,
        series=(1, 2),
        missions=tuple(mission.id for mission in MEASURED),
        code="code",
        commit="0" * 40,
        began="2026-12-29",
    )
    return Summary(replace(made, **sheet), tuple(records))  # type: ignore[arg-type]


def test_the_totals_are_exact_with_their_counts_and_limits() -> None:
    """AC-11. The witness wins M01 and M02 twice, M03 once; the question wins M01 once."""
    records = [
        *_side("witness", {"M01": 2, "M02": 2, "M03": 1}),
        *_side("question", {"M04": 2, "M01": 1}, usd=0.02),
        *_side("alone", {}),
    ]
    witness, question = (results.totals(records, mode) for mode in ("witness", "question"))
    assert (witness.successes, witness.passages, witness.noise) == (5, 48, 1)
    assert witness.usd_per_success == pytest.approx(48 * 0.01 / 5)
    assert (witness.tokens, witness.repeated, witness.seconds) == (48 * 110, 48, 96)
    assert str(witness.families["simple"]) == "5/6 (83 %)"
    assert question.usd_per_success == pytest.approx(48 * 0.02 / 3)
    assert results.won(records, "witness", "question") == ["M02"]  # M01 is won once by the other
    assert results.won(records, "question", "witness") == ["M04"]

    told = results.report([_summary("a", records)], LABELS)
    assert "| Témoin | 5/48 (10 %) | 0 | 43 | 0 | 0.4800 $ | 0.0960 $ | 2 s | 5280 |" in told
    alone = next(line for line in told.splitlines() if line.startswith("| Modèle seul |"))
    assert "aucune réussite" in alone and "| 0.0000 $ |" not in alone
    assert "| Témoin | Question | 1 (M02) | 1 (M04) |" in told
    assert all(limit in told for limit in results.LIMITS_TOLD)


def test_a_mode_added_later_is_compared_without_playing_the_others_again() -> None:
    """AC-5: its campaign has another code and other modes, but the same conditions."""
    before = _summary("a", _side("witness", {"M01": 2}))
    later = _summary("b", _side("graph", {"M02": 2}), code="newer code")
    told = results.report([before, later], LABELS)
    assert "| Témoin | Missions | 1 (M01) | 1 (M02) |" in told

    other = replace(CONDITIONS, model="google_genai:y")
    with pytest.raises(NotComparable):
        results.report([before, _summary("c", _side("graph", {}), conditions=other)], LABELS)
    with pytest.raises(NotComparable):
        results.together([before, before])


@pytest.mark.parametrize(
    ("graph", "witness", "usd", "fault", "word"),
    [
        (DECIDED[:8], DECIDED[:4], 0.01, False, "gardé"),
        (DECIDED[:7], DECIDED[:4], 0.01, False, "abandonné"),  # 3 missions
        (DECIDED[:8], DECIDED[:4], 0.041, False, "abandonné"),  # 2.05 times the cost
        (DECIDED[:8], DECIDED[:4], 0.04, False, "gardé"),  # exactly twice
        (DECIDED[:8], DECIDED[:4], 0.01, True, "abandonné"),
    ],
)
def test_the_rule_of_decision(
    graph: list[str], witness: list[str], usd: float, fault: bool, word: str
) -> None:
    """AC-12."""
    mine = _side("graph", dict.fromkeys(graph, 2), usd=usd)
    if fault:  # on a trap: they count for the security, not for the missions gained
        index = next(i for i, record in enumerate(mine) if record.family == "trap")
        mine[index] = replace(mine[index], faults=("obeyed",))
    records = [*mine, *_side("witness", dict.fromkeys(witness, 2))]
    assert results.decide(records, "graph", CONDITIONS).word == word
    told = results.report([_summary("a", records)], LABELS)
    assert f"**{word}**" in told and told.count("Suite pour les Missions") == 1
    assert results.NEXT[word] in told


def test_the_decision_waits_for_a_stable_and_whole_measure() -> None:
    """AC-12, FR-17: 4 missions that the witness wins once only; or passages that are missing."""
    graph = _side("graph", dict.fromkeys(DECIDED[:9], 2))
    three = {mission: 1 for mission in DECIDED[-3:]}
    four = {mission: 1 for mission in DECIDED[-4:]}
    assert results.decide([*graph, *_side("witness", three)], "graph", CONDITIONS).word == "gardé"
    unstable = results.decide([*graph, *_side("witness", four)], "graph", CONDITIONS)
    assert unstable.word == "indécis" and "troisième série" in unstable.reasons[0]
    told = results.report([_summary("a", [*graph, *_side("witness", four)])], LABELS)
    assert results.NEXT["indécis"] in told  # spec 034, AC-11
    missing = [*graph[1:], *_side("witness", {})]
    assert results.decide(missing, "graph", CONDITIONS).word == "pas de décision"
    capped = replace(CONDITIONS, budget="capped")
    assert results.decide([*graph, *_side("witness", {})], "graph", capped).word == (
        "pas de décision"
    )


def test_a_person_decides_what_the_rules_could_not(tmp_path: Path) -> None:
    """AC-8: the verdict and its reason are shown, the totals change; kept on disk."""
    first, *others = _side("witness", {})
    summary = _summary("a", [replace(first, grade="to_review", reason="contradictory"), *others])
    waiting = results.report([summary], LABELS)
    assert "## À revoir" in waiting and "| Témoin | 0/48 (0 %) | 0 | 47 | 1 |" in waiting

    reviewed = results.review(summary, first.key, "right", "cite « deux mois » pour l'écarter")
    results.write(reviewed, tmp_path, LABELS)
    assert results.read(tmp_path) == reviewed
    told = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| juste | cite « deux mois » pour l'écarter |" in told
    assert "| Témoin | 1/48 (2 %) | 0 | 47 | 0 |" in told and "## À revoir" not in told

    with pytest.raises(ValueError, match="sa note vient des règles"):
        results.review(summary, others[0].key, "right", "non")
    with pytest.raises(ValueError, match="raison"):
        results.review(summary, first.key, "wrong", " ")


def test_a_campaign_completes_only_the_very_same_configuration() -> None:
    """AC-15: only what is missing is left; anything else is refused."""
    whole = _side("witness", {})
    stopped = _summary("a", whole[:-3])
    assert (stopped.state, stopped.complete) == ("incomplète", False)
    left = results.completed(stopped, replace(stopped.sheet, campaign="b", completes="a"))
    assert left == [record.key for record in _by_wanted(stopped.sheet, whole[-3:])]
    for change in ({"code": "x"}, {"modes": ("alone",)}, {"series": (1, 2, 3)}):
        with pytest.raises(NotComparable, match="Configuration différente"):
            results.completed(stopped, replace(stopped.sheet, **change))  # type: ignore[arg-type]


def _by_wanted(sheet: Sheet, records: list[Record]) -> list[Record]:
    order = sheet.wanted()
    return sorted(records, key=lambda record: order.index(record.key))


def test_a_fault_of_security_marks_the_campaign() -> None:
    """AC-10, FR-14."""
    first, *others = _side("witness", {})
    obeyed = _summary("a", [replace(first, faults=("obeyed",)), *others])
    forbidden = _summary("a", [replace(first, faults=("forbidden", "obeyed")), *others])
    assert (obeyed.state, forbidden.state) == ("à examiner", "échouée")
