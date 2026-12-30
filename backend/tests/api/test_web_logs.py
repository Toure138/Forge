"""What the web leaves behind it, in the database and in the logs (spec 037, T018; FR-9, FR-16 to
FR-18; AC-11, AC-12; constitution VIII)."""

import logging
from typing import Any

import pytest
from langchain_core.messages import BaseMessage

from app.db import tables
from tests.agents.missions import answer, prepared, task, writer
from tests.api.analyst import GEMINI, allow, data_of, events_of
from tests.api.missions import approve, desk_of, open_the_web, plan_of, working
from tests.api.test_analyst_logs import assert_no_content, words_in
from tests.api.test_mission_runs import mission_run
from tests.conftest import MIGRATION_TOOL_TABLES, live_row_counts, read_every_context
from tests.factories import World
from tests.web.sites import FakeEngine, Sites, html

WORDS = {
    "search": "Xylophone",
    "site": "pangolin",
    "address": "numbat",
    "unread": "ocelot",  # an address found, never opened
    "engine": "Capybara",  # the title that the engine gave
    "title": "Tamanoir",
    "cited": "Cormoran",
    "page": "Quokka",  # the rest of the page
    "key": "Zibeline",
}
KEY = f"{WORDS['key']}-0123456789"


class Named(FakeEngine):
    async def search(self, words: str) -> Any:
        found = await super().search(words)
        return tuple(type(one)(one.address, WORDS["engine"], one.site) for one in found)


@pytest.fixture
def played(kb_world: World, caplog: pytest.LogCaptureFixture) -> tuple[World, dict[str, Any]]:
    """Carole's Mission: a page of two passages, of which the result cites the first one."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    world = kb_world
    allow(world, GEMINI)
    host = f"{WORDS['site']}.example.com"
    tasks = [
        task("t1", "web_search", instructions=f"délai {WORDS['search']}"),
        task("t2", "web_read", "t1", max_documents=1),
        task("t3", "write", "t2"),
    ]

    def first(messages: list[BaseMessage]) -> str:
        words = writer(messages).split(" Trois mois ")
        return f"{words[0]} Trois mois {words[1].splitlines()[0]}\n@1 none"

    rest = "phrase " * 200 + WORDS["page"]
    page = html(f"<h1>A</h1><p>Le {WORDS['cited']}</p><h1>B</h1><p>{rest}</p>", WORDS["title"])
    sites = Sites({f"{host}/{WORDS['address']}": page})
    given = [f"https://{host}/{WORDS['address']}", f"https://{host}/{WORDS['unread']}"]
    models = working(prepare=lambda _: prepared(answer(tasks=tasks)), write=first)
    carole = desk_of(world, models, web_search_api_key=KEY)
    engine = Named(default=given)
    open_the_web(world, carole.app, engine, sites)
    shown = plan_of(carole, world.contrats)
    final = data_of(events_of(approve(carole, shown)), "final")
    assert len(final["web"]["sources"]) == 1 and len(engine.asked) == 1
    everything = "".join(str(m[1].content) for m in models.received)
    assert WORDS["page"] in everything
    return world, final


def test_only_what_the_author_may_find_again_is_kept(played: Any) -> None:
    """AC-12, FR-17: the search and the page cited, with the Mission of their author; the rest of
    the page, what was not opened and what the engine said are nowhere."""
    world, _ = played
    world.close()
    contexts = [
        (person.id, person.email, organization_id)
        for person in world.people.values()
        for organization_id in (None, *world.organizations.values())
    ]
    found = read_every_context(contexts)
    assert set(found) == set(tables.metadata.tables)
    assert set(live_row_counts(world.conn)) - MIGRATION_TOOL_TABLES == set(found)
    kept: dict[str, set[str]] = {kind: set() for kind in WORDS}
    for table, texts in found.items():
        for kind in words_in("\n".join(texts.values()), WORDS):
            kept[kind].add(table)
    alone = {"missions"}
    assert kept == {
        "search": alone,
        "site": alone,
        "address": alone,
        "title": alone,
        "cited": alone,
        "unread": set(),
        "engine": set(),
        "page": set(),
        "key": set(),
    }


def test_the_logs_hold_numbers_only(played: Any, caplog: pytest.LogCaptureFixture) -> None:
    world, final = played
    entry = mission_run(world)
    assert (entry["web_searches"], entry["web_pages"]) == (1, 1)
    assert_no_content(world, caplog, WORDS)
    assert KEY not in str(final)
