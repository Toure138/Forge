"""The control of the 40 requests (spec 038, FR-13, AC-8). No model is called for real here."""

from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from langchain_core.messages import BaseMessage

from app.agents.choice.rules import choose
from app.agents.rag.prompts import escape_text
from app.schemas.choices import Mode
from tests.agents.test_choice_reader import recorded
from tests.api.choices import CATALOG, FAST
from tests.conftest import settings_for_tests
from tests.evaluations.campaign import RealProviders
from tests.evaluations.execution import CampaignRefused
from tests.fakes.models import FakeModels, Reply
from tests.missions import requests
from tests.missions.meter import Meter, metered
from tests.missions.requests import (
    MODES,
    Answered,
    accepted,
    ask,
    load,
    plan,
    report,
    run,
    told_action,
)

EVERY = load()
ASKED = [one for one in EVERY if one.mode is not None]
ACTIONS = [one for one in EVERY if one.mode is None]
SETTINGS = settings_for_tests()
DAY = date(2026, 12, 30)


def _answers(*wrong: tuple[str, Mode], **actions: str | None) -> list[Answered]:
    given = dict(wrong)
    return [
        Answered(
            one.id,
            one.mode,
            given.get(one.id, one.mode or "direct"),
            "one_answer",
            one.action,
            actions.get(one.id, one.action),
        )
        for one in EVERY
    ]


def test_the_requests_agree_with_the_rule() -> None:
    """The mode written for each is the one that the rule gives to a right reading."""
    assert len(ASKED) == len({one.id for one in ASKED}) == len({one.text for one in ASKED}) == 40
    assert [one.id for one in ASKED if choose(one.facts, MODES).mode != one.mode] == []
    assert min(Counter(one.mode for one in ASKED).values()) >= 8
    # Spec 040: and the action; none for a request that only wants an answer.
    assert len(ACTIONS) == len({one.text for one in ACTIONS}) == 20
    assert [one.id for one in EVERY if told_action(one.facts) != one.action] == []


def test_a_wrong_action_refuses_the_whole_and_a_missed_one_does_not() -> None:
    """Spec 040: « aucune action fausse n'est tolérée ; une action non trouvée l'est »."""
    missed = accepted(_answers(**dict.fromkeys((one.id for one in ACTIONS), None)))
    assert (missed.accepted, missed.actions_found) == (True, 0)
    for wrong in ({"Q01": "launch"}, {"F01": "find"}, {"F14": "open_screen:models"}):
        verdict = accepted(_answers(**wrong))
        assert (verdict.accepted, verdict.wrong_actions) == (False, tuple(wrong))


def test_34_right_are_accepted_and_33_are_not() -> None:
    """AC-8. An analysis or a Mission that went elsewhere is a fault, never a danger."""
    ids = [one.id for one in ASKED if one.mode in ("analysis", "mission")]
    wrong: list[tuple[str, Mode]] = [(id, "question") for id in ids]
    assert accepted(_answers(*wrong[:6])).accepted
    refused = accepted(_answers(*wrong[:7]))
    assert (refused.accepted, refused.right, refused.astray) == (False, 33, ())


@pytest.mark.parametrize("id", ["D01", "Q01"])
def test_a_simple_request_sent_to_a_mission_refuses_the_whole(id: str) -> None:
    answers = _answers((id, "mission"))
    verdict = accepted(answers)
    assert (verdict.accepted, verdict.right, verdict.astray) == (False, 39, (id,))
    assert "**Refusé** : 39 justes sur 40" in report(answers, FAST, 0.01)


def test_a_campaign_that_is_not_whole_is_not_accepted() -> None:
    assert not accepted(_answers()[:59]).accepted


async def test_the_requests_go_through_the_reader_and_the_rule(tmp_path: Path) -> None:
    """A model that reads right, but for one request that it answers with a text."""
    readings = {escape_text(one.text): one.facts for one in EVERY}

    def reply(messages: list[BaseMessage]) -> Reply:
        found = next(facts for text, facts in readings.items() if text in messages[-1].text)
        if found is ASKED[0].facts:
            return "Je ne sais pas."
        return recorded(found.model_dump())

    meter = Meter()
    models = metered(FakeModels(default=reply, usage=(500, 50)), meter)
    answers = await ask(models, meter, FAST, EVERY, CATALOG)
    assert (answers[0].given, answers[0].rule) == ("question", "fallback")
    verdict = accepted(answers)
    assert (verdict.right, verdict.actions_found, verdict.wrong_actions) == (39, 20, ())
    assert meter.cap.spent_usd > 0
    told = requests.write(answers, FAST, meter.cap.spent_usd, tmp_path / "one")
    written = told.read_text("utf-8") + (tmp_path / "one.json").read_text("utf-8")
    assert "| D01 | direct | question | fallback |" in written
    assert not [one.id for one in EVERY if one.text in written]


def test_nothing_leaves_without_the_code_of_this_campaign(tmp_path: Path) -> None:
    providers = RealProviders(chat_models=lambda _: pytest.fail("a model was asked for"))
    made = plan(SETTINGS, day=DAY, model=FAST, catalog=CATALOG)
    told = "\n".join(made.lines)
    assert made.code is not None and f"Code de confirmation : {made.code}" in told
    assert "Appels : 60" in told and "Coût maximal : 0.18 $" in told
    other = plan(SETTINGS, day=DAY + timedelta(days=1), model=FAST, catalog=CATALOG).code
    assert other != made.code
    for code in (None, "", "00000000", other):
        assert run(made, code, base=SETTINGS, providers=providers, reports=tmp_path) is None
    with pytest.raises(CampaignRefused, match="pytest"):
        run(made, made.code, base=SETTINGS, providers=providers, reports=tmp_path)
    assert run(replace(made, code=None), made.code, base=SETTINGS) is None

    dear = plan(SETTINGS, day=DAY, model="anthropic:claude-opus-5-5", catalog=CATALOG)
    assert dear.code is None and "REFUSÉ" in dear.lines[-1]
