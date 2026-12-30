"""The long conversations: what is measured, what decides (spec 038, FR-11, AC-7). Fake models."""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import BaseMessage

from tests.conftest import settings_for_tests
from tests.evaluations.campaign import RealProviders
from tests.evaluations.execution import CampaignRefused
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels, Reply
from tests.missions import __main__ as cli
from tests.missions import conversations
from tests.missions.conversations import TALKS, Played, decision, plan, play, run
from tests.missions.grading import present
from tests.missions.meter import Meter, metered

ENTRY = TEST_CATALOG.require("google_genai:gemini-test")
SETTINGS = settings_for_tests()
DAY = date(2026, 12, 30)


def test_each_answer_is_in_the_oldest_reports_only() -> None:
    for talk in TALKS:
        first, second, *others = talk.messages
        assert all(present(element, first + second) for element in talk.expected)
        assert not any(present(e, text) for text in others for e in talk.expected), talk.id
        assert all(10_000 < len(text) < 16_000 for text in talk.messages[:5])


async def test_a_summary_makes_a_long_conversation_cheaper(tmp_path: Path) -> None:
    """A model that answers with the facts when it still receives them; its summary keeps them."""
    talk = TALKS[0]

    def reply(messages: list[BaseMessage]) -> Reply:
        return " ".join(f for f in talk.facts if f in "".join(m.text for m in messages)) or "Noté"

    def usage(messages: list[BaseMessage]) -> tuple[int, int]:
        return sum(len(message.text) for message in messages) // 4, 20

    meter = Meter()
    models = metered(FakeModels(default=reply, usage=usage), meter)
    whole = await play(models, meter, ENTRY, talk, summary_tokens=None)
    short = await play(models, meter, ENTRY, talk, summary_tokens=12_000)
    assert whole.right and short.right and whole.calls == 9 < short.calls
    assert short.usd < whole.usd
    told = conversations.write([whole, short], ENTRY.id, 12_000, tmp_path / "one")
    written = told.read_text("utf-8") + (tmp_path / "one.json").read_text("utf-8")
    assert "**pas de décision**" in written and "Montreuil" not in written


def _played(summarized: bool, right: int, usd: float) -> list[Played]:
    return [Played(t.id, summarized, n < right, usd, 9, None) for n, t in enumerate(TALKS)]


@pytest.mark.parametrize(
    ("right", "usd", "word"),
    [(5, 0.09, "gardé"), (5, 0.1, "abandonné"), (4, 0.07, "gardé"), (3, 0.01, "abandonné")],
)
def test_one_conversation_may_be_lost(right: int, usd: float, word: str) -> None:
    played = [*_played(False, 5, 0.1), *_played(True, right, usd)]
    assert decision(played).word == word
    assert decision(played[:-1]).word == "pas de décision"


def test_nothing_leaves_without_the_code_of_this_campaign(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: dict[str, Any] = {
        "base": SETTINGS,
        "providers": RealProviders(chat_models=lambda _: pytest.fail("a model was asked for")),
        "reports": tmp_path,
    }
    made = plan(SETTINGS, day=DAY)
    told = "\n".join(made.lines)
    assert made.code is not None and f"Code de confirmation : {made.code}" in told
    assert "Messages : 90" in told and "Coût maximal : 5.00 $" in told
    others = {
        plan(SETTINGS, day=DAY + timedelta(days=1)).code,
        plan(SETTINGS, day=DAY, summary_tokens=20_000).code,
    }
    assert made.code not in others
    for code in (None, "", "00000000", *others):
        assert run(made, code, **given) is None
    with pytest.raises(CampaignRefused, match="pytest"):
        run(made, made.code, **given)
    assert list(tmp_path.iterdir()) == []

    # The commands show the announcement again instead of starting.
    monkeypatch.setattr(cli, "Settings", settings_for_tests)
    for name in ("requests", "conversations"):
        said: list[str] = []
        assert cli.main([name, "run", "--confirm", "00000000"], out=said.append) == 1
        assert said[0].startswith("Aucun appel") and "Code de confirmation" in said[1]
        assert cli.main([name, "plan"], out=said.append) == 0
