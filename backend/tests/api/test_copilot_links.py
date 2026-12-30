"""Linking a browser to its person, seeing it, cutting it (spec 042, ADR-0027; FR-16, FR-18,
FR-24; AC-11, AC-12, AC-15)."""

import logging
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.copilot import (
    VERIFIER,
    add_link,
    allow_acting,
    as_browser,
    challenge_of,
    linked_browser,
)
from tests.factories import CSRF_HEADER, World

INVALID = {"code": "copilot_link_invalid"}
WHERE = "/api/copilot/organizations"


def ask_for_a_link(
    client: TestClient, name: str = "Chrome de travail", **more: Any
) -> httpx.Response:
    asked = {"name": name, "challenge": challenge_of(), **more}
    return client.post("/api/copilot/links", json=asked)


def exchange(client: TestClient, code: str, verifier: str = VERIFIER) -> httpx.Response:
    return client.post("/api/copilot/claim", json={"code": code, "verifier": verifier})


def security_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [
        r.security_event  # type: ignore[attr-defined]
        for r in caplog.records
        if r.name == "forge.security"
    ]


def test_link_use_and_logs(world: World, caplog: pytest.LogCaptureFixture) -> None:
    """US-5: started in Forge, exchanged by the extension without any cookie, then used."""
    caplog.set_level(logging.INFO)
    carole = world.client_as(world.carole)
    asked = ask_for_a_link(carole)
    assert asked.status_code == 201
    code = asked.json()["code"]
    assert carole.get("/api/copilot/links").json() == []  # not linked yet

    extension = world.client_as(world.carole)
    extension.cookies.clear()
    del extension.headers[CSRF_HEADER]
    claimed = exchange(extension, code)
    assert claimed.status_code == 200
    token = claimed.json()["token"]
    extension.headers["Authorization"] = f"Bearer {token}"
    assert extension.get(WHERE).json() == [{"id": str(world.acme), "name": "Acme"}]

    [mine] = carole.get("/api/copilot/links").json()
    assert mine["name"] == "Chrome de travail"
    assert set(mine) == {"id", "name", "created_at", "last_used_at", "may_act"}
    assert mine["may_act"] is False
    assert token not in caplog.text and code not in caplog.text
    assert "Chrome de travail" not in caplog.text and VERIFIER not in caplog.text
    names = [(e["name"], e["user_id"]) for e in security_events(caplog)]
    assert names == [
        ("copilot_link_created", str(world.carole.id)),
        ("copilot_link_claimed", str(world.carole.id)),
    ]


def test_a_browser_that_may_act_is_linked_for_that(world: World) -> None:
    """Spec 043, FR-19: said in Forge, with the session; the extension cannot ask for it."""
    allow_acting(world, world.acme)
    carole = world.client_as(world.carole)
    code = ask_for_a_link(carole, may_act=True).json()["code"]
    extension = world.client_as(world.carole, world.acme)
    more = {"code": code, "verifier": VERIFIER, "may_act": True}
    assert extension.post("/api/copilot/claim", json=more).status_code == 422
    as_browser(extension, exchange(extension, code).json()["token"])
    assert extension.get("/api/copilot/setup").json()["may_act"] is True
    [mine] = carole.get("/api/copilot/links").json()
    assert mine["may_act"] is True


def test_no_link_without_a_session(world: World) -> None:
    """A page, or the extension alone, cannot start a link: neither without cookie, nor with a
    link, nor without the CSRF token."""
    client = as_browser(world.client_as(world.carole), add_link(world, world.carole))
    assert ask_for_a_link(client).json()["code"] == "not_authenticated"
    forged = world.client_as(world.carole)
    del forged.headers[CSRF_HEADER]
    assert ask_for_a_link(forged).json()["code"] == "csrf_failed"
    [row] = world.query(world.acme, "SELECT count(*) AS n FROM copilot_links")
    assert row["n"] == 1


