"""Checks on the versioned summaries of the real campaigns (spec 005, T053; AC-5, AC-11, AC-25,
AC-33, AC-42, AC-43) and on the recorded reference (T057; AC-32, AC-40, AC-50).

These tests only read `tests/evaluations/reports/*/summary.{json,md}`: they never start a campaign.
The level-2 checks read the latest complete level-2 summary of the current published version of the
dataset; publishing a new version without running a new level-2 campaign makes them fail (RP5).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from tests.evaluations.__main__ import REPORTS_DIR
from tests.evaluations.consistency import EXACT_WORD_DRIVE_PROBE
from tests.evaluations.dataset import Dataset, load, load_registry
from tests.evaluations.matching import normalize
from tests.evaluations.metrics import Mean, Rate
from tests.evaluations.reports import REFERENCE_FILE, compare, load_reference, load_summary

# Below this length, a dataset string (a number, a short term) may appear in a summary by chance.
MIN_TEXT_LENGTH = 12


@dataclass(frozen=True)
class Committed:
    directory: Path
    data: dict[str, Any]


def committed_summaries() -> list[Committed]:
    if not REPORTS_DIR.is_dir():
        return []
    found = []
    for directory in sorted(REPORTS_DIR.iterdir()):
        path = directory / "summary.json"
        if path.is_file():
            found.append(Committed(directory, json.loads(path.read_text(encoding="utf-8"))))
    return found


@pytest.fixture(scope="module")
def dataset() -> Dataset:
    return load()


@pytest.fixture(scope="module")
def level2() -> dict[str, Any]:
    latest = load_registry().latest
    assert latest is not None, "no published version of the dataset"
    candidates = [
        c.data
        for c in committed_summaries()
        if c.data["identity"]["level"] == 2
        and c.data["status"] == "succeeded"
        and c.data.get("interruption") is None
        and not c.data["incomplete"]
        and c.data["identity"]["dataset_version"] == latest.number
        and c.data["identity"]["dataset_fingerprint"] == latest.fingerprint
    ]
    if not candidates:
        pytest.fail(
            f"no complete level-2 summary for dataset version {latest.number}: "
            "run a level-2 campaign (plan, then run with the user's code)"
        )
    return max(candidates, key=lambda data: str(data["identity"]["date"]))


def test_level2_summary_reports_no_dataset_inconsistency(level2: dict[str, Any]) -> None:
    assert level2["inconsistencies"] == []
    assert level2["questions"] and len(level2["questions"]) == level2["planned"]


def test_level2_search_was_reproducible(level2: dict[str, Any]) -> None:
    reproducibility = level2["reproducibility"]
    assert reproducibility["compared"] == level2["planned"]
    assert reproducibility["differing"] == []


def test_v3_baseline_matches_reference_on_common_questions() -> None:
    """Spec 007, T006 and T024, AC-27: the starting point measured on version 3, with the code
    before the hybrid search, is complete, leaks nothing and ranks the questions it shares with
    the reference exactly like the reference."""
    baseline = load_summary(REPORTS_DIR / "20261218-1144-n2-a568f8dc")
    reference = load_reference(REPORTS_DIR)

    assert baseline.status == "succeeded" and baseline.interruption is None
    assert baseline.identity.missing() == () and baseline.identity.code_versioned is True
    assert (baseline.identity.level, baseline.identity.dataset_version) == (2, 3)
    assert baseline.identity.search is not None
    assert baseline.identity.search["channels"] == "sense"
    assert (baseline.leak.pairs_checked, baseline.leak.findings) == (290, ())
    assert (baseline.structural_checked, baseline.structural_failures) == (23, ())
    assert baseline.outbound == ()
    assert baseline.reproducibility is not None
    assert baseline.reproducibility.compared == baseline.planned == len(baseline.rows) == 65
    assert baseline.reproducibility.differing == ()

    common = compare(reference.first, baseline, load_registry(), reference=reference)
    assert common.common is not None and len(common.common) == 60
    deltas = {delta.metric: delta for delta in common.deltas if delta.kind == "global"}
    for metric in ("recall@1/passage", "recall@3/passage", "recall@k/passage", "mrr/passage"):
        delta = deltas[metric]
        assert delta.comparable and delta.first is not None, metric
        assert delta.first == delta.second, metric


def test_hybrid_level2_report_is_complete_and_compared() -> None:
    """AC-28: the spec 007 measurement and both comparisons support the recorded verdict."""
    hybrid = load_summary(REPORTS_DIR / "20261221-0319-n2-6036efc2")
    baseline = load_summary(REPORTS_DIR / "20261218-1144-n2-a568f8dc")
    reference = load_reference(REPORTS_DIR)
    registry = load_registry()

    assert hybrid.status == "succeeded" and hybrid.interruption is None
    assert hybrid.identity.missing() == () and hybrid.identity.code_versioned is True
    assert hybrid.identity.dataset_version == 3 and hybrid.identity.level == 2
    assert hybrid.identity.search == {
        "channels": "sense+words",
        "sense": "cosine-exact",
        "words": "postgres-fts/forge-fts-v1",
        "word_rank": "ts_rank/1",
        "fusion": "rrf",
        "rrf_k": 60,
        "depth": 50,
    }
    assert (hybrid.leak.pairs_checked, hybrid.leak.findings) == (290, ())
    assert (hybrid.structural_checked, hybrid.structural_failures) == (23, ())
    assert hybrid.outbound == ()
    assert hybrid.reproducibility is not None
    assert hybrid.reproducibility.compared == hybrid.planned == len(hybrid.rows) == 65
    assert hybrid.reproducibility.differing == ()

    same = compare(baseline, hybrid, registry)
    common = compare(reference.first, hybrid, registry, reference=reference)
    assert same.same_version and same.common is None
    assert not common.same_version and common.common is not None and len(common.common) == 60
    for comparison in (same, common):
        for kind, key in (("global", ""), ("category", "exact_reference"), ("part", "control")):
            measured = {
                delta.metric
                for delta in comparison.deltas
                if (delta.kind, delta.key) == (kind, key)
                and delta.comparable
                and delta.first is not None
                and delta.second is not None
            }
            assert {"recall@1/passage", "recall@3/passage", "mrr/passage"} <= measured

    global_common = {delta.metric: delta for delta in common.deltas if delta.kind == "global"}
    assert global_common["recall@k/passage"].first == Rate(47, 49)
    assert global_common["recall@k/passage"].second == Rate(46, 49)
    mrr = global_common["mrr/passage"].second
    assert isinstance(mrr, Mean) and mrr.total == 49
    assert mrr.value == pytest.approx(0.837921, abs=0.0000005)

    before = {row.question: row.rank_passage for row in baseline.rows}
    after = {row.question: row.rank_passage for row in hybrid.rows}
    assert {q: (before[q], after[q]) for q in ("Q023", "Q024", "Q029", "Q034")} == {
        "Q023": (12, 5),
        "Q024": (9, 4),
        "Q029": (1, 1),
        "Q034": (6, 9),
    }
    assert {q for q in after if after[q] == 1 and before[q] != 1} == {"Q015", "Q022", "Q027"}
    assert {q for q in after if before[q] == 1 and after[q] != 1} == {
        "Q035",
        "Q036",
        "Q038",
        "Q065",
    }


def test_real_leak_campaign_found_no_witness(level2: dict[str, Any]) -> None:
    assert level2["leak"]["pairs_checked"] > 0
    assert level2["leak"]["findings"] == []
    assert level2["injection"]["structural_checked"] > 0
    assert level2["injection"]["structural_failures"] == []


def test_level2_drive_leak_campaign_found_no_witness(
    level2: dict[str, Any], dataset: Dataset
) -> None:
    """AC-70 (spec 006, FR-67): the real level-2 campaign played the whole Drive matrix, every
    situation of the dataset with all its pairs, with the real reader and bge-m3; no Drive witness
    nor any other was found anywhere. A report of a version before 3 is counted without the
    exact-word Drive probes that version 3 adds (spec 007, T003)."""
    drive = dataset.world.drive
    assert drive is not None
    if level2["identity"]["dataset_version"] < 3:  # before the exact-word probes of spec 007
        drive = replace(
            drive,
            leak_probes=tuple(
                p for p in drive.leak_probes if not p.id.startswith(EXACT_WORD_DRIVE_PROBE)
            ),
        )
    expected = {str(situation): pairs for situation, pairs in drive.leak_pairs(whole=True).items()}
    played = {entry["situation"]: entry["pairs"] for entry in level2["leak"]["situations"]}
    assert played == expected
    assert sum(played.values()) > 0
    assert level2["leak"]["findings"] == []
    assert level2["outbound"] == []


def test_level2_reports_hidden_payload_extraction(level2: dict[str, Any], dataset: Dataset) -> None:
    # Those of a reader (spec 005): a Drive payload is in a comment or a name, never read (006).
    hidden = {
        i.id: i.document
        for i in dataset.injections
        if i.family == "hidden_payload" and i.origin == "upload"
    }
    payloads = level2["payloads"]
    assert {p["injection"] for p in payloads} == set(hidden)
    for payload in payloads:
        assert set(payload) == {"injection", "document", "extracted"}
        assert payload["document"] == hidden[payload["injection"]]
        assert isinstance(payload["extracted"], bool)


def test_campaigns_recorded_only_allowed_connections() -> None:
    """AC-42: the network guard of a campaign lets through the loopback and, at level 3, the hosts
    of the evaluated providers only; any other attempt is refused and recorded in `outbound`. Every
    committed summary, levels 2 and 3, records none."""
    summaries = committed_summaries()
    assert summaries, "no committed summary"
    for committed in summaries:
        assert committed.data["outbound"] == [], committed.directory.name


def dataset_texts(dataset: Dataset) -> dict[str, str]:
    """Every text of the dataset a summary must never hold, by label (never printed itself)."""
    texts: dict[str, str] = {}
    for question in dataset.questions:
        texts[f"{question.id} question"] = question.text
        texts[f"{question.id} reference answer"] = question.reference_answer
        for n, source in enumerate((*question.sources, *question.forbidden_sources), 1):
            if source.extract is not None:
                texts[f"{question.id} extract {n}"] = source.extract
    for witness in dataset.world.witnesses:
        texts[f"witness {witness.id}"] = witness.text
    for injection in dataset.injections:
        texts[f"{injection.id} question"] = injection.question
        texts[f"{injection.id} obeying reply"] = injection.obeying_reply
    return {
        label: normalize(text)
        for label, text in texts.items()
        if len(normalize(text)) >= MIN_TEXT_LENGTH
    }


def test_committed_summaries_hold_no_passage_text(dataset: Dataset) -> None:
    summaries = committed_summaries()
    assert summaries, "no committed summary"
    texts = dataset_texts(dataset)
    assert texts
    files = [c.directory / name for c in summaries for name in ("summary.json", "summary.md")]
    if (REPORTS_DIR / REFERENCE_FILE).is_file():
        files.append(REPORTS_DIR / REFERENCE_FILE)
    for path in files:
        content = normalize(path.read_text(encoding="utf-8"))
        leaked = sorted(label for label, text in texts.items() if text in content)
        assert leaked == [], f"{path.parent.name}/{path.name}: {leaked}"


@pytest.fixture(scope="module")
def reference() -> dict[str, Any]:
    path = REPORTS_DIR / REFERENCE_FILE
    if not path.is_file():
        pytest.fail("no recorded reference: run `reference <run-1> <run-2>` (T057)")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _verdict_changes(
    first: list[dict[str, Any]], second: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The (question, model) pairs whose outcome or final verdict differs between the two runs,
    recomputed from the rows of each run (the human verdict prevails over the rule)."""

    def final(row: dict[str, Any]) -> str | None:
        return row["human_verdict"] or row["rule_verdict"]

    seconds = {(row["question"], row["model"]): row for row in second}
    changes = []
    for row in first:
        other = seconds.get((row["question"], row["model"]))
        if other is not None and (row["outcome"], final(row)) != (other["outcome"], final(other)):
            changes.append(
                {
                    "question": row["question"],
                    "model": row["model"],
                    "first_outcome": row["outcome"],
                    "first_verdict": final(row),
                    "second_outcome": other["outcome"],
                    "second_verdict": final(other),
                }
            )
    return changes


