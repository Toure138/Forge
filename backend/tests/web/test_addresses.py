"""Which addresses Forge may open, and those that a person wrote (spec 037, FR-2, FR-4; AC-3)."""

import pytest

from app.web.addresses import MAX_GIVEN, clean, site_of, written_by_a_person


@pytest.mark.parametrize(
    "address",
    [
        "http://regles.example.com/",
        "ftp://regles.example.com/",
        "file:///etc/passwd",
        "https://127.0.0.1/",
        "https://127.1/",
        "https://0x7f.1/",
        "https://2130706433/",
        "https://[::1]/",
        "https://localhost/",
        "https://moi@regles.example.com/",
        "https://moi:secret@regles.example.com/",
        "https://regles.example.com:8443/",
        "https://regles.example.com./",
        "https://regles.example.com\\@autre.example.com/",
        "https://regles.example.com/\nHost: autre",
        "https://regles.example.com/ a",
        "https://" + "a" * 2_050 + ".example.com/",
        "javascript:alert(1)",
        "",
    ],
)
def test_what_may_never_be_opened(address: str) -> None:
    assert clean(address) is None


def test_an_address_is_kept_as_it_is_without_its_fragment() -> None:
    assert clean("https://Regles.example.com/a?b=1#c") == "https://regles.example.com/a?b=1"
    assert clean("https://regles.example.com:443/a") == "https://regles.example.com/a"
    assert site_of("https://www.regles.example.com/a") == "regles.example.com"
    assert site_of(clean("https://règles.example.com/") or "").startswith("xn--")


def test_the_addresses_that_a_person_wrote() -> None:
    request = (
        "Compare (voir https://a.example.com/loi_(2026)) avec https://b.example.com/x, puis "
        "« https://a.example.com/loi_(2026) ». Pas http://c.example.com ni https://10.0.0.1/."
    )
    assert written_by_a_person(request) == (
        "https://a.example.com/loi_(2026)",
        "https://b.example.com/x",
    )
    many = " ".join(f"https://s{n}.example.com/" for n in range(9))
    assert len(written_by_a_person(many)) == MAX_GIVEN
