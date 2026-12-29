"""What the tests of a Mission share (spec 033): an answer of the model that prepares, a plan as it
is approved, and a run on the bench."""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks.limits import ApprovedRun, Limits, Meter
from app.agents.mission import graph as mission
from app.agents.mission import prompts
from app.agents.mission.context import Done, Executing
from app.agents.mission.cost import maximum_micros
from app.core.authz import OrganizationPermission
from app.schemas.missions import MissionPlan, MissionProgress, MissionTask, Understanding
from tests.agents.bench import GEMINI, PASSAGE_ID, Bench, model_of, noted, permitted, sent
from tests.conftest import settings_for_tests
from tests.factories import KnowledgeBase
from tests.fakes.models import FakeModels

SUMMARY: dict[str, Any] = {"goal": "Trouver le risque", "deliverable": "Un résumé"}
UNDERSTOOD = Understanding(goal="Trouver le risque", deliverable="Un résumé")


def task(id: str, capability: str, *after: str, **more: Any) -> dict[str, Any]:
    """A task as the model writes it."""
    return {
        "id": id,
        "name": f"Tâche {id}",
        "capability": capability,
        "instructions": f"consigne {id}",
        "expected": f"rendu {id}",
        "after": list(after),
    } | more


# Search, read, write: the smallest useful plan.
THREE = [task("t1", "search"), task("t2", "read", "t1"), task("t3", "write", "t2")]


def answer(outcome: str = "plan", **more: Any) -> dict[str, Any]:
    return {"outcome": outcome, **SUMMARY, **more}


def prepared(arguments: Mapping[str, Any]) -> AIMessage:
    call = {"name": "PrepareMission", "args": dict(arguments), "id": "p1", "type": "tool_call"}
    return AIMessage("", tool_calls=[call])


def approved(*tasks: tuple[str, Sequence[int]], bases: Sequence[KnowledgeBase] = ()) -> MissionPlan:
    """A plan of tasks given as (capability, what it waits for); each named by its position."""
    return MissionPlan(
        understanding=UNDERSTOOD,
        tasks=tuple(
            MissionTask(
                name=f"T{n}",
                capability=capability,  # type: ignore[arg-type]
                instructions=f"consigne-{n} préavis",
                expected=f"rendu-{n}",
                after=tuple(after),
                knowledge_base_ids=tuple(b.id for b in bases) if capability == "search" else (),
                max_documents=5 if capability == "search" else None,
            )
            for n, (capability, after) in enumerate(tasks)
        ),
    )


def writer(messages: list[BaseMessage]) -> str:
    """Notes, or a text that names its task and cites everything it was given."""
    if messages[0].content == prompts.READ_PROMPT:
        return noted(messages)
    text = str(messages[1].content)
    material, _, asked = text.partition("<request>")
    name = asked.split('<task name="')[1].split('"')[0]
    ids = dict.fromkeys([*PASSAGE_ID.findall(material), *_cited(material)])
    return f"Texte de {name}. " + " ".join(f"Trois mois [{found}]" for found in ids)


def _cited(text: str) -> list[str]:
    return [part[:8] for part in text.split("[")[1:] if part[8:9] == "]"]


def meter_of(bench: Bench, plan: MissionPlan, **given: Any) -> Meter:
    """The meter of a run: its maximum is the one that was announced."""
    limits = Limits.from_settings(settings_for_tests())
    run = given.pop("run", ApprovedRun(bench.world.now, permitted))
    return bench.meter(run, **{"cost_micros": maximum_micros(GEMINI, plan.tasks, limits), **given})


def executing(
    bench: Bench, plan: MissionPlan, *bases: KnowledgeBase, meter: Meter | None = None, **more: Any
) -> Executing:
    world = bench.world
    chosen = bases or (world.contrats,)
    by_id = {base.id: base for base in chosen}

    def open_access(ids: Sequence[UUID] | None) -> Any:
        return bench.access(*(chosen if ids is None else [by_id[i] for i in ids]))

    async def levels() -> dict[UUID, str]:
        return {base.id: "standard" for base in chosen}

    async def allowed(_: OrganizationPermission) -> bool:
        return True

    given: dict[str, Any] = {"levels": levels, "allowed": allowed, "open_access": open_access}
    return Executing(
        meter=meter or meter_of(bench, plan),
        plan=plan,
        request="Compare nos contrats",
        now=world.now,
        **(given | more),
    )


async def run(
    models: FakeModels, context: Executing, **built: Any
) -> tuple[Done, list[dict[str, Any]]]:
    """The end of a Mission, and what it announced, as the route reads them."""
    steps: list[dict[str, Any]] = []
    output: dict[str, Any] = {}
    graph = mission.build(model_of(models), **built)
    async for mode, chunk in graph.astream(
        {},
        context=context,
        stream_mode=["custom", "values"],
        output_keys=list(mission.OUTPUT_KEYS),
    ):
        if mode == "custom":
            steps.append(MissionProgress.model_validate(chunk["data"]).model_dump())
        else:
            assert set(chunk) <= set(mission.OUTPUT_KEYS)  # nothing else of the state comes out
            output = chunk
    return output["done"], steps


def writings(models: FakeModels) -> list[str]:
    """The user message of each writing, in order."""
    return [sent(m) for m in models.received if m[0].content == prompts.WRITE_PROMPT]
