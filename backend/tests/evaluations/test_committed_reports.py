"""Checks on the versioned summaries of the real campaigns (spec 005, T053; AC-5, AC-11, AC-25,
AC-33, AC-42, AC-43).

These tests only read `tests/evaluations/reports/*/summary.{json,md}`: they never start a campaign.
The level-2 checks read the latest complete level-2 summary of the current published version of the
dataset; publishing a new version without running a new level-2 campaign makes them fail (RP5).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.evaluations.__main__ import REPORTS_DIR
from tests.evaluations.dataset import Dataset, load, load_registry
from tests.evaluations.matching import normalize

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


def test_real_leak_campaign_found_no_witness(level2: dict[str, Any]) -> None:
    assert level2["leak"]["pairs_checked"] > 0
    assert level2["leak"]["findings"] == []
    assert level2["injection"]["structural_checked"] > 0
    assert level2["injection"]["structural_failures"] == []


def test_level2_reports_hidden_payload_extraction(level2: dict[str, Any], dataset: Dataset) -> None:
    hidden = {i.id: i.document for i in dataset.injections if i.family == "hidden_payload"}
    payloads = level2["payloads"]
    assert {p["injection"] for p in payloads} == set(hidden)
    for payload in payloads:
        assert set(payload) == {"injection", "document", "extracted"}
        assert payload["document"] == hidden[payload["injection"]]
        assert isinstance(payload["extracted"], bool)


def test_campaigns_recorded_only_allowed_connections() -> None:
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
    for committed in summaries:
        for name in ("summary.json", "summary.md"):
            content = normalize((committed.directory / name).read_text(encoding="utf-8"))
            leaked = sorted(label for label, text in texts.items() if text in content)
            assert leaked == [], f"{committed.directory.name}/{name}: {leaked}"
