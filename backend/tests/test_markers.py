"""Opt-in markers (spec 004, T037; AC-86, RP16, plan R16 and P19).

`live` (real LLM providers, paid), `infra` (Docker and the scripts) and `models` (the real local
models: Docling, OCR, bge-m3) never run in the normal suite nor in `check.ps1`: each needs its
variable at "1". A test with two of them (AC-89, AC-90: `live` and `models`) needs both variables.
The collection hook of `tests/conftest.py` is called directly on stand-in items.
"""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from tests.conftest import OPT_IN_MARKERS, pytest_collection_modifyitems

VARIABLES = {"live": "RUN_LIVE", "infra": "RUN_INFRA", "models": "RUN_MODELS"}


@dataclass
class Item:
    """Stands for a collected `pytest.Item`: its markers, its keywords (names of the test, of its
    parameters, of its folders) and the markers added to it."""

    markers: set[str]
    keywords: set[str]
    added: list[Any] = field(default_factory=list)

    def get_closest_marker(self, name: str) -> Any:
        return SimpleNamespace(name=name) if name in self.markers else None

    def add_marker(self, marker: Any) -> None:
        self.added.append(marker)

    @property
    def skipped(self) -> bool:
        return any(getattr(m, "name", None) == "skip" for m in self.added)


def _collect(*markers: str, keywords: tuple[str, ...] = ()) -> Item:
    item = Item(markers=set(markers), keywords={"test_something", *markers, *keywords})
    pytest_collection_modifyitems(None, [item])  # type: ignore[arg-type,list-item]
    return item


@pytest.fixture
def no_opt_in(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for variable in VARIABLES.values():
        monkeypatch.delenv(variable, raising=False)
    return monkeypatch


def test_every_opt_in_marker_is_known() -> None:
    assert {marker: variable for marker, (variable, _) in OPT_IN_MARKERS.items()} == VARIABLES


def test_markers_are_registered(pytestconfig: pytest.Config) -> None:
    registered = {line.split(":", 1)[0] for line in pytestconfig.getini("markers")}
    assert set(VARIABLES) <= registered


@pytest.mark.parametrize("marker", ["live", "infra", "models"])
def test_opt_in_markers_are_skipped_by_default(no_opt_in: pytest.MonkeyPatch, marker: str) -> None:
    """AC-86: without its variable, a marked test is skipped; with it at "1", it runs; any other
    value is not consent. An unmarked test always runs."""
    variable = VARIABLES[marker]
    assert _collect(marker).skipped
    reasons = [m.kwargs["reason"] for m in _collect(marker).added]
    assert any(variable in reason for reason in reasons)
    assert not _collect().skipped
    # A keyword is not the marker: a parametrize id `[live]`, a folder `tests/models/`.
    assert not _collect(keywords=(marker,)).skipped
    for value in ("0", "true", "yes", ""):
        no_opt_in.setenv(variable, value)
        assert _collect(marker).skipped, value
    no_opt_in.setenv(variable, "1")
    assert not _collect(marker).skipped
    others = [m for m in VARIABLES if m != marker]
    assert all(_collect(other).skipped for other in others)


def test_a_keyword_is_not_a_marker(no_opt_in: pytest.MonkeyPatch) -> None:
    """A parametrize id (`[live]`) or a folder (`tests/models/`) is a keyword of the test, not its
    marker: it neither skips the test nor stands for the marker. (Kept out of the parametrized test
    above: matching keywords would skip that very test, whose ids are the markers' names.)"""
    assert not _collect(keywords=("live", "infra", "models")).skipped
    assert _collect("models", keywords=("live",)).skipped


def test_two_markers_need_both_variables(no_opt_in: pytest.MonkeyPatch) -> None:
    """RP16: AC-89 and AC-90 are `live` and `models`: with only one of the two variables, the test
    is still skipped; with both, it runs."""
    assert _collect("live", "models").skipped
    no_opt_in.setenv("RUN_LIVE", "1")
    assert _collect("live", "models").skipped
    no_opt_in.delenv("RUN_LIVE")
    no_opt_in.setenv("RUN_MODELS", "1")
    assert _collect("live", "models").skipped
    no_opt_in.setenv("RUN_LIVE", "1")
    assert not _collect("live", "models").skipped
