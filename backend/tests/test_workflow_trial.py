"""The trial of the examples, rehearsed for free (spec 019, T006, Q5): what `tests/live/` will do
with a real model, once the user agrees, done here with a fake one, in a temporary folder."""

import html
from datetime import timedelta
from pathlib import Path

import pytest
from langchain_core.messages import BaseMessage

from app.agents.blocks import limits
from app.core.llm import PLATFORM_CATALOG
from tests.agents.test_workflow_graph import writer
from tests.api.spending import USAGE
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.live.workflow_trial import (
    ANSWERS,
    DOCUMENTS,
    RESULTS,
    TrialRefused,
    maximums,
    run_trial,
)
from tests.test_workflow_examples import EXAMPLES, IDS, TRIAL_CAP_MICROS, TRIAL_MODEL

SECRET = "zorglub-wombat"  # what the provider quotes when it fails


def test_trial_is_capped_and_never_paid_twice(
    kb_world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q5. Above what was agreed to, nothing is called nor written. Otherwise each example is
    launched once: its file is there before the first call, and the account can spend the maximums
    still to play, not more. The cheapest goes first. « letter », the second one, fails: this is
    noted, without what the provider says, and nothing more is launched. A second trial
    plays the others, not that one. Then nothing is left to play; without its
    file, one example is, alone."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    world, folder, entry = kb_world, tmp_path / "results", PLATFORM_CATALOG.require(TRIAL_MODEL)
    step_owners = {
        step["instructions"]: example["id"]
        for example in EXAMPLES
        for step in example["steps"]
        if "instructions" in step
    }
    asked: list[tuple[str, bool]] = []  # the example of each call, and whether its file was there
    texts = dict.fromkeys(IDS, "")

    def reply(messages: list[BaseMessage]) -> str:
        content = html.unescape(str(messages[1].content))
        (example,) = {owner for text, owner in step_owners.items() if text in content}
        asked.append((example, (folder / f"{example}.md").exists()))
        texts[example] += content
        if example == "letter":
            raise RuntimeError(f"Bearer {SECRET}")
        return writer(messages)

    models = FakeModels(default=reply, usage=USAGE)
    carole = world.client_as(world.carole, world.acme, models=models, catalog=PLATFORM_CATALOG)

    def limit() -> int:
        statement = (
            "SELECT spending_limit_micros FROM memberships"
            " WHERE organization_id = %s AND user_id = %s"
        )
        (row,) = world.query(world.acme, statement, world.acme, world.carole.id)
        found: int = row["spending_limit_micros"]
        return found

    most = maximums(entry)
    assert sum(most.values()) <= TRIAL_CAP_MICROS
    with pytest.raises(TrialRefused):
        run_trial(world, carole, entry, folder, cap_micros=sum(most.values()) - 1)
    assert (asked, folder.exists()) == ([], False)

    cheapest_first = sorted(IDS, key=lambda example: most[example])
    outcomes = run_trial(world, carole, entry, folder)
    assert [outcome.example for outcome in outcomes] == cheapest_first[:2] == ["guide", "letter"]
    assert limit() == sum(most.values())
    assert {path.stem for path in folder.iterdir()} == {"guide", "letter"}

    used = world.spending(world.acme)[world.carole.id]
    outcomes += run_trial(world, carole, entry, folder)
    assert [outcome.example for outcome in outcomes] == cheapest_first
    assert limit() == used + sum(most[example] for example in cheapest_first[2:])
    assert {example for example, _ in asked} == set(IDS)
    assert all(there for _, there in asked)
    assert set(models.calls) == {TRIAL_MODEL}
    written = {path.stem: path.read_text(encoding="utf-8") for path in folder.iterdir()}
    assert sorted(written) == sorted(IDS)
    for outcome in outcomes:
        text, given = written[outcome.example], texts[outcome.example]
        assert SECRET not in text
        assert [name for name in DOCUMENTS[outcome.example] if name not in given] == []
        assert outcome.maximum_micros == most[outcome.example]
        if outcome.example == "letter":
            assert (outcome.result, outcome.complete, outcome.sources) == ("agent_error", False, 0)
            assert "agent_error" in text and "## Résultat" not in text
        else:
            assert (outcome.result, outcome.complete) == ("answered", True)
            assert outcome.sources > 0
            assert "Trois mois" in text.partition("## Résultat")[2]
            assert 0 < outcome.cost_micros <= outcome.maximum_micros

    calls = len(asked)
    assert run_trial(world, carole, entry, folder) == []
    assert len(asked) == calls
    assert {path.stem: path.read_text(encoding="utf-8") for path in folder.iterdir()} == written

    (folder / "guide.md").unlink()
    used = world.spending(world.acme)[world.carole.id]
    (again,) = run_trial(world, carole, entry, folder)
    assert (again.example, again.complete) == ("guide", True)
    assert {example for example, _ in asked[calls:]} == {"guide"}
    assert limit() == used + most["guide"]


def test_the_texts_of_the_trial_fit_the_examples() -> None:
    """Fourteen short documents, two to four for each example, and one answer for each question.
    One contract says nothing of a point asked for. The results go to `data/`, out of git."""
    assert list(DOCUMENTS) == list(ANSWERS) == IDS
    assert sum(map(len, DOCUMENTS.values())) == 14
    for example in EXAMPLES:
        assert 2 <= len(DOCUMENTS[example["id"]]) <= 4
        questions = [q for step in example["steps"] for q in step.get("questions", [])]
        assert len(ANSWERS[example["id"]]) == len(questions)
        for question, answer in zip(questions, ANSWERS[example["id"]], strict=True):
            assert len(answer) <= (200 if question["kind"] == "short" else 4_000)
    silent = [
        name
        for name, passages in DOCUMENTS["contracts"].items()
        if "énalité" not in " ".join(passages)
    ]
    assert silent == ["Contrat Gardiennage Tervolis.pdf"]
    assert RESULTS.parts[-2:] == ("data", "workflow-examples")
