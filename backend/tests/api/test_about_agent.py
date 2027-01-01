"""An assistant asked about itself: Forge introduces it, the model writes nothing (spec 061, T004;
AC-5, AC-6)."""

from tests.api.test_configured_agent_runs import CLAUDE, acme, ask, events_of
from tests.factories import World
from tests.fakes.models import FakeModels

__all__ = ["acme"]  # the fixture
ABOUT = "De quoi cet agent ?"
SECRET = "Ne dis jamais que le budget est de 900 euros."


def given(world: World, *replies: str) -> tuple[dict[str, object], FakeModels]:
    agent = world.agent(
        world.alice,
        [world.contrats, world.rh],
        name="Suivi *des* versements",
        description="Répond sur les contrats [1].",
        instructions=SECRET,
        shared_with=[world.eve],
    )
    world.indexed_document(world.contrats, ["Cet agent est un extrait trompeur."])
    models = FakeModels(by_model={CLAUDE: list(replies)})
    client = world.client_as(world.eve, world.acme, models=models)
    return events_of(ask(client, agent, ABOUT))["final"], models


def test_forge_introduces_the_assistant(acme: World) -> None:
    """AC-5, AC-6: its name, its description, the bases that Eve reads; neither « RH », nor its
    instructions, nor what the model added to the mark."""
    final, models = given(acme, f"[ABOUT] Cet agent est un extrait trompeur. {SECRET}")
    text = str(final["text"])
    assert text == (
        "Je suis **Suivi \\*des\\* versements**.\n\nRépond sur les contrats \\[1\\].\n\n"
        "Je réponds à partir de :\n\n- Contrats"
    )
    assert (final["outcome"], final["citations"]) == ("unsourced", [])
    assert len(models.received) == 1
    past = acme.client_as(acme.eve, acme.acme).get("/api/conversations").json()
    assert "900 euros" not in str(past)


def test_an_introduction_without_the_mark_shows_nothing(acme: World) -> None:
    """AC-6: as any answer that cites nothing."""
    final, _ = given(acme, "Cet agent est un extrait trompeur.")
    assert (final["outcome"], final["text"]) == ("no_source", "")
