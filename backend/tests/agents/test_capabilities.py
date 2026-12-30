"""The registry of the capabilities and the marks of their results (spec 033, T001; FR-1 to FR-3,
FR-21, FR-22; AC-1)."""

import ast
import dataclasses
import itertools
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.capabilities import registry
from app.agents.capabilities.labels import kept_label, label_of, may_call, may_leave, strictest
from app.agents.capabilities.registry import (
    APPROVED_ONLY,
    CAPABILITIES,
    READ,
    SEARCH,
    SERVICES,
    SHOWN_FIRST,
    WEB,
    WRITE,
    Declaration,
    IncompleteDeclaration,
    check,
)
from tests.conftest import client_for, create_test_app
from tests.fakes.clock import FakeClock
from tests.fakes.google import FakeGoogle

APP = Path(__file__).resolve().parents[2] / "app"
FIELDS = [field.name for field in dataclasses.fields(Declaration)]


def test_the_registry_says_everything_and_cannot_be_changed() -> None:
    check(CAPABILITIES)
    documents = ["search", "read", "table", "calculate", "write"]
    services = ["mail", "calendar", "tool"]
    assert list(CAPABILITIES) == [*documents, "web_search", "web_read", *services]
    out = {name for name, declared in CAPABILITIES.items() if declared.sends_out}
    # Spec 037: the web sends out, only what it shows, and for those who may use it.
    # Spec 044: so does an external tool, even one that only reads.
    assert out == SHOWN_FIRST == WEB | {"tool"} == {"web_search", "web_read", "tool"}
    assert {CAPABILITIES[name].permission for name in WEB} == {"web:use"}
    # Nothing that was read can reach a search without being shown; a page is no file.
    assert CAPABILITIES["web_search"].accepts == frozenset()
    # Nor change what is looked for in the mail or in the calendar.
    assert SERVICES == APPROVED_ONLY == set(services)
    for name in ("mail", "calendar"):
        assert CAPABILITIES[name].accepts == frozenset()
        assert CAPABILITIES[name].permission == f"{name}:connect"
    assert "pages" not in CAPABILITIES["table"].accepts
    assert all(f.default is dataclasses.MISSING for f in dataclasses.fields(Declaration))
    with pytest.raises(TypeError):
        CAPABILITIES["send"] = WRITE  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        SEARCH.sends_out = True  # type: ignore[misc]


@pytest.mark.parametrize("left_out", FIELDS)
def test_forge_does_not_start_with_an_incomplete_capability(
    left_out: str,
    monkeypatch: pytest.MonkeyPatch,
    clock: FakeClock,
    fake_google: FakeGoogle,
) -> None:
    """AC-1: whatever is left out, `sends_out` first of all."""
    said = {name: getattr(SEARCH, name) for name in FIELDS} | {"name": "send"}
    del said[left_out]
    with pytest.raises(TypeError):
        Declaration(**said)
    fake: Any = SimpleNamespace(**said)
    monkeypatch.setattr(registry, "CAPABILITIES", {**CAPABILITIES, "send": fake})
    app = create_test_app(clock, fake_google)
    with pytest.raises(IncompleteDeclaration, match=left_out), client_for(app):
        pass


@pytest.mark.parametrize(
    "wrong",
    [
        {"sends_out": None},
        {"sends_out": "no"},
        {"permission": "root"},
        {"gives": "file"},
        {"accepts": frozenset({"file"})},
        {"needs": frozenset({"notes"})},  # never received
        {"max_documents": 500},
    ],
)
def test_a_value_out_of_the_lists_is_refused(wrong: dict[str, Any]) -> None:
    with pytest.raises(IncompleteDeclaration):
        check({"search": dataclasses.replace(SEARCH, **wrong)})


def test_the_workflows_run_the_same_functions() -> None:
    """FR-2: neither a second search nor a second loop of reading, and the same cost."""
    from app.agents.workflow import cost, graph, search

    assert search.SEARCH is SEARCH and graph.READ is READ
    assert cost.CAPABILITIES is CAPABILITIES
    searches = [
        path.relative_to(APP).as_posix()
        for path in (APP / "agents").rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.AsyncFunctionDef) and node.name in ("find_documents",)
    ]
    assert searches == ["agents/blocks/search.py"]


MARKS = ("public", "private_standard", "server_confidential", "private_confidential")


def test_a_result_takes_the_strictest_mark() -> None:
    """FR-21: whatever the order, and the unknown counts as confidential."""
    assert strictest([]) == "public"
    for marks in itertools.product(MARKS, repeat=3):
        assert strictest(marks) == MARKS[max(map(MARKS.index, marks))]
    assert strictest(["public", "whatever"]) == strictest([""]) == "private_confidential"
    assert [label_of(level) for level in ("standard", "confidential", None, "new")] == [
        "private_standard",
        *["private_confidential"] * 3,
    ]
    assert label_of("server_confidential") == "server_confidential"
    assert [kept_label(mark) for mark in MARKS] == [*MARKS[:2], *["private_confidential"] * 2]


@pytest.mark.parametrize(
    ("mark", "agreed", "leaves"),
    [
        ("public", False, True),
        ("private_standard", False, False),
        ("private_standard", True, True),
        ("server_confidential", True, False),
        ("private_confidential", True, False),
        ("whatever", True, False),
    ],
)
def test_what_may_leave_forge(mark: str, agreed: bool, leaves: bool) -> None:
    assert may_leave(mark, agreed=agreed) is leaves


@pytest.mark.parametrize(
    ("mark", "action", "confidential_server", "said"),
    [
        ("public", False, False, "goes"),
        ("public", False, True, "goes"),
        ("public", True, False, "asks"),
        ("private_standard", False, False, "asks"),
        ("private_standard", True, True, "asks"),
        ("server_confidential", False, True, "asks"),  # back to where it comes from
        ("server_confidential", False, False, "refused"),
        ("private_confidential", False, True, "refused"),
        ("private_confidential", True, False, "refused"),
        ("whatever", False, True, "refused"),
    ],
)
def test_what_may_go_to_an_external_tool(
    mark: str, action: bool, confidential_server: bool, said: str
) -> None:
    """Spec 044, FR-7: an action is always shown, and what is confidential never leaves."""
    assert may_call(mark, action=action, confidential_server=confidential_server) == said
