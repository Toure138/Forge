"""« Voir la page » of an opened source (spec 028, T014; FR-11, FR-12, FR-18, FR-20;
AC-7, AC-14)."""

from typing import Any

import pytest

from tests.api.analyst import CLAUDE, GEMINI, allow
from tests.api.test_answer_blocks import Answer, Desk, answered
from tests.api.test_conversations import sse_events
from tests.api.test_drive_intersection import ask as ask_on_drive
from tests.api.test_drive_intersection import cite, index_drive, open_citation
from tests.api.test_rag_attachments import events, short
from tests.api.workflow import RUNS
from tests.factories import Block, IndexedDocument, World
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels
from tests.preview_site import SKETCH, Site


@pytest.fixture
def site(kb_world: World) -> Site:
    allow(kb_world, GEMINI, CLAUDE)
    return Site(kb_world)


def opened(answer: Answer, n: int) -> Any:
    """Source `n` of the only answer of a conversation read again."""
    path = f"/api/conversations/{answer.where}"
    message = answer.client.get(path).json()["exchanges"][-1]["answer"]["message_id"]
    source = answer.client.get(f"{path}/messages/{message}/citations/{n}").json()
    assert source["status"] == "available"
    return source["preview"]


@pytest.mark.parametrize("place", ["invoke", "configured", "analyst"])
def test_view_the_page(site: Site, place: str) -> None:
    """AC-7: the page where the passage starts; « Aperçu indisponible » when it was not made; and
    nothing at all for a document without pages, nor for Dave, who downloads nothing."""
    world = site.world
    world.add_kb_member(site.base, world.eve, "reader")
    missing = site.document("Ancien.pdf", [Block("Clause trois.", page=3)])
    text = site.document("Devis.docx", [Block("Devis.", page=None)])
    documents = (site.plan, site.photo, missing, text)
    marks = [f"Point [{document.chunks[0].hex[:8]}]." for document in documents]
    desk = Desk(world, site.base, site.photo)
    found = answered(desk, place, " ".join(marks))

    def available(document: IndexedDocument, page: int, label: str) -> dict[str, Any]:
        image = {"id": str(site.id_of(document, page=page)), "width": 1600, "height": 1200}
        return {"status": "available", "page": page, "label": label, "image": image}

    assert opened(found, 1) == available(site.plan, 7, "page")
    assert opened(found, 2) == available(site.photo, 1, "image")
    assert opened(found, 3) == {
        "status": "unavailable",
        "page": 3,
        "label": "page",
        "image": None,
    }
    assert opened(found, 4) is None
    if place == "configured":
        dave = answered(desk, place, " ".join(marks), person=world.dave)
        final = dict(sse_events(dave.raw))["final"]
        path = f"/api/conversations/{dave.where}/messages/{final['message_id']}"
        for n in (1, 2, 3):
            source = dave.client.get(f"{path}/citations/{n}").json()
            assert (source["status"], source["preview"]) == ("available", None)


def test_attached_image(site: Site) -> None:
    """A source of the file that Carole attached shows it too."""
    world = site.world
    said = FakeModels(default=[f"Un escalier {short(world, site.sketch)}."])
    client = world.client_as(world.carole, world.acme, models=said)
    final = dict(events(client, site.thread, "Que montre le croquis ?", site.agent))["final"]
    path = f"/api/conversations/{site.thread}/messages/{final['message_id']}/citations/1"
    source = client.get(path).json()
    assert source["citation"]["text"] == SKETCH
    assert source["preview"]["image"]["id"] == str(site.id_of(site.sketch))
    assert (source["preview"]["label"], source["preview"]["page"]) == ("image", 1)


def test_none_in_a_workflow(site: Site) -> None:
    site.world.add_kb_member(site.base, site.world.eve, "reader")
    desk = Desk(site.world, site.base, site.photo)
    found = answered(desk, "workflow", f"Façade [{site.photo.chunks[0].hex[:8]}].")
    source = found.client.get(f"{RUNS}/{found.where}/sources/1").json()
    assert (source["status"], source["preview"]) == ("available", None)


def test_drive_has_none(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-14: a document of Drive, even an image, opens as before: nothing says that it could have
    been seen, and no image is asked of Google."""
    world = drive_world
    world.connect_drive(world.eve)
    folder = world.drive.shared_folder.id
    photo = fake_drive.add_file("Relevé.png", parent=folder, content=b"fictive")
    fake_drive.share(photo.id, user=world.eve.email)
    report = world.drive.framework_contract
    indexed = index_drive(world, [(photo, "Montant de la photo"), (report, "Montant du relevé")])
    response, _ = ask_on_drive(world, world.eve, cite(indexed, photo, report))
    body = response.json()
    assert len(body["rag"]["citations"]) == 2, body
    fake_drive.clear_requests()
    path = f"/api/conversations/{body['thread_id']}/messages/{body['rag']['message_id']}"
    client = world.client_as(world.eve, world.acme)
    for n in (1, 2):
        source = client.get(f"{path}/citations/{n}").json()
        assert (source["status"], source["preview"]) == ("available", None)
    assert body["rag"]["blocks"] == []
    assert not [r for r in fake_drive.requests if r.operation != "files.get"]

    fake_drive.unshare(report.id, world.eve.email)
    world.clock.advance(minutes=5, seconds=1)
    view = open_citation(world, world.eve, body["thread_id"], body["rag"]["message_id"])
    assert view["preview"] is None
