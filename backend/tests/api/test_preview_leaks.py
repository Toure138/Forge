"""No preview anywhere else than its three places (spec 028, T017; FR-16, FR-18; AC-10, AC-15)."""

import uuid

from tests.api.analyst import CLAUDE, GEMINI, allow
from tests.api.result_exports import authorize_export, final, finished_run, sending
from tests.api.test_answer_blocks import Desk, answered
from tests.api.workflow import RUNS
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.ingestion.test_preview_ingestion import previews_of
from tests.preview_site import Site


def test_nowhere_else(drive_world: World) -> None:
    """AC-10: neither the assistant, a workflow (its text to approve, its result, its sources),
    the documents of a base, a direct search nor what is sent to Google tells of a preview."""
    world = drive_world
    allow(world, GEMINI, CLAUDE)
    site = Site(world)
    world.add_kb_member(site.base, world.eve, "reader")
    known = [str(row["id"]) for row in previews_of(world)]
    assert len(known) == 6
    mark = f"[{site.photo.chunks[0].hex[:8]}]"
    given: dict[str, str] = {}

    desk = Desk(world, site.base, site.photo)
    for place in ("workflow", "approval", "reopened"):
        found = answered(desk, place, f"Façade {mark}.")
        assert "[1]" in str(found.text)
        given[place] = found.raw + found.client.get(f"{RUNS}/{found.where}/sources/1").text

    models = FakeModels(default=["Bonjour."])
    carole = world.client_as(world.carole, world.acme, models=models)
    said = carole.post("/api/agents/assistant/invoke", json={"message": "Montre-moi la façade."})
    documents = carole.get(f"/api/knowledge-bases/{site.base.id}/documents")
    body = {"query": "Façade nord", "knowledge_base_ids": [str(site.base.id)]}
    search = carole.post("/api/knowledge-bases/search", json=body)
    for name, response in (("assistant", said), ("documents", documents), ("search", search)):
        assert response.status_code == 200, response.text
        given[name] = response.text
    assert "plan-étage.png" in given["documents"] and "Façade nord." in given["search"]

    authorize_export(world, world.carole)
    run = finished_run(world, world.carole, [site.base])
    sent = carole.post(f"{RUNS}/{run.id}/exports", json=sending(final(run)))
    assert sent.status_code == 201, sent.text
    assert world.fake_drive is not None
    given["sent"] = sent.text + repr(world.fake_drive.requests) + repr(vars(world.fake_drive))

    leaks = {name: [one for one in known if one in text] for name, text in given.items()}
    assert leaks == {name: [] for name in given}
    assert not [name for name, text in given.items() if "/api/previews" in text]


def test_unfiltered_reads(kb_world: World) -> None:
    """AC-15: with no filter at all, another person of Acme reads the previews of the bases only,
    and Globex reads none, in the API as in the worker."""
    world, site = kb_world, Site(kb_world)

    def seen(org: uuid.UUID, user: uuid.UUID) -> set[uuid.UUID]:
        set_context(world.conn, org=org, user=user)
        rows = world.conn.execute("SELECT document_id FROM document_previews").fetchall()
        world.conn.commit()
        return {row[0] for row in rows}

    bases = {site.photo.id, site.plan.id}
    assert seen(world.acme, world.carole.id) == bases | {site.sketch}
    for person in (world.alice, world.eve, world.dave):
        assert seen(world.acme, person.id) == bases
    assert seen(world.globex, world.gina.id) == set()
    assert seen(world.globex, world.carole.id) == set()
    assert world.worker_query(world.globex, "SELECT id FROM document_previews") == []