@pytest.mark.parametrize("case", ["replayed", "expired", "wrong_verifier"])
def test_claim(world: World, case: str, caplog: pytest.LogCaptureFixture) -> None:
    client = world.client_as(world.carole)
    code = ask_for_a_link(client).json()["code"]
    verifier = VERIFIER
    if case == "replayed":
        assert exchange(client, code).status_code == 200
    elif case == "expired":
        world.clock.advance(minutes=2)
    else:
        verifier = "x" * 43
    caplog.set_level(logging.INFO)

    refused = exchange(client, code, verifier)

    assert refused.status_code == 404
    assert refused.json().items() >= INVALID.items()
    assert [e["name"] for e in security_events(caplog)] == ["copilot_claim_rejected"]


def test_cut_one_of_two(world: World) -> None:
    """AC-12: cut from Forge, a browser is refused at its next request; the other goes on. Then it
    cuts itself."""
    first = linked_browser(world, world.carole, None)
    second = as_browser(
        world.client_as(world.carole), add_link(world, world.carole, "Edge de la maison")
    )
    carole = world.client_as(world.carole)
    links = {link["name"]: link["id"] for link in carole.get("/api/copilot/links").json()}
    assert first.get(WHERE).status_code == 200

    assert carole.delete(f"/api/copilot/links/{links['Chrome de travail']}").status_code == 204

    refused = first.get(WHERE)
    assert (refused.status_code, refused.json()["code"]) == (401, "copilot_link_invalid")
    assert second.get(WHERE).status_code == 200
    assert second.delete("/api/copilot/link").status_code == 204
    assert second.get(WHERE).status_code == 401
    assert carole.get("/api/copilot/links").json() == []


def test_a_link_unused_for_thirty_days_is_refused(world: World) -> None:
    browser = linked_browser(world, world.carole, None)
    world.clock.advance(days=31)
    assert browser.get(WHERE).json()["code"] == "copilot_link_invalid"


def test_sixth_browser_is_refused(world: World) -> None:
    carole = world.client_as(world.carole)
    assert [ask_for_a_link(carole, f"Navigateur {n}").status_code for n in range(6)] == [
        *[201] * 5,
        409,
    ]
    assert ask_for_a_link(carole).json()["code"] == "copilot_links_limit"


def test_links_of_someone_else(world: World) -> None:
    add_link(world, world.carole)
    carole = world.client_as(world.carole)
    [link] = carole.get("/api/copilot/links").json()
    bob = world.client_as(world.bob)
    assert bob.get("/api/copilot/links").json() == []
    hers = bob.delete(f"/api/copilot/links/{link['id']}")
    nobodys = bob.delete(f"/api/copilot/links/{uuid.uuid4()}")
    assert hers.status_code == nobodys.status_code == 404
    assert hers.json() == nobodys.json()
    assert len(carole.get("/api/copilot/links").json()) == 1


def test_a_guest_can_still_cut(world: World, caplog: pytest.LogCaptureFixture) -> None:
    """Dave, Guest everywhere, links nothing; a browser he linked before can still be cut."""
    caplog.set_level(logging.INFO)
    dave = world.client_as(world.dave)
    refused = ask_for_a_link(dave)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    assert [e["name"] for e in security_events(caplog)] == ["copilot_link_denied"]
    browser = linked_browser(world, world.dave, None)
    assert browser.get(WHERE).json() == []  # nowhere to use it
    [link] = dave.get("/api/copilot/links").json()
    assert dave.delete(f"/api/copilot/links/{link['id']}").status_code == 204
    assert browser.get(WHERE).status_code == 401


def test_a_refusal_never_repeats_what_was_sent(world: World) -> None:
    carole = world.client_as(world.carole)
    wrong = carole.post("/api/copilot/claim", json={"code": "canary-code", "verifier": "canary"})
    assert wrong.status_code == 422
    assert "canary" not in wrong.text
