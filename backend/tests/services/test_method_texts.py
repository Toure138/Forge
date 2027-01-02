"""What is recognized and removed from the texts of a method (spec 039, plan P3; FR-4, AC-3)."""

import pytest

from app.services.method_texts import Cleaner, fill, variables_in, without_holes

PASSAGE = "Le locataire peut donner congé à tout moment avec un préavis de trois mois au bailleur."


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("Lire https://exemple.fr/a?b=1 puis noter", "Lire […] puis noter"),
        ("Écrire à paul.dupont@exemple.fr.", "Écrire à […]."),
        ("Comparer « Bail Dupont » et Bail Dupont.pdf", "Comparer « […] » et […]"),
        ("Lire chaque bail, dont Bail.pdf", "Lire chaque bail, dont […]"),
        ("Ouvrir impayes-mars.xlsx, feuille 2", "Ouvrir […], feuille 2"),
        ("La famille Dupont doit 1 240 €", "La famille Dupont doit […]"),
        ("Un taux de 5 %, soit $12", "Un taux de […], soit $[…]"),
        ("Les 1 240 lignes de mars 2026, 3 par page", "Les […] lignes de mars 2026, 3 par page"),
        ("Au-delà de 500 € ou de 500 lignes", "Au-delà de 500 € ou de 500 lignes"),
        (
            "Noter que le locataire peut donner congé à tout moment avec un préavis, puis résumer",
            "Noter que […], puis résumer",
        ),
        (
            "Noter le préavis de trois mois du bailleur",
            "Noter le préavis de trois mois du bailleur",
        ),
    ],
    ids=[
        *(
            "web",
            "email",
            "document",
            "one-word",
            "file",
            "amount",
            "rate",
            "number",
            "asked",
            "extract",
        ),
        "few-words",
    ],
)
def test_what_is_recognized_is_removed_the_rest_stays(text: str, left: str) -> None:
    cleaner = Cleaner("Au-delà de 500 € d'impayé", ["Bail Dupont.pdf", "Bail.pdf"], [PASSAGE])
    assert cleaner.clean(text) == left
    assert (cleaner.removed > 0) == ("[…]" in left)


def test_a_value_is_put_in_its_place_once() -> None:
    text = "Impayés de {{mois}}, classe {{ classe }} et {{autre}}"
    assert variables_in(text) == ["mois", "classe", "autre"]
    filled = fill(text, {"mois": "{{classe}}", "classe": "3B"})
    assert filled == "Impayés de {{classe}}, classe 3B et {{autre}}"


@pytest.mark.parametrize(
    ("text", "left"),
    [("[…]", ""), ("Le […] de la", ""), ("loyers […] de mars", "loyers de mars")],
)
def test_what_a_search_keeps_without_its_holes(text: str, left: str) -> None:
    assert without_holes(text) == left
