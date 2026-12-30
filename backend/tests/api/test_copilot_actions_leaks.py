"""Nothing of an action on a page stays (spec 043, FR-20, FR-21; AC-11): the request, the page, its
elements, the values and the site are searched in every table and in every log."""

import logging
from typing import Any

import pytest
from langchain_core.exceptions import ModelConnectionError

from tests.agents.missions import called
from tests.api.test_copilot_actions import COUNTS
from tests.api.test_copilot_leaks import found_in
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_rag_agent import CLAUDE
from tests.conftest import read_every_context
from tests.copilot import allow_acting, form, linked_browser, propose
from tests.factories import World
from tests.fakes.models import FakeModels, Script

# One invented word per text: ASCII, so that JSON and `repr` write it as it is.
TEXT, TITLE, ASKED, LABEL, OPTION = "Pangolin", "Ocelot", "Xylophone", "Wombat", "Tamarin"
SITE = "quokka.example.com"
WORDS = (TEXT, TITLE, ASKED, LABEL, OPTION, "quokka")
ELEMENTS = [
    {"n": 1, "kind": "text", "label": LABEL},
    {"n": 2, "kind": "choice", "label": LABEL, "options": [OPTION]},
]


def test_nothing_stays(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    world = kb_world
    allow_acting(world, world.acme)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    page = {**form(), "site": SITE, "title": TITLE, "text": f"{TEXT} et {OPTION}"}

    def answer(script: Script, **more: Any) -> Any:
        models = FakeModels(by_model={CLAUDE: script})
        browser = linked_browser(world, world.eve, world.acme, may_act=True, models=models)
        body = {"question": f"Mets {ASKED}", "elements": ELEMENTS} | more
        answered = propose(browser, page, **body)
        return browser, answered

    # Refused: the site is not in the list.
    browser, refused = answer(["rien"])
    assert refused.json()["code"] == "copilot_site_not_listed"
    listed = world.client_as(world.bob, world.acme).put(
        "/api/organization/copilot/actions", json={"enabled": True, "sites": [SITE]}
    )
    assert listed.status_code == 200, listed.text

    good = called(
        "ProposeActions",
        actions=[
            {"element": 1, "do": "fill", "value": ASKED, "source": "request"},
            {"element": 2, "do": "choose", "value": OPTION, "source": "page"},
        ],
    )
    browser, proposed = answer([good])
    assert proposed.status_code == 200, proposed.text
    done = COUNTS | {"filled": 1, "chosen": 1, "ending": "done", "model_id": CLAUDE}
    assert browser.post("/api/copilot/actions/done", json=done).status_code == 204

    # Not usable, then errors that quote everything, from the provider and from inside.
    bad = called("ProposeActions", actions=[{"element": 1, "do": TEXT, "value": ASKED}])
    quoted = " ".join(WORDS)
    internal = ValueError(quoted)
    internal.__cause__ = KeyError(quoted)
    for script in ([bad, bad], ModelConnectionError(quoted), internal):
        _, failed = answer(script)
        assert failed.status_code >= 500 and found_in(failed.text, *WORDS) == []
    # Refused by the schema: the answer does not repeat what was sent.
    _, closed = answer(["rien"], elements=[{"n": 1, "kind": TEXT, "label": LABEL}])
    assert closed.status_code == 422 and found_in(closed.text, *WORDS) == []

    people = [world.alice, world.bob, world.carole, world.eve]
    stored = read_every_context([(p.id, p.email, world.acme) for p in people])
    # The list of the organization names the site, for those who may read it, and nothing else does.
    holding = {table for table, rows in stored.items() if found_in(str(rows), *WORDS)}
    assert holding == {"copilot_action_sites"}

    assert {"forge.agents", "sqlalchemy.engine.Engine"} <= {r.name for r in caplog.records}
    leaks = {
        record.name: found
        for record in caplog.records
        if (found := found_in(caplog.handler.format(record), *WORDS))
    }
    assert leaks == {}
    assert found_in(logged_by_the_platform(caplog), *WORDS) == []
