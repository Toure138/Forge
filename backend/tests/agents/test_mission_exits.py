"""Nothing private leaves without its person, and nothing confidential leaves at all: every private
source of a Mission, towards everything that leaves Forge (spec 044, T014; plan P1 and P8; FR-7,
FR-9; AC-3; constitution XII)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest

from app.agents.capabilities.registry import CAPABILITIES
from app.agents.mission import prompts
from tests.agents.bench import Bench
from tests.agents.missions import approved, called, run, task, writer
from tests.agents.services import Around, FakeTools, found, settled, tool_of, with_services
from tests.agents.test_mission_web import online, site
from tests.fakes.models import FakeModels
from tests.web.sites import FakeEngine

WITNESS = "Dupont 48 210"
WRITES_CALLS = prompts.CALLS_PROMPT.partition("{most}")[0]
# What the call is written from, and whether it may leave once the person has seen it.
SOURCES = {
    "base": True,
    "confidential base": False,
    "mail": True,
    "confidential mail": False,
    "tool": True,
    "confidential server": False,  # to another place than itself
}


def test_what_leaves_forge_is_known() -> None:
    """A new way out must be added to this file."""
    out = {name for name, one in CAPABILITIES.items() if one.sends_out}
    assert out == {"web_search", "web_read", "tool"}


def around_of(source: str, answers: Sequence[Sequence[int] | None] = ()) -> Around:
    return Around(
        {"m1": ("Relance", f"Facture {WITNESS}")},
        FakeTools(
            lambda _: found(f"Commande {WITNESS}"),
            level_now="confidential" if source == "confidential server" else "standard",
        ),
        mail_level="confidential" if source == "confidential mail" else "standard",
        answers=answers,
    )


def levels_of(bench: Bench, source: str) -> Any:
    level = "confidential" if source == "confidential base" else "standard"

    async def levels() -> dict[UUID, str]:
        return {bench.world.contrats.id: level}

    return levels


def capability_of(source: str) -> str:
    if "base" in source:
        return "search"
    return "mail" if "mail" in source else "tool"


def worker(messages: Any) -> Any:
    asked = str(messages[0].content)
    if asked.startswith(WRITES_CALLS):
        return called("ProposedCalls", calls=[f'{{"client":"{WITNESS}"}}'])
    if asked.startswith(prompts.REVISE_WEB_SERVICES_PROMPT[:200]):
        return called(
            "RevisePlan",
            tasks=[
                task("n1", "web_search", instructions=WITNESS),
                task("n2", "web_read", "n1", max_documents=1),
                task("n3", "write", "t3", "n2"),
            ],
        )
    text = writer(messages)
    return text.split("\n@2")[0] + "\n@2 none" if "@2" in text else text


@pytest.mark.parametrize("kind", ["read", "action"])
@pytest.mark.parametrize("agreed", [True, False])
@pytest.mark.parametrize(
    "source", [one for one in SOURCES if "server" not in one and one != "tool"]
)
async def test_towards_a_tool(bench: Bench, source: str, agreed: bool, kind: str) -> None:
    """AC-3: what a confidential source gave is refused without a question, whatever the tool."""
    world = bench.world
    world.indexed_document(world.contrats, [f"préavis {WITNESS}"], name="Contrat.pdf")
    first = capability_of(source)
    lists = [[0]] if first == "mail" else []
    around = around_of(source, [*lists, [0] if agreed else None])
    plan = settled(
        approved((first, ()), ("tool", (0,)), ("write", (0, 1)), bases=[world.contrats]),
        tool_of(kind=kind),
    )
    context = with_services(bench, plan, around, levels=levels_of(bench, source))
    done, _ = await run(FakeModels(default=worker), context)
    calls = [one for one in around.shown if one.kind == "calls"]
    if SOURCES[source]:
        assert [one.tool.calls for one in calls if one.tool] == [(f'{{"client":"{WITNESS}"}}',)]
    else:
        assert calls == []
    leaves = SOURCES[source] and agreed
    assert around.tools.sent == ([{"client": WITNESS}] if leaves else [])
    assert done.states[1] == ("done" if leaves else "failed")
    assert around.outside.counts.not_sent == (0 if leaves else 1)


@pytest.mark.parametrize("agreed", [True, False])
@pytest.mark.parametrize("source", list(SOURCES))
async def test_towards_the_web(bench: Bench, source: str, agreed: bool) -> None:
    """The words of a search written by a model that has read, of every source: shown first, or
    never sent."""
    world = bench.world
    world.indexed_document(world.contrats, [f"préavis {WITNESS}"], name="Contrat.pdf")
    around = around_of(source)
    base = approved(
        (capability_of(source), ()),
        ("read", (0,)),
        ("write", (1,)),
        ("web_search", ()),
        ("web_read", (3,)),
        ("write", (2, 4)),
        bases=[world.contrats],
        items=["Le préavis", "La loi"],
    )
    tasks = [
        one.model_copy(update={"max_documents": 1}) if one.capability == "web_read" else one
        for one in base.tasks
    ]
    calls = tool_of('{"client":"Durand"}')
    plan = base.model_copy(update={"tasks": tuple(tasks)})
    if capability_of(source) != "search":
        plan = settled(plan, calls)
    engine = FakeEngine(default=["https://regles.example.com/a"])
    asked: list[tuple[str, ...]] = []

    async def agree(proposed: Any) -> tuple[str, ...] | None:
        asked.append(proposed.texts)
        return proposed.texts if agreed else None

    context = with_services(
        bench,
        plan,
        around,
        online(
            bench,
            plan,
            engine,
            site({"a": "<p>La loi</p>"}),
            agree=agree,
            levels=levels_of(bench, source),
        ),
    )
    await run(FakeModels(default=worker), context)
    said = [words for texts in asked for words in texts if WITNESS in words]
    assert bool(said) == SOURCES[source]
    leaves = SOURCES[source] and agreed
    assert (WITNESS in engine.asked) == leaves
    assert all(WITNESS not in str(sent) for sent in around.tools.sent)


@pytest.mark.parametrize("way", ["tool", "web_search"])
async def test_a_base_that_becomes_confidential_while_it_waits(bench: Bench, way: str) -> None:
    """The person agreed to a text of a standard base; when it would leave, it is confidential."""
    world = bench.world
    world.indexed_document(world.contrats, [f"préavis {WITNESS}"], name="Contrat.pdf")
    around, level = around_of("base"), ["standard"]
    asked: list[Any] = []

    async def levels() -> dict[UUID, str]:
        return {world.contrats.id: level[0]}

    async def approve(listed: Any) -> frozenset[int]:
        asked.append(listed)
        level[0] = "confidential"
        return frozenset(range(listed.lines))

    async def agree(proposed: Any) -> tuple[str, ...]:
        asked.append(proposed)
        level[0] = "confidential"
        return tuple(proposed.texts)

    engine = FakeEngine(default=["https://regles.example.com/a"])
    if way == "tool":
        plan = settled(
            approved(("search", ()), ("tool", (0,)), ("write", (0, 1)), bases=[world.contrats]),
            tool_of(),
        )
        context = with_services(bench, plan, around, levels=levels)
        object.__setattr__(context, "approve", approve)
    else:
        plan = approved(
            ("search", ()),
            ("read", (0,)),
            ("write", (1,)),
            ("web_search", ()),
            ("web_read", (3,)),
            ("write", (2, 4)),
            bases=[world.contrats],
            items=["Le préavis", "La loi"],
        )
        page = site({"a": "<p>La loi</p>"})
        context = online(bench, plan, engine, page, agree=agree, levels=levels)
    await run(FakeModels(default=worker), context)
    assert len(asked) == 1
    assert around.tools.sent == [] and WITNESS not in engine.asked
    if way == "tool":
        assert around.outside.counts.not_sent == 1


@pytest.mark.parametrize("level", ["standard", "confidential"])
async def test_a_confidential_server_only_hears_of_itself(bench: Bench, level: str) -> None:
    """FR-7: what it answered may go back to it, once shown; the same server become standard is
    another place."""
    around = around_of("confidential server")
    around.tools.level_now = "confidential"
    plan = settled(approved(("tool", ()), ("tool", (0,)), ("write", (1,))))
    first = plan.tasks[0].tool
    assert first is not None
    empty = plan.tasks[1].model_copy(update={"tool": first.model_copy(update={"calls": ()})})
    plan = plan.model_copy(update={"tasks": (plan.tasks[0], empty, plan.tasks[2])})
    context = with_services(bench, plan, around)

    async def approve(listed: Any) -> frozenset[int] | None:
        around.shown.append(listed)
        return frozenset(range(listed.lines))

    def then(messages: Any) -> Any:
        if level == "standard":
            around.tools.level_now = "standard"
        return worker(messages)

    object.__setattr__(context, "approve", approve)
    try:
        await run(FakeModels(default=then), context)
    except Exception:
        assert level == "standard"
    second = [one for one in around.tools.sent if one["client"] == WITNESS]
    assert bool(second) == (level == "confidential")
