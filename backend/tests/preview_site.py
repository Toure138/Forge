"""« Chantiers » (spec 028): a base of Acme, and one file attached by Carole, with their previews.

Carole owns the base; Dave (Guest) is a Reader of it; Alice (Owner of Acme) and Eve (Member) are not
members. The previews are written as the worker writes them, their pixels excepted."""

import uuid
from typing import Any

from tests.attachment_helpers import add, read
from tests.db.conftest import FAKE_JPEG, insert, org_row, set_context
from tests.factories import Block, IndexedDocument, Person, World
from tests.previews import jpeg

SKETCH = "Croquis de l'escalier."
SIZES = {"page": (1600, 1200), "thumbnail": (320, 240)}


def add_previews(world: World, document: uuid.UUID, *pages: int, thumbnails: bool = True) -> None:
    """Pages of `document`, with their thumbnails for an image."""
    worker = world.worker_connection()
    set_context(worker, org=world.acme)
    kinds = ("page", "thumbnail") if thumbnails else ("page",)
    for page in pages:
        for kind in kinds:
            width, height = SIZES[kind]
            row = org_row(
                "document_previews",
                world.acme,
                world.carole.id,
                document_id=document,
                page=page,
                kind=kind,
                width=width,
                height=height,
            )
            insert(worker, "document_previews", row)
    worker.execute(
        "UPDATE documents SET preview_bytes = %s, previews_made_at = %s WHERE id = %s",
        (len(FAKE_JPEG) * len(kinds) * len(pages), world.now, document),
    )
    worker.commit()


class Site:
    jpeg = FAKE_JPEG

    def __init__(self, world: World) -> None:
        self.world = world
        self.base = world.kb(
            "Chantiers", world.acme, members={world.carole: "owner", world.dave: "reader"}
        )
        self.photo = self.document("plan-étage.png", ["Façade nord."])
        self.plan = self.document("Rapport.pdf", [Block("Clause sept.", page=7)])
        add_previews(world, self.photo.id, 1)
        add_previews(world, self.plan.id, 1, 7, thumbnails=False)
        carole = world.client_as(world.carole, world.acme)
        self.agent = world.agent(world.carole, [self.base], shared_with=[world.dave])
        path = f"/api/configured-agents/{self.agent.id}/attachments"
        added = add(carole, jpeg(), "croquis.jpg", path=path)
        read(world, {jpeg(): SKETCH})  # with its real previews
        self.thread: str = added["conversation"]["id"]
        self.sketch = uuid.UUID(added["attachment"]["id"])

    def document(self, name: str, blocks: list[Any]) -> IndexedDocument:
        return self.world.indexed_document(self.base, blocks, name=name)

    def id_of(
        self, document: IndexedDocument | uuid.UUID, kind: str = "page", page: int | None = None
    ) -> uuid.UUID:
        """The preview of `document`, its last page by default."""
        identifier = document if isinstance(document, uuid.UUID) else document.id
        rows = self.world.worker_query(
            self.world.acme,
            "SELECT id, page FROM document_previews WHERE document_id = %s AND kind = %s"
            " ORDER BY page DESC",
            identifier,
            kind,
        )
        found: uuid.UUID = next(row["id"] for row in rows if page in (None, row["page"]))
        return found

    def address(self, document: IndexedDocument | uuid.UUID, kind: str = "page") -> str:
        return f"/api/previews/{self.id_of(document, kind)}"

    def leave(self, person: Person) -> None:
        carole = self.world.client_as(self.world.carole, self.world.acme)
        path = f"/api/knowledge-bases/{self.base.id}/members/{person.id}"
        assert carole.delete(path).status_code == 204
