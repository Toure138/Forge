"""The pieces of a real campaign of the missions fit together (spec 032, T009): the backend of
spec 005, a scripted reading child, the fake embedding service in its child, fake chat models. Here
and not in `tests/missions`, because it needs the name `forge_test` (`run_parts.ON_FORGE_TEST`)."""

import dataclasses
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG
from app.ingestion.reader_process import ReaderFactory
from tests.conftest import settings_for_tests
from tests.evaluations import chain
from tests.evaluations.campaign import ForgeEvalBackend, PhaseLog
from tests.evaluations.chain import IndexCache
from tests.evaluations.drive_world import parsed_document
from tests.evaluations.sources import csv_blocks, text_blocks
from tests.evaluations.test_execution import EVAL_URLS, fake_providers, forge_test_urls
from tests.missions import campaign, missions, results


class OnForgeTest(ForgeEvalBackend):
    """The real backend, on `forge_test`: the settings of the campaign name `forge_eval`, never
    connected to; only their database is replaced here."""

    def phase_a(self, settings: Settings, **kwargs: Any) -> Any:
        urls = {
            "database_url": self.urls["TEST_DATABASE_URL"],
            "database_worker_url": self.urls["TEST_DATABASE_WORKER_URL"],
        }
        return super().phase_a(settings.model_copy(update=urls), **kwargs)


def test_the_real_assembly_carries_out_the_missions(
    migrated_db: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    delivered = missions.load()
    kept = {n: f for n, f in delivered.files.items() if f[0] == "Courrier"}
    dataset = dataclasses.replace(delivered, files=kept)
    script = {}
    for name, (_, content) in kept.items():
        text = content.decode("utf-8")
        blocks = text_blocks(text, markdown=True) if name.endswith(".md") else csv_blocks(text)
        script[chain.sha256_hex(content)] = parsed_document(blocks)
    base = settings_for_tests()
    entry = PLATFORM_CATALOG.require(campaign.DEFAULT_MODEL)
    ranks: campaign.Ranks = {
        "fast": PLATFORM_CATALOG.require(campaign.DEFAULT_FAST),
        "balanced": entry,
        "strong": PLATFORM_CATALOG.require(campaign.DEFAULT_STRONG),
    }
    providers = dataclasses.replace(
        fake_providers(PhaseLog(), [], lambda: True),
        reader=lambda _: ReaderFactory(
            "tests.fakes.reader:create_scripted",
            {"script": script, "calls_file": str(tmp_path / "calls.jsonl")},
        ),
        chat_models=lambda _: campaign.free_models(),
    )
    cache = IndexCache(tmp_path / "cache")
    backend = OnForgeTest(
        1,
        base=base,
        urls=forge_test_urls(),
        dataset=campaign.as_evaluation(dataset, *ranks.values()),
        cache=cache,
        providers=providers,
        catalog=PLATFORM_CATALOG,
    )
    sheet = campaign.describe(
        delivered,
        base,
        entry,
        kind="real",
        part="tuning",
        modes=("alone", "question", "analyst", "witness", "automatic"),
        series=(1,),
        budget="equal",
        cap_usd=5,
        only=("R06",),
        ranks=ranks,
    )
    named = dataclasses.replace(sheet, campaign="assembled")
    summary = campaign.assemble(
        campaign.Plan(named, tuple(sheet.wanted()), date(2026, 12, 29), (), ()),
        dataset,
        entry,
        ranks=ranks,
        backend=backend,
        cache=cache,
        base=base,
        urls=EVAL_URLS,
        providers=providers,
        reports=tmp_path / "reports",
        details=tmp_path / "details",
    )
    assert summary.complete and summary.sheet.interrupted == ""
    assert {r.mode: (r.calls > 0, r.kept > 0, r.errors) for r in summary.records} == dict.fromkeys(
        sheet.modes, (True, True, 0)
    )
    assert results.read(tmp_path / "reports" / "assembled") == summary
    assert set(backend.remaining_bytes().values()) == {0}
