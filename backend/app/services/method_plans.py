"""The plan of a method (spec 039, plan P1, P4 and P6; FR-5, FR-6, FR-8). Pure: neither a database
nor a model.

`rewritten` puts the texts of its owner into a frozen plan; what they may not change has no way in.
`filled` puts the answers of a launch into it: an answer is a value, in quotes wherever a model
reads it as a sentence, and the tasks are those of the plan whatever it says.
"""

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from pydantic import ValidationError

from app.agents.capabilities.registry import PERSONAL, WEB_SEARCH
from app.agents.mission.frozen import checked_again
from app.agents.mission.plan import cleaned, one_line
from app.schemas.methods import (
    MAX_ADDRESSES_ANSWER,
    MAX_ANSWER,
    Method,
    MethodRefusal,
    MethodRule,
    MethodTexts,
    Variable,
    on_texts,
    texts_of,
    texts_of_calls,
)
from app.schemas.missions import (
    MAX_FULL_REQUEST,
    MAX_MISSION_MESSAGE,
    MAX_SENTENCE,
    MAX_TASK_NAME,
    ExpectedItem,
    MissionPlan,
    MissionTask,
    MissionTool,
    Understanding,
)
from app.schemas.workflows import MethodStep
from app.services.method_texts import fill, variables_in
from app.tool_servers.catalog import canonical_json
from app.web.addresses import written_by_a_person

ADDRESSES: Final = "pages"  # the name of the first variable of kind « addresses »
# The instructions of these are words to look for, and nothing else.
_WORDS: Final = ("search", WEB_SEARCH.name)


def frozen(plan: MissionPlan) -> tuple[MissionPlan, tuple[str, ...]]:
    """`plan` without what was only about its own request, and the names of the variables that take
    the place of the addresses written in it: one for each task that reads some."""
    tasks: list[MissionTask] = []
    names: list[str] = []
    for task in plan.tasks:
        if task.addresses:
            name = ADDRESSES if not names else f"{ADDRESSES} {len(names) + 1}"
            names.append(name)
            task = task.model_copy(update={"addresses": (f"{{{{{name}}}}}",)})
        tasks.append(task)
    understanding = Understanding(
        goal=plan.understanding.goal,
        deliverable=plan.understanding.deliverable,
        constraints=plan.understanding.constraints,
    )
    kept = plan.model_copy(
        update={"understanding": understanding, "tasks": tuple(tasks), "not_possible": ()}
    )
    return kept, tuple(names)


def _refused(rule: MethodRule) -> MethodRefusal:
    return MethodRefusal(rule=rule)


def on_call(call: str, change: Callable[[str], str]) -> str:
    """The arguments of a call, `change` applied to their texts."""
    return canonical_json(on_texts(json.loads(call), change))


def _same_calls(task: MissionTask, given: Sequence[str]) -> bool:
    """Whether `given` are the calls of `task`, but for their texts."""
    try:
        shapes = [on_call(call, lambda _: "") for call in given]
    except (ValueError, TypeError, RecursionError):
        return False
    return shapes == [on_call(call, lambda _: "") for call in calls_of(task)]


def with_calls(task: MissionTask, calls: Iterable[str]) -> MissionTool | None:
    return None if task.tool is None else task.tool.model_copy(update={"calls": tuple(calls)})


def calls_of(task: MissionTask) -> tuple[str, ...]:
    return () if task.tool is None else task.tool.calls


def _of_addresses(plan: MissionPlan) -> set[str]:
    return {name for task in plan.tasks for one in task.addresses for name in variables_in(one)}


def rewritten(
    plan: MissionPlan, texts: MethodTexts, *, confidential: bool
) -> Method | MethodRefusal:
    """`plan` with the texts, the bases and the questions of `texts`, checked like a new plan
    (FR-5)."""
    if len(texts.tasks) != len(plan.tasks) or any(
        bool(new.knowledge_base_ids) != (task.capability == "search")
        or (bool(new.words) and task.capability not in PERSONAL)
        or not _same_calls(task, new.calls)
        for task, new in zip(plan.tasks, texts.tasks, strict=True)
    ):
        return _refused("tasks_changed")
    tasks = checked_again(
        [
            task.model_copy(
                update={
                    "name": new.name,
                    "instructions": new.instructions,
                    "expected": new.expected,
                    "knowledge_base_ids": tuple(dict.fromkeys(new.knowledge_base_ids)),
                    "words": new.words or "" if task.capability in PERSONAL else task.words,
                    "tool": with_calls(task, (on_call(one, str) for one in new.calls)),
                }
            )
            for task, new in zip(plan.tasks, texts.tasks, strict=True)
        ]
    )
    if not isinstance(tasks, list):
        return MethodRefusal(rule="wrong_plan", problems=list(tasks))
    sentences = [one_line(t, MAX_SENTENCE) for t in (texts.goal, texts.deliverable)]
    constraints = [one_line(text, MAX_SENTENCE) for text in texts.constraints]
    items = [
        ExpectedItem(text=text, form=item.form)
        for item in texts.expected_items
        if (text := one_line(item.text, MAX_SENTENCE))
    ]
    if not all(sentences) or not items:
        return MethodRefusal(rule="wrong_plan", problems=["empty_text"])
    new_plan = plan.model_copy(
        update={
            "understanding": Understanding(
                goal=sentences[0],
                deliverable=sentences[1],
                constraints=tuple(text for text in constraints if text),
            ),
            "tasks": tuple(tasks),
            "expected_items": tuple(items),
        }
    )
    named = [one.name for one in texts.variables]
    addresses = _of_addresses(new_plan)
    written = [*texts_of(new_plan), *texts_of_calls(new_plan)]
    used = addresses | {name for text in written for name in variables_in(text)}
    if len({name.casefold() for name in named}) != len(named):
        return _refused("duplicate_variable")
    if used - set(named):
        return _refused("unknown_variable")
    if set(named) - used:
        return _refused("unused_variable")
    if any(written_by_a_person(text) for text in texts_of(new_plan)):
        return _refused("address_in_text")
    return Method(
        plan=new_plan,
        variables=tuple(
            Variable(
                name=one.name,
                question=cleaned(one.question, len(one.question)) or one.name,
                kind="addresses" if one.name in addresses else "text",
            )
            for one in texts.variables
        ),
        confidential=confidential,
    )


