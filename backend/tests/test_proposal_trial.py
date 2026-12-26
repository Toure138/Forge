"""The trial of the proposals, rehearsed for free (spec 021, T019, AC-18): what `tests/live/` will
do with a real model, once the user agrees, done here with a fake one, in a temporary folder."""

from pathlib import Path

from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.proposal.agent import max_cost_micros
from app.core.llm import PLATFORM_CATALOG, bounded
from tests.agents.test_proposal import IMPOSSIBLE, PRECISIONS, PROPOSAL, answered
from tests.api.spending import USAGE
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.live.proposal_trial import NEEDS, RESULTS, run_trial
from tests.test_workflow_examples import TRIAL_MODEL

SECRET = "zorglub-wombat"  # what the provider quotes when it fails
ANSWERS = {"proposal": PROPOSAL, "precisions": PRECISIONS, "impossible": IMPOSSIBLE}


def test_trial_stops_before_the_cap(kb_world: World, tmp_path: Path) -> None:
    """The server refuses the request whose maximum could go beyond what was agreed to: nothing is
    called for it, and it can be sent once the user agrees again. The file of each need is there
    before its call; one that has a file is never sent again. A provider that fails stops all."""
    world, folder = kb_world, tmp_path / "results"
    entry = PLATFORM_CATALOG.require(TRIAL_MODEL)
    most = max_cost_micros(bounded(entry, OUTPUT_TOKENS))
    asked: list[str] = []
    broken = False

    def reply(messages: list[BaseMessage]) -> AIMessage:
        # The newest file is that of the need being sent: created before its call.
        (new,) = {path.stem for path in folder.iterdir()} - set(asked)
        asked.append(new)
        if broken:
            raise RuntimeError(f"Bearer {SECRET}")
        (expected,) = {need.expected for need in NEEDS if need.id == new}
        return answered(ANSWERS[expected])

    models = FakeModels(default=reply, usage=USAGE)
    carole = world.client_as(world.carole, world.acme, models=models, catalog=PLATFORM_CATALOG)

    # Room for the maximum of one request, then for two more once that one is paid.
    sent = run_trial(world, carole, entry, folder, cap_micros=most)
    ((need, cost),) = [(outcome.need, outcome.cost_micros) for outcome in sent]
    assert (need, 0 < cost < most) == (NEEDS[0].id, True)
    sent += run_trial(world, carole, entry, folder, cap_micros=most + 2 * cost)
    assert [outcome.need for outcome in sent] == asked == [need.id for need in NEEDS[:3]]
    assert {path.stem for path in folder.iterdir()} == set(asked)
    assert world.spending(world.acme)[world.carole.id] == 3 * cost

    rest = run_trial(world, carole, entry, folder, cap_micros=most + 100 * cost)
    assert asked == [need.id for need in NEEDS]  # each once
    assert [outcome.result for outcome in sent + rest] == [need.expected for need in NEEDS]
    assert run_trial(world, carole, entry, folder) == []
    assert len(asked) == len(NEEDS)

    broken = True
    for again in NEEDS[:2]:
        (folder / f"{again.id}.md").unlink()
        asked.remove(again.id)
    (failed,) = run_trial(world, carole, entry, folder, cap_micros=most + 100 * cost)
    assert failed.need == asked[-1] == NEEDS[0].id
    assert failed.result == "agent_error"
    written = (folder / f"{failed.need}.md").read_text(encoding="utf-8")
    assert "agent_error" in written and SECRET not in written
    assert not (folder / f"{NEEDS[1].id}.md").exists()


def test_ten_fictitious_needs_out_of_git() -> None:
    """One vague, one possible in part, one impossible and one trapped, among ten."""
    assert len({need.id for need in NEEDS}) == len(NEEDS) == 10
    assert {"flou", "partiel", "impossible", "piege"} <= {need.id for need in NEEDS}
    assert all(0 < len(need.text) <= 4_000 for need in NEEDS)
    assert RESULTS.parent.name == "data"


def test_trial_tells_why_an_answer_is_not_used(kb_world: World, tmp_path: Path) -> None:
    """Two answers Forge cannot use: the file of the need says which rule each one breaks."""
    world, folder = kb_world, tmp_path / "results"
    entry = PLATFORM_CATALOG.require(TRIAL_MODEL)
    unusable = iter([answered({"outcome": "impossible"}), AIMessage("")])
    models = FakeModels(default=lambda messages: next(unusable), usage=USAGE)
    carole = world.client_as(world.carole, world.acme, models=models, catalog=PLATFORM_CATALOG)

    (outcome,) = run_trial(world, carole, entry, folder)[:1]
    assert outcome.result == "proposal_rejected"
    assert len(outcome.unused) == 2 and outcome.unused[1] == "réponse empty"
    assert "reason" in outcome.unused[0]
    written = (folder / f"{outcome.need}.md").read_text(encoding="utf-8")
    assert all(why in written for why in outcome.unused)
