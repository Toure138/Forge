"""Nothing of a shared page stays (spec 042, FR-23, FR-24; AC-15): its text, its title and what the
person asked are searched in every table and in every log, after an answer, an error and a stop."""

import json
import logging
import threading

import pytest
from langchain_core.exceptions import ModelConnectionError
from langchain_core.messages import AIMessage

from tests.api.test_conversations import sse_events
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_model_usage_log import HangingModel
from tests.api.test_rag_agent import CLAUDE, PASSAGE, stream_until_disconnect
from tests.conftest import create_test_app, read_every_context
from tests.copilot import add_link, allow, ask, linked_browser, page
from tests.factories import World
from tests.fakes.models import FakeModels, Script

# One invented word per text: ASCII, so that JSON and `repr` write it as it is.
TEXT, TITLE, ASKED, SITE = "Pangolin", "Ocelot", "Xylophone", "quokka.example.com"
PAGE = page(site=SITE, title=f"Dossier {TITLE}", text=f"Le {TEXT} vaut mille euros. " * 200)
QUESTION = f"Combien vaut le {ASKED} ?"


def found_in(text: str, *words: str) -> list[str]:
    return [word for word in words if word.casefold() in text.casefold()]


async def test_nothing_stays(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    world = kb_world
    allow(world, world.acme)
    world.indexed_document(world.contrats, [PASSAGE])
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")

    def answer(script: Script) -> str:
        browser = linked_browser(
            world, world.eve, world.acme, models=FakeModels(by_model={CLAUDE: script})
        )
        return ask(browser, PAGE, question=QUESTION, bases=[world.contrats]).text

    assert "final" in dict(sse_events(answer(["Mille euros."])))
    # Errors that quote the page, from the provider and from inside.
    quoted = f"{TEXT} {TITLE} {ASKED} {SITE}"
    internal = ValueError(quoted)
    internal.__cause__ = KeyError(quoted)
    for error in (ModelConnectionError(quoted), internal):
        text = answer(error)
        assert "error" in dict(sse_events(text)) and found_in(text, TEXT, TITLE, ASKED) == []
    # Refused by the schema: the answer does not repeat what was sent.
    browser = linked_browser(world, world.eve, world.acme)
    refused = ask(browser, {**PAGE, "level": TITLE, "address": f"https://{SITE}/{TEXT}"})
    assert refused.status_code == 422
    assert found_in(refused.text, TEXT, TITLE, SITE) == []
    # Stopped while the model answers.
    model = HangingModel(
        model_id=CLAUDE,
        messages=iter([AIMessage(content="Trop tard")]),
        entered=threading.Event(),
        release=threading.Event(),
    )
    app = create_test_app(world.clock, world.fake_google, models=lambda _entry: model)
    link = (b"authorization", f"Bearer {add_link(world, world.eve)}".encode())
    body = json.dumps({"question": QUESTION, "page": PAGE}).encode()
    try:
        await stream_until_disconnect(
            app, world, world.eve, "/api/copilot/ask", body, model.entered, link
        )
    finally:
        model.release.set()

    people = [world.alice, world.bob, world.carole, world.eve]
    stored = read_every_context([(p.id, p.email, world.acme) for p in people])
    assert found_in(str(stored), TEXT, TITLE) == []
    # The question and the site of the answer that was given are in the conversation of Eve only.
    holding = {table for table, rows in stored.items() if found_in(str(rows), ASKED, SITE)}
    assert holding == {"conversation_messages", "conversations"}
    others = read_every_context([(p.id, p.email, world.acme) for p in people if p != world.eve])
    assert found_in(str(others), ASKED, SITE) == []

    loggers = {record.name for record in caplog.records}
    assert {"forge.agents", "sqlalchemy.engine.Engine"} <= loggers
    leaks = {
        record.name: found
        for record in caplog.records
        if (found := found_in(caplog.handler.format(record), TEXT, TITLE, ASKED, SITE))
    }
    assert leaks == {}
    assert found_in(logged_by_the_platform(caplog), TEXT, TITLE, ASKED, SITE) == []
