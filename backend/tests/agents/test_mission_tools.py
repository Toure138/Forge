"""An external tool in a Mission (spec 044, T011 to T013; plan P8 and P10; FR-7, FR-9 to FR-13;
AC-3, AC-4, AC-7)."""

import json
from typing import Any

import pytest

from app.agents.mission import prompts
from app.calculation.process import InPlace
from app.schemas.missions import MissionPlan
from app.services.calculations import Calculations, NotCalculable
from app.services.outside import ServiceNotUsed
from tests.agents.bench import Bench, sent
from tests.agents.missions import approved, called, run, writer, writings
from tests.agents.services import (
    DESCRIPTION,
    Around,
    FakeTools,
    found,
    settled,
    silent,
    tool_of,
    with_services,
)
from tests.conftest import settings_for_tests
from tests.fakes.models import FakeModels

CALL = '{"client":"Durand"}'
ALONE = [("tool", ()), ("read", (0,)), ("write", (1,))]
FROM_DOCUMENTS = [("search", ()), ("tool", (0,)), ("read", (1,)), ("write", (2,))]
WRITES_CALLS = prompts.CALLS_PROMPT.partition("{most}")[0]


def one_tool(bench: Bench, *calls: str, kind: str = "read", tasks: Any = ALONE) -> MissionPlan:
    return settled(approved(*tasks, bases=[bench.world.contrats]), tool_of(*calls, kind=kind))


def calling(*answers: Any) -> tuple[FakeModels, list[str]]:
    """A model that writes these calls, one answer after the other; what it was asked."""
    given, asked = list(answers), list[str]()

    def reply(messages: Any) -> Any:
        if not str(messages[0].content).startswith(WRITES_CALLS):
            return writer(messages)
        asked.append(sent(messages))
        answer = given.pop(0)
        return answer if isinstance(answer, str) else called("ProposedCalls", calls=answer)

    return FakeModels(default=reply), asked


async def test_the_calls_of_the_plan_go_to_a_tool_that_reads(bench: Bench) -> None:
    """FR-7: the person approved them with the plan; no model writes them, and nothing is asked."""
    around, models = Around(), FakeModels(default=writer)
    done, _ = await run(models, with_services(bench, one_tool(bench, CALL), around))
    assert around.tools.sent == [{"client": "Durand"}] and around.shown == []
    assert [c.document_name for c in done.answer.citations] == ["Gestion · read_orders"]
    assert done.label == "private_standard"
    assert 'origin="tool" server="Gestion" read="2026-12-30' in writings(models)[0]


async def test_an_action_is_always_shown_first(bench: Bench) -> None:
    """AC-4: whole, call by call; only those that are kept are sent, once."""
    calls = [CALL, '{"client":"Martin"}']
    around = Around(answers=[[1]])
    context = with_services(bench, one_tool(bench, *calls, kind="action"), around)
    await run(FakeModels(default=writer), context)
    (listed,) = around.shown
    assert listed.tool is not None and listed.tool.calls == tuple(calls)
    assert around.tools.sent == [{"client": "Martin"}]
    assert (around.outside.counts.calls, around.outside.counts.not_sent) == (1, 1)

    refused = Around(answers=[None])
    context = with_services(bench, one_tool(bench, CALL, kind="action"), refused)
    with pytest.raises(ServiceNotUsed):
        await run(FakeModels(default=writer), context)
    assert refused.tools.sent == []


async def test_what_owes_something_to_a_document_is_shown_before_it_leaves(bench: Bench) -> None:
    """AC-3: written by the model from what the task receives, checked, shown as it would leave."""
    world = bench.world
    world.indexed_document(world.contrats, ["Client Durand, préavis"], name="Contrat.pdf")
    around = Around()
    models, asked = calling(['{ "year": 2026, "client": "Durand" }'])
    context = with_services(bench, one_tool(bench, tasks=FROM_DOCUMENTS), around)
    done, _ = await run(models, context)
    assert len(asked) == 1 and "Client Durand" in asked[0] and DESCRIPTION[:17] in asked[0]
    (listed,) = around.shown
    assert listed.tool is not None and listed.tool.calls == ('{"client":"Durand","year":2026}',)
    assert around.tools.sent == [{"client": "Durand", "year": 2026}]
    assert done.ending == "complete"


