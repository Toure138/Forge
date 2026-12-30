"""The link of a browser opens the routes of the copilot, and nothing else (spec 042, ADR-0027;
FR-17; AC-11). Every route of the application is tried: a new one is covered without a change."""

import re

import pytest

from app.core import authz
from tests.copilot import add_link, as_browser, linked_browser
from tests.factories import World
from tests.route_requests import api_routes, concrete_path, opened_by_a_link, sample_request

# Written by hand: a route that opens to a link must be added here on purpose.
COPILOT_ROUTES = {
    "cut_copilot_link",
    "list_copilot_organizations",
    "get_copilot_setup",
    "list_copilot_models",
    "ask_copilot",
    "choose_copilot",  # spec 040
    "open_copilot_citation",
    "propose_copilot_actions",  # spec 043
    "end_copilot_actions",
}


def test_the_routes_of_the_copilot_are_these() -> None:
    routes = {r.name: r for r in api_routes()}
    assert {name for name, r in routes.items() if opened_by_a_link(r)} == COPILOT_ROUTES
    assert all(routes[name].path.startswith("/api/copilot/") for name in COPILOT_ROUTES)


def test_a_link_opens_copilot_routes_only(world: World) -> None:
    """With the link of Alice, Owner of Acme, without cookie, and her organization named: every
    other route answers as to somebody unknown."""
    browser = linked_browser(world, world.alice, world.acme)
    before = world.audit(world.acme)
    let_in = {}
    for route in api_routes():
        if route.name in COPILOT_ROUTES | authz.PUBLIC_ROUTES:
            continue
        for method in sorted(route.methods):
            answer = browser.request(method, concrete_path(route.path), **sample_request(route, {}))
            refused = answer.status_code == 401 and answer.json()["code"] == "not_authenticated"
            if not refused:
                let_in[f"{method} {route.path}"] = answer.status_code
    assert let_in == {}
    assert world.audit(world.acme) == before
    # The link itself is good.
    assert browser.get("/api/copilot/setup").status_code == 200


@pytest.mark.parametrize("name", sorted(COPILOT_ROUTES))
def test_copilot_routes_refuse_the_cookie(world: World, name: str) -> None:
    """The other way round: a session, even of an Owner with her CSRF token, opens none of them,
    and neither does a wrong link beside it."""
    [route] = [r for r in api_routes() if r.name == name]
    alice = world.client_as(world.alice, world.acme)
    path = concrete_path(route.path)
    [method] = sorted(route.methods - {"HEAD"})
    refused = alice.request(method, path, **sample_request(route, {}))
    assert (refused.status_code, refused.json()["code"]) == (401, "not_authenticated")
    wrong = alice.request(method, path, **sample_request(route, {"Authorization": "Bearer no"}))
    assert (wrong.status_code, wrong.json()["code"]) == (401, "copilot_link_invalid")


def test_no_answer_lets_another_site_read_it(world: World) -> None:
    """The link travels in a header that a page cannot send across sites: no CORS answer."""
    browser = as_browser(world.client_as(world.carole, world.acme), add_link(world, world.carole))
    answer = browser.get("/api/copilot/setup", headers={"Origin": "https://evil.example"})
    assert not [h for h in answer.headers if re.match("access-control-", h, re.IGNORECASE)]
