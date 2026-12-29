"""The rights of the person who uses the browser copilot, read at each request (spec 042, FR-19;
AC-13): their link gives none by itself."""

from tests.api.test_conversations import sse_events
from tests.api.test_members import remove
from tests.api.test_rag_agent import PASSAGE, last_run_entry, remove_member
from tests.copilot import allow, ask, cites_all, linked_browser, page
from tests.factories import World
from tests.fakes.models import FakeModels


def fake() -> FakeModels:
    return FakeModels(default=cites_all)


def test_a_base_is_lost(kb_world: World) -> None:
    """Out of « Contrats », Eve is offered nor given nothing of it, even in her conversation."""
    world, models = kb_world, fake()
    allow(world, world.acme)
    world.indexed_document(world.contrats, [PASSAGE])
    browser = linked_browser(world, world.eve, world.acme, models=models)
    events = dict(sse_events(ask(browser, page(), bases=[world.contrats]).text))
    where = {
        "thread_id": events["metadata"]["thread_id"],
        "message_id": events["final"]["message_id"],
        "n": 2,
    }
    remove_member(world, world.contrats, world.eve)
    models.received.clear()

    assert browser.get("/api/copilot/setup").json()["knowledge_bases"] == []
    lost = browser.post("/api/copilot/citation", json=where)
    assert PASSAGE not in lost.text and "Contrat" not in lost.text
    new = ask(browser, page(), bases=[world.contrats])
    assert (new.status_code, new.json()["code"]) == (404, "knowledge_base_not_found")
    scope = {"knowledge_base_ids": [str(world.contrats.id)]}
    assert browser.post("/api/copilot/models", json=scope).status_code == 404
    # The page is still theirs to ask about.
    after = dict(sse_events(ask(browser, page(), thread_id=where["thread_id"]).text))["final"]
    assert (len(after["page_excerpts"]), after["citations"]) == (1, [])
    assert PASSAGE not in str(models.received)


def test_a_guest_or_a_former_member(kb_world: World) -> None:
    """Dave, a Guest, never; Carole, out of Acme, at her next request, with the same link."""
    world, models = kb_world, fake()
    allow(world, world.acme)
    dave = linked_browser(world, world.dave, world.acme, models=models)
    carole = linked_browser(world, world.carole, world.acme, models=models)
    assert ask(carole, page()).status_code == 200
    remove_from_acme = remove(world, world.bob, world.carole.id)
    assert remove_from_acme.status_code == 204
    called = len(models.calls)

    refused = [ask(dave, page()), dave.get("/api/copilot/setup"), ask(carole, page())]
    assert [r.status_code for r in refused[:2]] == [403, 403]
    assert refused[2].status_code in (403, 404)
    assert carole.get("/api/copilot/setup").status_code == refused[2].status_code
    assert world.acme not in [o["id"] for o in carole.get("/api/copilot/organizations").json()]
    assert len(models.calls) == called


def test_nothing_of_another_organization(kb_world: World) -> None:
    """Eve, of Acme only: neither the setting, nor a base, nor a conversation of Globex."""
    world, models = kb_world, fake()
    allow(world, world.acme)
    allow(world, world.globex)
    world.indexed_document(world.ventes, ["Remise de Globex : dix pour cent."])
    gina = linked_browser(world, world.gina, world.globex, models=models)
    answered = dict(sse_events(ask(gina, page(), bases=[world.ventes]).text))
    theirs = {
        "thread_id": answered["metadata"]["thread_id"],
        "message_id": answered["final"]["message_id"],
        "n": 2,
    }
    models.received.clear()
    last = last_run_entry(world) if world.audit(world.acme) else None
    assert last is None or last["actor_user_id"] != world.gina.id

    in_globex = linked_browser(world, world.eve, world.globex, models=models)
    in_acme = linked_browser(world, world.eve, world.acme, models=models)
    unknown = in_globex.get("/api/copilot/setup")
    assert unknown.status_code in (403, 404) and "Ventes" not in unknown.text
    assert ask(in_globex, page()).status_code == unknown.status_code
    assert ask(in_acme, page(), bases=[world.ventes]).status_code == 404
    assert ask(in_acme, page(), thread_id=theirs["thread_id"]).status_code == 404
    assert in_acme.post("/api/copilot/citation", json=theirs).status_code == 404
    assert models.received == []