@pytest.mark.parametrize(
    "answers",
    [
        ['{"year": 1}'],
        ['{"client": "D", "secret": 1}'],
        ["Durand"],
        [CALL] * 1 + [f'{{"client":"{n}"}}' for n in range(9)],
        "aucun appel",
    ],
)
async def test_arguments_that_do_not_follow_the_schema_never_leave(
    bench: Bench, answers: Any
) -> None:
    """FR-7: asked again once, saying what is wrong, never with the answer that was."""
    world = bench.world
    world.indexed_document(world.contrats, ["Client Durand, préavis"], name="Contrat.pdf")
    around = Around()
    models, asked = calling(answers, answers)
    with pytest.raises(ServiceNotUsed):
        await run(models, with_services(bench, one_tool(bench, tasks=FROM_DOCUMENTS), around))
    assert len(asked) == 2 and len(asked[1]) > len(asked[0])
    assert around.tools.sent == [] and around.shown == []

    models, asked = calling(answers, [CALL])
    done, _ = await run(models, with_services(bench, one_tool(bench, tasks=FROM_DOCUMENTS), around))
    assert around.tools.sent == [{"client": "Durand"}] and done.ending == "complete"


async def test_a_document_lost_while_it_waits_holds_the_call_back(bench: Bench) -> None:
    """What the arguments were written from is still theirs when they leave."""
    world = bench.world
    world.indexed_document(world.contrats, ["Client Durand, préavis"], name="Contrat.pdf")
    around = Around()
    context = with_services(bench, one_tool(bench, tasks=FROM_DOCUMENTS), around)
    approve = around.approve

    async def then_loses(listed: Any) -> Any:
        world.execute(
            world.acme,
            "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
            world.contrats.id,
            world.carole.id,
        )
        return await approve(listed)

    object.__setattr__(context, "approve", then_loses)
    models, _ = calling([CALL])
    with pytest.raises(Exception, match=r".*"):
        await run(models, context)
    assert around.shown and around.tools.sent == []


async def test_a_server_that_fails_or_closes_leaves_the_rest(bench: Bench) -> None:
    """FR-10: one call without an answer is said in its place; no answer at all fails the task."""

    def answer(arguments: Any) -> Any:
        return silent(arguments) if arguments["client"] == "Durand" else found("Deux commandes")

    around, models = Around(tools=FakeTools(answer)), FakeModels(default=writer)
    plan = one_tool(bench, CALL, '{"client":"Martin"}')
    done, _ = await run(models, with_services(bench, plan, around))
    assert len(around.tools.sent) == 2 and done.states[0] == "done"
    assert "a peut-être eu un effet" in " ".join(sent(m) for m in models.received)
    for tools in (FakeTools(silent), FakeTools(closed=True)):
        with pytest.raises(ServiceNotUsed):
            await run(FakeModels(default=writer), with_services(bench, plan, Around(tools=tools)))
        assert len(tools.sent) == (0 if tools.closed else 2)  # never sent again


ROWS = [{"client": "Durand", "montant": 1200.5}, {"client": "Martin", "montant": 300}]


@pytest.mark.parametrize("whole", [True, False])
async def test_a_table_is_calculated_never_read(bench: Bench, whole: bool) -> None:
    """AC-7, FR-13: a list of rows is a table for Forge; a text that looks like one is a text."""
    text = json.dumps(ROWS) if whole else f"Voici : {json.dumps(ROWS)}"
    around = Around(tools=FakeTools(lambda _: found(text)))
    plan = one_tool(
        bench,
        CALL,
        tasks=[("tool", ()), ("table", (0,)), ("calculate", (1,)), ("write", (2,))],
    )
    total = {"measure": "sum", "column": "montant", "name": "total"}
    recipe = called(
        "Recipe", title="Total", operations=[{"op": "group", "by": [], "measures": [total]}]
    )

    def reply(messages: Any) -> Any:
        return recipe if messages[0].content == prompts.RECIPE_PROMPT else writer(messages)

    models = FakeModels(default=reply)
    calculations = Calculations(InPlace(), settings_for_tests())
    context = with_services(bench, plan, around, calculations=calculations)
    if whole:
        done, _ = await run(models, context)
        assert "500,5" in writings(models)[0]
        assert done.states[:3] == ("done",) * 3
    else:
        with pytest.raises(NotCalculable):
            await run(models, context)
