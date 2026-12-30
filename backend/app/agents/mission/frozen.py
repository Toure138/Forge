"""A plan used again: checked like a new one, and what really ran of it (spec 039, plan P2 and P4;
FR-2, FR-5)."""

from collections.abc import Collection, Sequence

from app.agents.capabilities.registry import CAPABILITIES
from app.agents.mission.offered import OfferedTool
from app.agents.mission.plan import MIN_TASKS, RESULT, Problems, Room, ServiceTask, tasks_of
from app.schemas.missions import MissionPlan, MissionTask

ALL: Collection[str] = tuple(CAPABILITIES)


def checked_again(
    tasks: Sequence[MissionTask], capabilities: Collection[str] = ALL
) -> list[MissionTask] | Problems:
    """`tasks` as they will run, by the rules of a plan that a model just proposed, or everything
    that is wrong with them. `capabilities`: those that exist here now."""
    bases = list(dict.fromkeys(base for task in tasks for base in task.knowledge_base_ids))
    addresses = list(dict.fromkeys(one for task in tasks for one in task.addresses))
    tools = list(dict.fromkeys(OfferedTool.of(t.tool) for t in tasks if t.tool is not None))
    proposed = [
        ServiceTask(
            id=f"t{place}",
            name=task.name,
            capability=task.capability,
            instructions=task.instructions,
            expected=task.expected,
            after=[f"t{waited}" for waited in task.after],
            knowledge_bases=[f"b{bases.index(base) + 1}" for base in task.knowledge_base_ids],
            max_documents=task.max_documents,
            recent_days=task.recent_days,
            addresses=[f"a{addresses.index(one) + 1}" for one in task.addresses],
            words=task.words,
            period=task.period,
            tool=None if task.tool is None else f"x{tools.index(OfferedTool.of(task.tool)) + 1}",
            calls=None if task.tool is None else list(task.tool.calls),
        )
        for place, task in enumerate(tasks)
    ]
    return tasks_of(
        proposed, bases, Room(capabilities=capabilities, addresses=addresses, tools=tools)
    )


def executed(
    plan: MissionPlan, tasks: Sequence[MissionTask], done: Collection[int], place: int
) -> MissionPlan | None:
    """What gave the result of the task `place`: it and those it owes something to, without those
    that failed, the tasks of the revisions included. None when that is `plan` itself, or no plan
    that could be approved."""
    if tasks[place].capability != RESULT:
        return None
    kept, left = set[int](), [place]
    while left:
        n = left.pop()
        if n in done and n not in kept:
            kept.add(n)
            left += tasks[n].after
    if kept == set(range(len(plan.tasks))) or len(kept) < MIN_TASKS:
        return None
    order = sorted(kept)
    again = checked_again(
        [
            tasks[n].model_copy(
                update={"after": tuple(order.index(w) for w in tasks[n].after if w in kept)}
            )
            for n in order
        ]
    )
    return plan.model_copy(update={"tasks": tuple(again)}) if isinstance(again, list) else None
