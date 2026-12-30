"""A result downloaded as a file (spec 036, T011 to T013; plan P1, P8; FR-1 to FR-6, FR-10 to FR-12;
AC-1, AC-2, AC-6)."""

from typing import Any

import pytest
from langchain_core.messages import BaseMessage

from app.core.config import Settings
from app.result_files import check
from tests.api.calculations import Sales
from tests.api.missions import code
from tests.api.result_exports import RUNS, cited, final, finished_run
from tests.api.result_files import (
    analyst_result,
    deck_of,
    lines_of,
    made,
    mission_result,
    name_of,
    word_of,
    written,
)
from tests.factories import World

TABLE = "| Contrat | Durée |\n| --- | --- |\n| Bail | trois mois [#] |"
TEXT = f"# Les préavis [#]\n\nLe préavis est de **trois mois** [#].\n\n- Un point [#]\n\n{TABLE}"
HOSTILE_TITLE = '..\\con/ : "Bilan" <2026>?*|.pdf '


@pytest.fixture
def desk(kb_world: World) -> World:
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


def test_a_word_file_of_the_analyst(desk: World) -> None:
    """AC-1: the whole result, with its true styles and the title of its sources, without any call
    to a model; without the sources when the person takes them away. The title is theirs."""
    given = analyst_result(desk, TEXT)
    calls = len(given.models.calls)
    assert given.check().json() == {"confidential": False, "title": "Les préavis"}

    response = given.ask(title="Bilan « été »")
    assert name_of(response) == "Bilan « été ».docx"
    assert (response.headers["cache-control"], response.headers["x-content-type-options"]) == (
        "no-store",
        "nosniff",
    )
    word = word_of(response)
    assert [(one.style.name, one.text) for one in word.paragraphs if one.text] == [
        ("Title", "Bilan « été »"),
        ("Heading 1", "Les préavis [1]"),
        ("Normal", "Le préavis est de trois mois [1]."),
        ("Forge Item", "Un point [1]"),
        ("Heading 1", "Sources"),
        ("Normal", "[1] Bail.pdf"),
    ]
    (table,) = word.tables
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["Contrat", "Durée"],
        ["Bail", "trois mois [1]"],
    ]
    # The title proposed is the first heading: written once, unless it carries a source.
    assert lines_of(given.ask(title="Les préavis"))[:2] == ["Les préavis", "Les préavis [1]"]
    once = lines_of(given.ask(title="Les préavis", with_sources=False))
    assert once[:2] == ["Les préavis", "Le préavis est de trois mois."]
    without = given.ask(with_sources=False)
    assert "[1]" not in "\n".join(lines_of(without)) and "Bail.pdf" not in lines_of(without)
    assert len(given.models.calls) == calls


def test_a_result_that_is_not_whole_says_so(desk: World) -> None:
    """FR-11: a text of the Analyst that was cut; a Mission whose result lacks something."""
    assert "Résultat incomplet" not in lines_of(analyst_result(desk, TEXT).ask())
    desk.clock.advance(minutes=1)
    assert lines_of(analyst_result(desk, TEXT, truncated=True).ask())[1] == "Résultat incomplet"
    desk.clock.advance(minutes=1)

    def no_answer(messages: list[BaseMessage]) -> str:
        return str(written("Trois mois [#].")(messages)).split("\n@")[0] + "\n@1 none"

    lacking = mission_result(desk, "", write=no_answer)
    assert lacking.final["ending"] != "complete"
    assert "Résultat incomplet" in lines_of(lacking.ask())


