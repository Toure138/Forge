"""A Mission whose result is a presentation (spec 036, T016 and T017; plan P7; FR-4, FR-7)."""

from typing import Any

from app.agents.mission import prompts
from app.agents.mission.prompts import SLIDES_RULE
from tests.agents.bench import Bench
from tests.agents.missions import approved, executing, run, task, writer, writings
from tests.agents.test_mission_plan import judged
from tests.agents.test_mission_revision import THREE_WRITINGS, Worker, look_for, more, plan_of
from tests.fakes.models import FakeModels


def test_the_plan_says_that_it_is_a_presentation() -> None:
    """Only when the model said so; the plan that a person corrects says it again to the model."""
    three = [task("t1", "search"), task("t2", "read", "t1"), task("t3", "write", "t2")]
    plans = {given: judged(three, slides=given).plan for given in (True, False, None)}
    assert {given: plan.slides for given, plan in plans.items()} == {
        True: True,
        False: False,
        None: False,
    }
    shown = {
        given: "slides: true" in str(prompts.prepare_messages("x", [], previous=plan)[1].content)
        for given, plan in plans.items()
    }
    assert shown == {True: True, False: False, None: False}


async def test_only_the_text_that_gives_the_result_is_written_as_slides(bench: Bench) -> None:
    world = bench.world
    world.indexed_document(world.contrats, ["Préavis de trois mois"])

    async def told(**plan: Any) -> list[bool]:
        models = FakeModels(default=writer)
        await run(
            models, executing(bench, approved(*THREE_WRITINGS, bases=[world.contrats], **plan))
        )
        return [SLIDES_RULE in text for text in writings(models)]

    assert await told(slides=True) == [False, True]
    assert await told() == [False, False]


async def test_a_revision_still_writes_slides(bench: Bench) -> None:
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Contrat.pdf")
    world.indexed_document(world.contrats, ["zeppelin : pénalité de 5 %"], name="Annexe.pdf")
    plan = plan_of(bench, slides=True)
    models = FakeModels(
        default=Worker(lambda _: more(look_for("zeppelin"), task("n2", "write", "t2", "n1")))
    )
    done, _ = await run(models, executing(bench, plan))
    assert len(done.revisions) == 1
    assert [SLIDES_RULE in text for text in writings(models)] == [True, True]
