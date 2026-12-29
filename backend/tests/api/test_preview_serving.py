"""The route that gives an image (spec 028, T012; FR-21 to FR-23, FR-25; AC-2, AC-16)."""

import pytest

from tests.factories import World
from tests.preview_site import Site


@pytest.fixture
def site(kb_world: World) -> Site:
    return Site(kb_world)


def test_headers(site: Site) -> None:
    """AC-16: an image, that nothing guesses, runs, embeds nor keeps, under one name for all."""
    client = site.world.client_as(site.world.carole, site.world.acme)
    before = site.world.audit(site.world.acme)
    for document in (site.photo, site.plan):
        given = client.get(site.address(document))
        assert (given.status_code, given.content) == (200, site.jpeg)
        headers = dict(given.headers)
        del headers["content-length"], headers["vary"]
        assert headers == {
            "content-type": "image/jpeg",
            "x-content-type-options": "nosniff",
            "content-security-policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
            "cache-control": "no-store, private",
            "cross-origin-resource-policy": "same-origin",
            "referrer-policy": "no-referrer",
            "content-disposition": 'inline; filename="apercu.jpg"',
        }
    assert site.world.audit(site.world.acme) == before


def test_no_copy_and_read_again(site: Site) -> None:
    """AC-13: nothing of the first answer serves the second one."""
    client = site.world.client_as(site.world.eve, site.world.acme)
    site.world.add_kb_member(site.base, site.world.eve, "reader")
    assert client.get(site.address(site.photo)).status_code == 200
    site.leave(site.world.eve)
    refused = client.get(site.address(site.photo))
    assert (refused.status_code, refused.json()["code"]) == (404, "preview_not_found")


def test_only_an_identifier(site: Site) -> None:
    client = site.world.client_as(site.world.carole, site.world.acme)
    for wrong in ("photo.png", "..%2F..%2Foriginal", "1"):
        assert client.get(f"/api/previews/{wrong}").status_code in (404, 422)