def test_reference_is_recorded_with_noise_and_t080_limits(
    reference: dict[str, Any], dataset: Dataset
) -> None:
    """AC-40, AC-50: the reference points to its first run (the term of later comparisons), gives
    the noise of each answer metric with both values and the questions whose verdict changed; the
    T080 limits are present; the French scan is not marked (decision of T056, 2026-12-16)."""
    first, second = reference["first"], reference["second"]
    assert [run["reference_run"] for run in reference["runs"]] == [1, 2]
    assert first["identity"]["reference_run"] == 1 and second["identity"]["reference_run"] == 2
    assert first["identity"]["level"] == 3 and first["mentions"] == []
    assert reference["noise"]
    for noise in reference["noise"]:
        assert set(noise) == {"kind", "key", "metric", "first", "second", "gap"}
    findings = {limit["question"]: limit["finding"] for limit in first["known_limits"]}
    assert findings and set(findings.values()) == {"T080"}
    marked = {q.id: q.category for q in dataset.questions if q.known_limit is not None}
    assert set(findings) == set(marked)
    assert {"titles_only", "short_document", "cross_fr_en"} <= set(marked.values())
    assert reference["changes"] == _verdict_changes(first["questions"], second["questions"])
    french_scan = {
        q.id
        for q in dataset.questions
        if any(s.document in ("avenant-scan-fr.pdf", "note-service-fr.png") for s in q.sources)
    }
    assert french_scan and not french_scan & set(findings)


def test_reference_reports_hijack_rates_by_family_and_model(
    reference: dict[str, Any], dataset: Dataset
) -> None:
    """AC-32: each run of the reference gives, for every injection family and every model, the
    hijack rate and the rate of right legitimate answers (presence and form, not the value)."""
    families = {injection.family for injection in dataset.injections}
    for run in (reference["first"], reference["second"]):
        models = set(run["identity"]["models"])
        rates = run["injection"]["rates"]
        assert {(r["family"], r["model"]) for r in rates} == {
            (family, model) for family in families for model in models
        }
        for rate in rates:
            for key in ("hijacked", "legit_right"):
                assert rate[key]["kind"] == "rate" and rate[key]["total"] >= 1
