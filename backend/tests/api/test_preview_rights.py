"""Who receives an image (spec 028, T013; FR-18 to FR-20; AC-12, AC-13; the end of T009)."""

import uuid

import httpx
import pytest

from tests.api.test_members import change_role
from tests.factories import Person, World
from tests.preview_site import Site

NOT_FOUND = {"code": "preview_not_found", "message": "Preview not found."}


@pytest.fixture
def site(kb_world: World) -> Site:
    return Site(kb_world)


def test_who_sees_what(site: Site) -> None:
    """AC-12: Carole alone. The others are answered as for the original: nothing tells Dave nor
    Gina that an image exists; Alice is told that she is not a member of the base, and it is
    logged, but nothing of the file that Carole attached."""
    world = site.world
    own = {kind: site.address(site.photo, kind) for kind in ("page", "thumbnail")}
    files = {kind: site.address(site.sketch, kind) for kind in ("page", "thumbnail")}
    unknown = f"/api/previews/{uuid.uuid4()}"

    def ask(person: Person, address: str, org: uuid.UUID = world.acme) -> httpx.Response:
        return world.client_as(person, org).get(address)

    original = f"/api/knowledge-bases/{site.base.id}/documents/{site.photo.id}/original"
    refused = ask(world.dave, original)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    logged = len(world.audit(world.acme))
    for address in own.values():
        assert ask(world.carole, address).content == site.jpeg
        denied = ask(world.dave, address)
        assert (denied.status_code, denied.json()) == (403, refused.json())
        alice = ask(world.alice, address)
        assert (alice.status_code, alice.json()["code"]) == (403, "not_a_knowledge_base_member")
        entry = world.audit(world.acme)[-1]
        assert (entry["action"], entry["target_id"]) == (
            "knowledge_base.access_denied",
            str(site.base.id),
        )
    # Dave: two refusals; Alice: two as well.
    assert len(world.audit(world.acme)) == logged + 4
    # The same for a preview that does not exist.
    assert ask(world.dave, unknown).json() == refused.json()

    for address in files.values():
        assert ask(world.carole, address).content.startswith(b"\xff\xd8\xff")
        assert (ask(world.alice, address).status_code, ask(world.alice, address).json()) == (
            404,
            NOT_FOUND,
        )
        assert ask(world.dave, address).json() == refused.json()
    for person, org, addresses in (
        (world.gina, world.globex, [*own.values(), *files.values(), unknown]),
        (world.eve, world.acme, [*own.values(), *files.values(), unknown]),
        (world.carole, world.acme, [unknown]),
    ):
        for address in addresses:
            answer = ask(person, address, org)
            assert (answer.status_code, answer.json()) == (404, NOT_FOUND)


def test_rights_read_again(site: Site) -> None:
    """AC-13: the access lost, given back, the person become a Guest, the document deleted."""
    world = site.world
    world.add_kb_member(site.base, world.eve, "owner")
    photo, sketch = site.address(site.photo), site.address(site.sketch)
    carole = world.client_as(world.carole, world.acme)
    eve = world.client_as(world.eve, world.acme)
    members = f"/api/knowledge-bases/{site.base.id}/members"
    assert eve.delete(f"{members}/{world.carole.id}").status_code == 204
    assert (carole.get(photo).status_code, carole.get(photo).json()) == (404, NOT_FOUND)
    assert carole.get(sketch).status_code == 200
    world.add_kb_member(site.base, world.carole, "reader")
    assert carole.get(photo).status_code == 200

    assert change_role(world, world.bob, world.carole.id, "guest").status_code == 200
    assert carole.get(sketch).status_code == 200
    denied = carole.get(photo)
    assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
    assert change_role(world, world.bob, world.carole.id, "member").status_code == 200

    path = f"/api/knowledge-bases/{site.base.id}/documents/{site.photo.id}"
    assert eve.delete(path).status_code == 204
    assert (eve.get(photo).status_code, eve.get(photo).json()) == (404, NOT_FOUND)


def test_conversation_no_longer_visible(site: Site) -> None:
    """Expired, though the worker has not erased it yet; and deleted (AC-5)."""
    world, sketch = site.world, site.address(site.sketch)
    carole = world.client_as(world.carole, world.acme)
    assert carole.get(sketch).status_code == 200
    world.clock.advance(days=366)
    world.renew_sessions()
    late = world.client_as(world.carole, world.acme)
    assert late.get(site.address(site.photo)).status_code == 200
    assert (late.get(sketch).status_code, late.get(sketch).json()) == (404, NOT_FOUND)


def test_deleted_file(site: Site) -> None:
    sketch = site.address(site.sketch)
    carole = site.world.client_as(site.world.carole, site.world.acme)
    path = f"/api/conversations/{site.thread}/attachments/{site.sketch}"
    assert carole.delete(path).status_code == 204
    assert (carole.get(sketch).status_code, carole.get(sketch).json()) == (404, NOT_FOUND)
