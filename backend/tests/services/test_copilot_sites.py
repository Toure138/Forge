"""Which sites the copilot refuses (spec 042, FR-8, FR-21; AC-5)."""

import pytest
from pydantic import ValidationError

from app.schemas.copilot import CopilotSites, forbidden_site
from app.services.copilot_sites import STARTING_SITES, is_forbidden


@pytest.mark.parametrize(
    ("site", "forbidden"),
    [
        ("mabanque.fr", True),
        ("espace.client.mabanque.fr", True),
        ("MaBanque.FR", True),
        ("mabanque.fr.", True),
        ("mabanque.fr:8443", True),
        ("mabanque.fr.exemple.com", False),
        ("pasmabanque.fr", False),
        ("fr", False),
        ("localhost:5173", False),
    ],
)
def test_a_site_stands_for_its_sub_domains(site: str, forbidden: bool) -> None:
    assert is_forbidden(site, ["mabanque.fr"]) is forbidden


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("mabanque.fr", "mabanque.fr"),
        (" https://www.MaBanque.fr/compte?id=1#x ", "mabanque.fr"),
        ("mabanque.fr:443", "mabanque.fr"),
        ("mabanque.fr.", "mabanque.fr"),
        ("société.fr", "xn--socit-esab.fr"),
    ],
)
def test_what_a_person_types(typed: str, kept: str) -> None:
    assert forbidden_site(typed) == kept


@pytest.mark.parametrize("typed", ["", "fr", "ma banque.fr", "*.fr", "http://", "a..fr", "é" * 80])
def test_not_a_site(typed: str) -> None:
    with pytest.raises(ValueError):
        forbidden_site(typed)


def test_at_most_two_hundred() -> None:
    CopilotSites(sites=[f"site{n}.fr" for n in range(200)])
    with pytest.raises(ValidationError):
        CopilotSites(sites=[f"site{n}.fr" for n in range(201)])


def test_the_list_of_forge_is_written_as_it_is_compared() -> None:
    assert len(set(STARTING_SITES)) == len(STARTING_SITES)
    for site in STARTING_SITES:
        assert site == "bnpparibas" or forbidden_site(site) == site  # a name of its own
