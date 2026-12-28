import pytest

from app.services.conversation_titles import make_title, rename_title, title_key


def test_make_title_normalizes_and_shortens() -> None:
    assert make_title("  Bonjour\n\t le\u202e monde  ") == "Bonjour le monde"
    assert make_title(" \n\u202e") == "Sans titre"
    sentence = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu"
    title = make_title(sentence)
    assert len(title) <= 60 and title.endswith("…")
    assert sentence.startswith(title.removesuffix("…"))
    assert make_title("x" * 100) == "x" * 59 + "…"


def test_title_key_normalizes_accents_and_case() -> None:
    assert title_key("  ÉTÉ  À  Paris ") == "ete a paris"


@pytest.mark.parametrize("title", ["", " " * 3, "a" * 101, "foo\nbar", "a\u202eb"])
def test_rename_rejects_bad_title(title: str) -> None:
    with pytest.raises(ValueError):
        rename_title(title)


def test_rename_strips_edges() -> None:
    assert rename_title("  Contrats été  ") == "Contrats été"
