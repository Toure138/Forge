"""The images that an answer cites (spec 028, T015; FR-13, FR-14, FR-16, FR-20; AC-8)."""

import logging
from typing import Any

import pytest

from app.services import galleries
from tests.api.analyst import CLAUDE, GEMINI, allow
from tests.api.test_answer_blocks import PLACES, Desk, answered
from tests.api.test_conversation_reading import seed_rag
from tests.conftest import read_every_context
from tests.factories import Block, IndexedDocument, World
from tests.preview_site import Site, add_previews

ANSWERING = ["invoke", "stream", "configured", "analyst"]


class Album:
    """« Chantiers », whose photo and whose drawing are cited, and a page of its report."""

    def __init__(self, world: World) -> None:
        allow(world, GEMINI, CLAUDE)
        self.site, self.world = Site(world), world
        world.add_kb_member(self.site.base, world.eve, "reader")
        self.drawing = self.site.document(
            "Relevé.tiff", [Block("Un."), Block("Deux, le portail.", page=2)]
        )
        add_previews(world, self.drawing.id, 1, 2)
        photo, plan = self.site.photo, self.site.plan
        marks = [
            f"[{document.chunks[place].hex[:8]}]"
            for document, place in ((plan, 0), (photo, 0), (self.drawing, 1), (photo, 0))
        ]
        self.text = "Clause {}. Façade {}. Portail {}. Encore la façade {}.".format(*marks)
        # The report first: sources 1, 2, 3.
        self.expected = [self.item(2, photo, 1), self.item(3, self.drawing, 2)]

    def item(self, n: int, document: IndexedDocument, page: int) -> dict[str, Any]:
        thumbnail = str(self.site.id_of(document, "thumbnail", page))
        return {"n": n, "image": {"id": thumbnail, "width": 320, "height": 240}}

    def ask(self, place: str, text: str | None = None, **options: Any) -> Any:
        return answered(
            Desk(self.world, self.site.base, self.drawing), place, text or self.text, **options
        )


@pytest.fixture
def album(kb_world: World) -> Album:
    return Album(kb_world)


@pytest.mark.parametrize("place", PLACES)
def test_images_of_the_sources(album: Album, place: str) -> None:
    """Once each, in the order of their first source, without the page of the report; the same
    when the conversation is read again. None in a workflow (FR-16)."""
    found = album.ask(place)
    if place not in ANSWERING:
        assert found.blocks == []
        return
    gallery = {"version": 1, "id": "gallery", "kind": "gallery"}
    expected = [gallery | {"items": album.expected, "more": 0}]
    assert found.blocks == expected
    for hidden in ("plan-étage.png", "Relevé.tiff", "/api/"):
        assert hidden not in str(found.blocks)
    again = found.client.get(f"/api/conversations/{found.where}").json()
    assert again["exchanges"][0]["answer"]["blocks"] == expected


@pytest.mark.parametrize("text", ["Rien dans ces documents.", "report"])
def test_no_image_cited(album: Album, text: str) -> None:
    if text == "report":
        text = f"La clause sept [{album.site.plan.chunks[0].hex[:8]}]."
    assert album.ask("stream", text).blocks == []


def test_guest_has_none(album: Album) -> None:
    """Dave reads the base through an agent, and downloads nothing of it: no image either."""
    found = album.ask("configured", person=album.world.dave)
    assert "Façade [2]" in str(found.text)
    assert found.blocks == []


def references(album: Album, *documents: IndexedDocument) -> list[dict[str, Any]]:
    return [
        {
            "n": n,
            "chunk_id": str(document.chunks[0]),
            "document_id": str(document.id),
            "knowledge_base_id": str(album.site.base.id),
            "address": {
                "location_kind": "page",
                "page_start": 1,
                "page_end": 1,
                "heading_path": [],
            },
        }
        for n, document in enumerate(documents, 1)
    ]


def test_eight_at_most_with_the_rights_of_the_moment(album: Album) -> None:
    """Ten images cited: eight, and how many more. Out of the base, no gallery."""
    world, base = album.world, album.site.base
    photos = [album.site.document(f"Photo {n}.jpg", [f"Vue {n}."]) for n in range(10)]
    for photo in photos:
        add_previews(world, photo.id, 1)
    thread = seed_rag(
        world,
        1,
        citations=references(album, *photos),
        answer_text="Dix vues [1].",
        bases=(base,),
        person=world.eve,
    )
    eve = world.client_as(world.eve, world.acme)
    path = f"/api/conversations/{thread}"
    [gallery] = eve.get(path).json()["exchanges"][0]["answer"]["blocks"]
    assert ([item["n"] for item in gallery["items"]], gallery["more"]) == ([*range(1, 9)], 2)
    album.site.leave(world.eve)
    left = eve.get(path)
    assert "gallery" not in left.text


def test_neither_stored_nor_logged(
    album: Album, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """And a gallery that cannot be made costs only itself, wherever it fails."""
    caplog.set_level(logging.DEBUG)
    assert album.ask("stream").blocks
    stored = str(
        read_every_context([(album.world.eve.id, album.world.eve.email, album.world.acme)])
    )
    assert '"gallery"' not in stored and "'gallery'" not in stored
    assert "Façade" not in "".join(
        record.getMessage() for record in caplog.records if record.name.startswith("forge")
    )

    async def failing(db: Any, *args: Any) -> Any:
        await db.connection.exec_driver_sql("SELECT 1 / 0")  # the transaction is broken

    monkeypatch.setattr(galleries.previews, "viewable", failing)
    for place in ANSWERING:
        found = album.ask(place)
        assert found.blocks == [] and "Façade [2]" in str(found.text)
    assert "gallery failed" in caplog.text