def test_a_presentation_of_a_mission(desk: World) -> None:
    """AC-2, AC-3: only when the plan said so. The sources are always there; too many slides are
    refused with their number."""
    slides = "\n\n".join(f"## Partie {n}\n\n- Trois mois [#]" for n in range(1, 4))
    given = mission_result(desk, f"# Les préavis\n\n{slides}", slides=True)
    response = given.ask(format="slides", with_sources=False)
    assert name_of(response) == "Bilan.pptx"
    deck = deck_of(response)
    assert [slide[0] for slide in deck[1:]] == ["Partie 1", "Partie 2", "Partie 3", "Sources"]
    assert all(any("Source : 1" in text for text in slide) for slide in deck[1:4])
    assert any("Bail.pdf" in text for text in deck[-1])
    assert lines_of(given.ask())[0] == "Bilan"  # in Word too

    desk.clock.advance(minutes=1)
    many = "\n\n".join(f"## Partie {n}\n\n- Trois mois [#]" for n in range(30))
    refused = mission_result(desk, f"# Long\n\n{many}", slides=True).ask(format="slides")
    assert (code(refused), refused.json()["slides"]) == ((422, "presentation_too_long"), 32)

    desk.clock.advance(minutes=1)
    plain = mission_result(desk, TEXT)
    assert code(plain.ask(format="slides")) == (409, "result_not_a_presentation")
    assert [(e["kind"], e["outcome"], e.get("reason")) for e in made(desk)] == [
        ("slides", "success", None),
        ("word", "success", None),
        ("slides", "denied", "presentation_too_long"),
        ("slides", "denied", "result_not_a_presentation"),
    ]


def test_the_calculations_are_sources(kb_world: World) -> None:
    """FR-3, FR-7: « [n] Calcul : title », beside the file it comes from."""
    sales = Sales(kb_world)
    result = sales.result()
    path = f"/api/conversations/{sales.thread}/messages/{result['message_id']}/file"
    lines = lines_of(sales.carole.post(path, json={"format": "word", "title": "Ventes"}))
    assert "[1] Calcul : Total par classe" in lines or "[2] Calcul : Total par classe" in lines
    assert "Total en barres" not in lines


def test_the_result_of_a_workflow(drive_world: World) -> None:
    """The sealed result comes back from the page; the titles come from the database."""
    world = drive_world
    document = world.indexed_document(world.contrats, ["Préavis"], name="Bail.pdf")
    run = finished_run(world, world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    path = f"{RUNS}/{run.id}/file"
    assert carole.get(path).json() == {"confidential": False, "title": None}
    result = final(run, "# Bilan\n\nTrois mois [1].", [cited(1, document)], incomplete=True)
    lines = lines_of(carole.post(path, json={"title": "Contrats", "result": result}))
    assert lines[:2] == ["Contrats", "Résultat incomplet"]
    assert lines[-1] == "[1] Bail.pdf"
    assert "nom-venu-de-la-page" not in "\n".join(lines)
    forged = result | {"text": "Tout va bien."}
    refused = carole.post(path, json={"title": "Contrats", "result": forged})
    assert code(refused) == (422, "result_not_recognized")


def test_names_are_safe(desk: World) -> None:
    """AC-6: the title may hold anything; its name nothing dangerous. Empty, too long or with a
    control character, it is refused."""
    given = analyst_result(desk, TEXT)
    response = given.ask(title=HOSTILE_TITLE)
    name = name_of(response)
    assert not set('\\/:*?"<>|') & set(name) and name.endswith(".docx")
    assert lines_of(response)[0] == HOSTILE_TITLE.strip()
    for wrong in ("", "  ", "x" * 201, "a\nb"):
        assert given.ask(title=wrong).status_code == 422


def test_a_file_that_lacks_something_is_not_given(
    desk: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-6 (FR-10): an error, in the log too, and nothing of the text."""
    given = analyst_result(desk, TEXT)

    def wrong(*args: Any, **named: Any) -> None:
        raise check.FileRefused("texts")

    monkeypatch.setattr(check, "check_word", wrong)
    response = given.ask()
    assert code(response) == (500, "result_file_failed")
    assert made(desk)[-1]["outcome"] == "error"


def test_the_title_proposed_is_never_the_request(desk: World) -> None:
    given = analyst_result(desk, "Trois mois [#].")
    assert given.check().json()["title"] == f"Résultat du {desk.clock.now():%d/%m/%Y}"


def test_a_history_that_is_over_gives_no_file(desk: World) -> None:
    """FR-13: as long as the conversation can be read, and no longer."""
    given = analyst_result(desk, TEXT)
    days = Settings.model_fields["conversation_retention_days"].default
    desk.clock.advance(days=days + 1)
    desk.renew_sessions()
    carole = desk.client_as(desk.carole, desk.acme)
    assert code(given.ask(carole)) == code(given.check(carole)) == (404, "conversation_not_found")