@dataclass(frozen=True)
class Filled:
    """What a launch gives: its plan, the message of its person, and what the models read."""

    plan: MissionPlan
    request: str
    full_request: str


class WrongAnswers(Exception):
    """An answer that is missing, too long, or is no address where one is asked for. Which one:
    its position."""

    def __init__(self, position: int) -> None:
        super().__init__("a wrong answer")
        self.position = position


class TooLong(Exception):
    """With these answers, a text is longer than a plan allows. It is never cut (plan, risks)."""


def filled(name: str, method: Method, answers: Sequence[str]) -> Filled:
    """The plan of one launch. Raises `WrongAnswers` or `TooLong`; the plan of a method that was
    checked stays right, whatever the answers."""
    values: dict[str, str] = {}
    pages: dict[str, tuple[str, ...]] = {}
    for position, variable in enumerate(method.variables):
        given = answers[position] if position < len(answers) else ""
        if variable.kind == "addresses":
            found = written_by_a_person(given)
            if not found or len(given) > MAX_ADDRESSES_ANSWER:
                raise WrongAnswers(position)
            pages[variable.name] = found
            values[variable.name] = " ".join(found)
        else:
            if len(given) > MAX_ANSWER:
                raise WrongAnswers(position)
            value = one_line(given.replace("«", " ").replace("»", " "), MAX_ANSWER)
            if not value:
                raise WrongAnswers(position)
            values[variable.name] = value
    if len(answers) > len(method.variables):
        raise WrongAnswers(len(method.variables))
    quoted = {key: f"« {value} »" for key, value in values.items()}

    def sentence(text: str) -> str:
        return fill(text, quoted)

    plan = method.plan
    try:
        understanding = Understanding(
            goal=sentence(plan.understanding.goal),
            deliverable=sentence(plan.understanding.deliverable),
            constraints=tuple(map(sentence, plan.understanding.constraints)),
        )
        tasks = [
            MissionTask.model_validate(
                task.model_dump()
                | {
                    "name": one_line(fill(task.name, values), MAX_TASK_NAME),
                    "instructions": fill(
                        task.instructions, values if task.capability in _WORDS else quoted
                    ),
                    "expected": sentence(task.expected),
                    "words": None if task.words is None else fill(task.words, values),
                    "tool": with_calls(
                        task,
                        (on_call(one, lambda t: fill(t, values)) for one in calls_of(task)),
                    ),
                    "addresses": tuple(
                        page
                        for one in task.addresses
                        for named in variables_in(one)
                        for page in pages.get(named, ())
                    )[: task.max_documents],
                }
            )
            for task in plan.tasks
        ]
        items = tuple(
            ExpectedItem(text=sentence(item.text), form=item.form) for item in plan.expected_items
        )
    except ValidationError:
        raise TooLong from None
    checked = checked_again(tasks)
    if not isinstance(checked, list) or [_texts(one) for one in checked] != [
        _texts(one) for one in tasks
    ]:  # the words of a search, or the calls, too long once filled
        raise TooLong
    asked = [
        f"{variable.question} {quoted[variable.name]}"
        if variable.kind == "text"
        else f"{variable.question} {values[variable.name]}"
        for variable in method.variables
    ]
    request = "\n".join([name, *asked])
    full = "\n".join(
        [
            understanding.goal,
            understanding.deliverable,
            *understanding.constraints,
            *asked,
        ]
    )
    if len(request) > MAX_MISSION_MESSAGE or len(full) > MAX_FULL_REQUEST:
        raise TooLong
    return Filled(
        plan.model_copy(
            update={
                "understanding": understanding,
                "tasks": tuple(checked),
                "expected_items": items,
            }
        ),
        request,
        full,
    )


def _texts(task: MissionTask) -> tuple[str, str, str, str | None]:
    return task.name, task.instructions, task.expected, task.words


def steps_of(plan: MissionPlan) -> list[MethodStep]:
    """The tasks as anyone sees them; a variable is shown by its name."""
    return [
        MethodStep(
            name=fill(task.name, {name: f"[{name}]" for name in variables_in(task.name)}),
            capability=task.capability,
        )
        for task in plan.tasks
    ]
