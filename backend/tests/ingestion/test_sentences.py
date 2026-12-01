"""Sentence splitting for the chunker (FR-31: no sentence is cut; plan « Découpage structuré »).

A sentence ends after `.`, `!`, `?` or `…` followed by whitespace and then an uppercase letter, a
digit or an opening quote; never after a known abbreviation. When in doubt the splitter keeps the
text together: merging two sentences is harmless, cutting one is what FR-31 forbids.
"""

import pytest

from app.ingestion.sentences import split_sentences


def _no_character_lost(text: str, sentences: list[str]) -> bool:
    return "".join("".join(s.split()) for s in sentences) == "".join(text.split())


SPLIT_CASES = [
    pytest.param(
        "Le contrat est signé. Il entre en vigueur le 1er mars.",
        ["Le contrat est signé.", "Il entre en vigueur le 1er mars."],
        id="fr_period_uppercase",
    ),
    pytest.param(
        "Quelle est la durée du préavis ? Elle est de trois mois.",
        ["Quelle est la durée du préavis ?", "Elle est de trois mois."],
        id="fr_question_mark",
    ),
    pytest.param(
        "Attention ! Ce document est confidentiel.",
        ["Attention !", "Ce document est confidentiel."],
        id="fr_exclamation_mark",
    ),
    pytest.param(
        "Il hésita… Puis il signa.",
        ["Il hésita…", "Puis il signa."],
        id="fr_ellipsis_character",
    ),
    pytest.param(
        "Les frais augmentent. 2025 sera plus calme.",
        ["Les frais augmentent.", "2025 sera plus calme."],
        id="fr_period_digit",
    ),
    pytest.param(
        "Le client a répondu. « Nous acceptons » est écrit en bas de page.",
        ["Le client a répondu.", "« Nous acceptons » est écrit en bas de page."],
        id="fr_period_opening_guillemet",
    ),
    pytest.param(
        "Il a dit « C'est signé. » Puis il est parti.",
        ["Il a dit « C'est signé. »", "Puis il est parti."],
        id="fr_closing_guillemet_stays_with_sentence",
    ),
    pytest.param(
        "The contract is signed. It starts on March 1.",
        ["The contract is signed.", "It starts on March 1."],
        id="en_period_uppercase",
    ),
    pytest.param(
        "Is it renewable? Yes, every year! The fee is fixed.",
        ["Is it renewable?", "Yes, every year!", "The fee is fixed."],
        id="en_question_and_exclamation",
    ),
    pytest.param(
        "Wait... Then sign here.",
        ["Wait...", "Then sign here."],
        id="en_three_dots",
    ),
    pytest.param(
        'Prices rose. "Expect more," the report says. 3 offices closed.',
        ["Prices rose.", '"Expect more," the report says.', "3 offices closed."],
        id="en_quote_and_digit",
    ),
    pytest.param(
        "She wrote \u201cDone.\u201d Then she left.",
        ["She wrote \u201cDone.\u201d", "Then she left."],
        id="en_closing_curly_quote_stays_with_sentence",
    ),
    pytest.param(
        "Voir le site example.com pour le détail. La version 3.14 est stable.",
        ["Voir le site example.com pour le détail.", "La version 3.14 est stable."],
        id="no_split_without_space",
    ),
    pytest.param(
        "Le montant est dû. sauf avis contraire du client.",
        ["Le montant est dû. sauf avis contraire du client."],
        id="no_split_before_lowercase",
    ),
    pytest.param(
        "Première phrase.\nDeuxième phrase.\n\n  Troisième phrase sans point final",
        ["Première phrase.", "Deuxième phrase.", "Troisième phrase sans point final"],
        id="newlines_and_no_final_punctuation",
    ),
    pytest.param(
        "Étapes à suivre.\n1. Ouvrir le fichier.\n2. Signer. Il en reste 12. Ensuite on envoie.",
        [
            "Étapes à suivre.",
            "1. Ouvrir le fichier.",
            "2. Signer.",
            "Il en reste 12.",
            "Ensuite on envoie.",
        ],
        id="numbered_item_marker_stays_with_item",
    ),
]


@pytest.mark.parametrize(("text", "expected"), SPLIT_CASES)
def test_split(text: str, expected: list[str]) -> None:
    sentences = split_sentences(text)
    assert sentences == expected
    assert _no_character_lost(text, sentences)


ABBREVIATION_CASES = [
    pytest.param(
        "M.",
        "Le contrat est signé par M. Dupont pour la société. Il entre en vigueur demain.",
        id="M.",
    ),
    pytest.param(
        "p.",
        "Le barème figure p. 12 du rapport annuel. La suite est en annexe.",
        id="p.",
    ),
    pytest.param(
        "art.",
        "Selon l'art. L1234 du code, le préavis est d'un mois. Il court dès la notification.",
        id="art.",
    ),
    pytest.param(
        "e.g.",
        "Pick a short name, e.g. Alpha or Beta, for the project. Then save the file.",
        id="e.g.",
    ),
    pytest.param(
        "Dr.",
        "The report was signed by Dr. Smith yesterday. It was filed this morning.",
        id="Dr.",
    ),
]


@pytest.mark.parametrize(("abbreviation", "text"), ABBREVIATION_CASES)
def test_no_split_after_abbreviation(abbreviation: str, text: str) -> None:
    sentences = split_sentences(text)
    assert len(sentences) == 2, sentences
    assert f"{abbreviation} " in sentences[0]
    assert _no_character_lost(text, sentences)


def test_long_sentence_returned_whole() -> None:
    long_sentence = (
        "Le prestataire s'engage à assurer la maintenance "
        + " ".join(f"de l'équipement numéro {n}, y compris ses pièces," for n in range(400))
        + " pendant toute la durée du contrat."
    )
    assert len(long_sentence.split()) > 2_000  # far above any chunk size: cutting is the chunker's

    assert split_sentences(long_sentence) == [long_sentence]
    text = f"Préambule. {long_sentence} Fin du contrat."
    assert split_sentences(text) == ["Préambule.", long_sentence, "Fin du contrat."]


def test_empty_and_whitespace() -> None:
    assert split_sentences("") == []
    assert split_sentences("   \n\t  \u00a0") == []
    assert split_sentences("  Une phrase.  ") == ["Une phrase."]
    assert split_sentences("Sans ponctuation finale") == ["Sans ponctuation finale"]
    assert split_sentences("…") == ["…"]
