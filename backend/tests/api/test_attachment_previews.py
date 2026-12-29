"""The thumbnail of an attached image (spec 028, T016; FR-15; AC-9)."""

from tests.attachment_helpers import add, read
from tests.factories import World
from tests.previews import pdf, png, tiff


def test_thumbnail_of_image_only(kb_world: World) -> None:
    """Ready images only: not a PDF, though its pages can be seen from a source, nor a text."""
    world = kb_world
    client = world.client_as(world.carole, world.acme)
    contents = {"croquis.png": png(), "scan.tiff": tiff(), "devis.pdf": pdf(1), "note.txt": b"Oui."}
    thread = None
    for name, content in contents.items():
        thread = add(client, content, name, thread)["conversation"]["id"]
        world.clock.advance(seconds=1)
    path = f"/api/conversations/{thread}/attachments"
    waiting = client.get(path).json()["attachments"]
    assert [file["preview"] for file in waiting] == [None] * 4

    read(world, dict.fromkeys(contents.values(), "Lu."))
    files = {file["name"]: file["preview"] for file in client.get(path).json()["attachments"]}
    assert files["devis.pdf"] is files["note.txt"] is None
    for name in ("croquis.png", "scan.tiff"):
        assert set(files[name]) == {"thumbnail", "page"}
        for kind, side in (("thumbnail", 320), ("page", 400)):
            shown = files[name][kind]
            assert set(shown) == {"id", "width", "height"}
            assert (shown["width"], shown["height"]) == (side, side // 2)
            image = client.get(f"/api/previews/{shown['id']}")
            assert image.headers["content-type"] == "image/jpeg"

    # No room was left for them: the file is there all the same.
    world.worker_execute(world.acme, "DELETE FROM document_previews")
    assert [file["preview"] for file in client.get(path).json()["attachments"]] == [None] * 4
