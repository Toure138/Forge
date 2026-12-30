"""What a file made from a result leaves in the logs (spec 036, T015; FR-16; AC-9; constitution
VIII)."""

import logging
from typing import Any

import pytest

from app.result_files import word
from tests.api.result_files import SETTING, analyst_result, made, mission_result
from tests.api.test_analyst_logs import assert_no_content
from tests.factories import World

# One invented word per text: ASCII, as in the other tests of the logs.
WORDS = {
    "document": "Pangolin",
    "heading": "Tamanoir",
    "text": "Cormoran",
    "cell": "Ocelot",
    "title": "Quokka",
}
TEXT = f"# {WORDS['heading']}\n\n{WORDS['text']} [#]\n\n| Nom |\n| --- |\n| {WORDS['cell']} [#] |"


def test_no_log_says_what_a_file_holds(
    kb_world: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-9: at DEBUG, for a file that is given, refused, and one whose making fails with an
    exception that quotes the text. The entry says the kind, the outcome and numbers."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    kb_world.indexed_document(kb_world.contrats, ["Trois mois"], name=f"{WORDS['document']}.pdf")
    title = f"Bilan {WORDS['title']}"
    given = analyst_result(kb_world, TEXT)
    assert given.check().status_code == 200
    assert given.ask(title=title).status_code == 200
    assert given.ask(title=title, with_sources=False).status_code == 200
    kb_world.clock.advance(minutes=1)
    slides = mission_result(kb_world, TEXT, slides=True)
    assert slides.ask(title=title, format="slides").status_code == 200

    def fails(content: Any, charts: Any) -> bytes:
        raise RuntimeError(f"{content.title} {content.blocks} {content.sources}")

    with monkeypatch.context() as patch:
        patch.setattr(word, "write", fails)
        assert given.ask(title=title).status_code == 500
    bob = kb_world.client_as(kb_world.bob, kb_world.acme)
    assert bob.put(SETTING, json={"enabled": False}).status_code == 200
    assert given.ask(title=title).status_code == 403

    base = {"target": "analyst", "kind": "word", "reason": None, "with_sources": True}
    numbers = {"sections": 1, "tables": 1}
    assert made(kb_world) == [
        base | numbers | {"outcome": "success"},
        base | numbers | {"outcome": "success", "with_sources": False},
        base | numbers | {"outcome": "success", "kind": "slides", "target": "mission", "slides": 3},
        base | {"outcome": "error", "reason": "result_file_failed"},
        base | {"outcome": "denied", "reason": "result_files_disabled"},
    ]
    assert_no_content(kb_world, caplog, WORDS)
