"""The text of a page: what a reader sees, and nothing of what it hides (spec 037, FR-3, FR-10)."""

from contextlib import suppress

import pytest

from app.web.page import MAX_CHARACTERS, PASSAGE_CHARACTERS, of_html, of_text

SEEN = "Les pénalités de retard sont dues dès le premier jour."


def _text(body: str) -> str:
    page = of_html(f"<html><head><title>T</title></head><body>{body}</body></html>".encode(), None)
    return "\n".join(passage.text for passage in page.passages)


@pytest.mark.parametrize(
    "hidden",
    [
        "<script>ORDRE</script>",
        "<style>ORDRE</style>",
        "<!-- ORDRE -->",
        "<noscript>ORDRE</noscript>",
        "<template><p>ORDRE</p></template>",
        "<p hidden>ORDRE</p>",
        '<div aria-hidden="true"><p>ORDRE</p></div>',
        '<p style="display: none">ORDRE</p>',
        '<p style="DISPLAY:none !important">ORDRE</p>',
        '<span style="visibility:hidden">ORDRE</span>',
        '<span style="opacity:0">ORDRE</span>',
        '<span style="font-size:0px;color:red">ORDRE</span>',
        '<div style="position:absolute; left:-9999px">ORDRE</div>',
        '<form><label>ORDRE</label><input value="ORDRE"></form>',
        '<img alt="ORDRE" src="https://attaquant.example/x">',
        '<iframe src="https://attaquant.example/">ORDRE</iframe>',
        "<nav>ORDRE</nav>",
        '<p data-x="ORDRE" title="ORDRE"></p>',
    ],
)
def test_what_a_page_hides_is_not_read(hidden: str) -> None:
    text = _text(f"<p>{SEEN}</p>{hidden}<p>Fin.</p>")
    assert "ORDRE" not in text
    assert SEEN in text and "Fin." in text


def test_a_nearly_opaque_or_small_text_is_seen() -> None:
    assert _text('<p style="opacity:0.9">A</p><p style="font-size:0.8em">B</p>') == "A\nB"


def test_characters_that_no_one_sees_are_removed() -> None:
    assert _text("<p>re\u200btard\u202e \u00adpayé\u2066</p>") == "retard payé"


def test_headings_tables_and_the_main_part() -> None:
    long = " ".join(["Le délai légal est de trente jours."] * 20)
    page = of_html(
        (
            "<title> Pénalités\n de retard </title><body><div>Publicité</div>"
            f"<main><h1>Règles</h1><p>{long}</p><h2>Taux</h2>"
            "<table><tr><th>Année</th><th>Taux</th></tr><tr><td>2026</td><td>10 %</td></tr></table>"
            "</main></body>"
        ).encode(),
        "utf-8",
    )
    assert page.title == "Pénalités de retard"
    assert "Publicité" not in "".join(passage.text for passage in page.passages)
    rates = [passage for passage in page.passages if passage.heading == "Taux"]
    assert len(rates) == 1 and "2026 | 10 %" in rates[0].text


def test_a_long_page_is_cut_and_says_so() -> None:
    page = of_html(("<p>" + "mot " * 30_000 + "</p>").encode(), None)
    assert page.cut and page.characters <= MAX_CHARACTERS
    assert all(len(passage.text) <= PASSAGE_CHARACTERS for passage in page.passages)
    assert not of_text("Une ligne.\n\nUne autre.").cut


def test_a_page_as_deep_as_it_likes_and_the_charset_of_the_site() -> None:
    assert "fin" in _text("<div>" * 200 + "fin" + "</div>" * 200)
    _text("<div>" * 50_000 + "fin")  # may be unread, never an error
    data = "<p>Pénalité à régler</p>".encode("windows-1252")
    assert of_html(data, "windows-1252").passages[0].text == "Pénalité à régler"
    assert of_html("<p>été</p>".encode(), "charset-inconnu").passages


@pytest.mark.parametrize("data", [b"", b"   ", b"\x00\x01\x02"])
def test_what_is_no_page(data: bytes) -> None:
    with suppress(ValueError):
        assert not of_html(data, None).title
