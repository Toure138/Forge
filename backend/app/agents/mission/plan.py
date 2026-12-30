"""What the model proposes for a request, and its check (spec 033, plan P2; FR-6 to FR-10).

`PrepareMission` is a tool that is only described to the model: flat, because a provider cannot
describe closed classes. It decides nothing. `checked` gives the plan with the rules of Forge, or
what is wrong, in words of a closed list: the whole answer is then refused, no part of it is kept.

The texts below, descriptions included, are read by the model.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, cast, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, create_model

from app.agents.capabilities.registry import CAPABILITIES, WEB, WEB_READ, WEB_SEARCH, Declaration
from app.schemas.missions import (
    MAX_INSTRUCTIONS,
    MAX_ITEMS,
    MAX_QUESTIONS,
    MAX_SENTENCE,
    MAX_SENTENCES,
    MAX_TASK_NAME,
    MAX_TASKS,
    MIN_TASKS,
    ExpectedItem,
    ItemForm,
    Language,
    MissionCapability,
    MissionPlan,
    MissionProblem,
    MissionTask,
    RecentDays,
    Understanding,
)
from app.schemas.workflows import MAX_SEARCH_TEXT_LENGTH, MAX_WORKFLOW_DOCUMENTS
from app.web.engine import MAX_WORDS
from app.web.session import MAX_PAGES

RESULT: Final = "write"  # the capability that gives the result of a Mission
PAGES: Final = 5  # of a « Lire une page » that says nothing else

Outcome = Literal["plan", "questions", "simple", "impossible"]


class _Flat(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ProposedTask(_Flat):
    """One task. Fill only the settings of its capability."""

    id: str = Field(description="A short id, unique in the plan, for example t1.")
    name: str = Field(
        description=f"What the task does, in a few words, {MAX_TASK_NAME} characters at most."
    )
    capability: str = Field(
        description="search, read, table, calculate or write. There is no other one."
    )
    instructions: str = Field(
        description="search: only the words to look for, 300 characters at most. read: what to "
        "note in each document. table: the files and the sheets to open. calculate: what to "
        f"calculate. write: what to write. {MAX_INSTRUCTIONS} characters at most."
    )
    expected: str = Field(
        description=f"What the task must give, in one sentence, {MAX_SENTENCE} characters at most."
    )
    after: list[str] | None = Field(
        default=None, description="The ids of the tasks whose results this one receives."
    )
    knowledge_bases: list[str] | None = Field(
        default=None,
        description="search only: the numbers of the knowledge bases to search, for example b1. "
        "Empty: all of them.",
    )
    max_documents: int | None = Field(
        default=None,
        description=f"search only: how many documents at most. {MAX_WORKFLOW_DOCUMENTS} for the "
        "whole plan.",
    )
    recent_days: int | None = Field(
        default=None,
        description="search only: 7, 30 or 90 to take the documents added lately instead of "
        "searching for words.",
    )


class WebTask(ProposedTask):
    """One task. Fill only the settings of its capability."""

    capability: str = Field(
        description="search, read, table, calculate, write, web_search or web_read. There is no "
        "other one."
    )
    instructions: str = Field(
        description="search: only the words to look for, 300 characters at most. web_search: the "
        f"exact words sent to the search engine, on one line, {MAX_WORDS} characters at most. "
        "web_read: what to look for in the pages. read: what to note in each document or page. "
        "table: the files and the sheets to open. calculate: what to calculate. write: what to "
        f"write. {MAX_INSTRUCTIONS} characters at most."
    )
    max_documents: int | None = Field(
        default=None,
        description="search: how many documents at most. web_read: how many pages at most, "
        f"{PAGES} if empty. {MAX_WORKFLOW_DOCUMENTS} documents and pages for the whole plan, "
        f"{MAX_PAGES} pages at most.",
    )
    addresses: list[str] | None = Field(
        default=None,
        description="web_read only: the numbers of the addresses written by the person, for "
        "example a1, to read them instead of pages found by a web_search.",
    )


class ProposedItem(_Flat):
    """One thing that the result must hold."""

    text: str = Field(description=f"In a few words, {MAX_SENTENCE} characters at most.")
    form: str | None = Field(default=None, description="text, table or list.")


class PrepareMission(_Flat):
    """Say what you understood of the request, then give one of the four outcomes."""

    outcome: Outcome
    goal: str = Field(description="What the person wants, in one sentence.")
    deliverable: str = Field(description="What they will receive, in one sentence.")
    constraints: list[str] | None = Field(
        default=None, description="What the request imposes: 0 to 5 short sentences."
    )
    assumptions: list[str] | None = Field(
        default=None, description="What you assume without being told: 0 to 5 short sentences."
    )
    missing: list[str] | None = Field(
        default=None, description="What the request does not say: 0 to 5 short sentences."
    )
    questions: list[str] | None = Field(
        default=None, description="questions only, required: 1 to 3 questions for the person."
    )
    tasks: list[ProposedTask] | None = Field(
        default=None, description=f"plan only, required: {MIN_TASKS} to {MAX_TASKS} tasks."
    )
    expected_items: list[ProposedItem] | None = Field(
        default=None,
        description=f"plan only, required: 1 to {MAX_ITEMS} things that the result must hold.",
    )
    language: str | None = Field(
        default=None,
        description="plan only: the language of the result, fr, en, es, de, it or pt; empty for "
        "another one.",
    )
    slides: bool | None = Field(
        default=None,
        description="plan only: true when the person wants a presentation or slides.",
    )
    not_possible: list[str] | None = Field(
        default=None,
        description="plan and impossible: what the request asks for that Forge cannot do yet, 0 "
        "to 5 short sentences; at least one for impossible.",
    )


# What the model is given when the plan may use the web (spec 037): the same tool, by its name.
PrepareWebMission: Final = create_model(
    "PrepareMission",
    __base__=PrepareMission,
    __doc__=PrepareMission.__doc__,
    tasks=(
        list[WebTask] | None,
        Field(default=None, description=PrepareMission.model_fields["tasks"].description),
    ),
)


@dataclass(frozen=True)
class Prepared:
    outcome: Outcome
    plan: MissionPlan


Problems = tuple[MissionProblem, ...]


def checked(
    answer: PrepareMission,
    bases: Sequence[UUID],
    *,
    may_ask: bool,
    web: bool = False,
    addresses: Sequence[str] = (),
) -> Prepared | Problems:
    """The outcome with its plan, or everything that is wrong with it. `bases`: those that the
    person chose, shown to the model as `b1`, `b2`… `may_ask`: no question was asked before.
    `web`: it may be used, and `addresses` are those that the person wrote, shown as `a1`, `a2`…"""
    understanding = _understanding(answer)
    questions = _sentences(answer.questions, MAX_QUESTIONS)
    not_possible = _sentences(answer.not_possible, MAX_SENTENCES)
    if understanding is None:
        return ("empty_text",)
    if answer.outcome == "questions":
        if not may_ask:
            return ("already_asked",)
        if not questions:
            return ("empty_text",)
        return Prepared("questions", MissionPlan(understanding=understanding, questions=questions))
    if answer.outcome == "simple":
        return Prepared("simple", MissionPlan(understanding=understanding))
    if answer.outcome == "impossible":
        if not not_possible:
            return ("empty_text",)
        return Prepared(
            "impossible", MissionPlan(understanding=understanding, not_possible=not_possible)
        )
    room = Room(capabilities=tuple(CAPABILITIES), addresses=addresses) if web else Room()
    tasks = tasks_of(answer.tasks or [], bases, room)
    items = _items(answer.expected_items or [])
    if not isinstance(tasks, list):
        return tasks if items else (*tasks, "wrong_items")
    if not items:
        return ("wrong_items",)
    language = (answer.language or "").strip().lower()
    return Prepared(
        "plan",
        MissionPlan(
            understanding=understanding,
            tasks=tuple(tasks),
            not_possible=not_possible,
            expected_items=items,
            language=cast(Language, language) if language in get_args(Language) else None,
            slides=bool(answer.slides),
        ),
    )


def _items(proposed: Sequence[ProposedItem]) -> tuple[ExpectedItem, ...] | None:
    """None: too few or too many. A form that nobody knows is that of a text."""
    items = []
    for item in proposed:
        text, form = _one_line(item.text, MAX_SENTENCE), (item.form or "").strip().lower()
        if text:
            known = cast(ItemForm, form) if form in get_args(ItemForm) else "text"
            items.append(ExpectedItem(text=text, form=known))
    return tuple(items) if 1 <= len(items) <= MAX_ITEMS else None


@dataclass(frozen=True)
class Room:
    """What proposed tasks have room for: by default, that of a new plan. While it runs
    (`revision`), `given` holds the capability of each finished task by its id and its position,
    `first` the position of the first new task. The web is offered or not (spec 037): `addresses`
    are those of the person, `pages` how many may be read."""

    fewest: int = MIN_TASKS
    most: int = MAX_TASKS
    documents: int = MAX_WORKFLOW_DOCUMENTS
    pages: int = MAX_PAGES
    capabilities: Collection[str] = tuple(name for name in CAPABILITIES if name not in WEB)
    addresses: Sequence[str] = ()
    given: Mapping[str, tuple[str, int]] = field(default_factory=dict)
    first: int = 0


def tasks_of(
    proposed: Sequence[ProposedTask], bases: Sequence[UUID], room: Room
) -> list[MissionTask] | Problems:
    """The tasks as they will run, or everything that is wrong with them."""
    if not room.fewest <= len(proposed) <= room.most:
        return ("too_few_tasks" if len(proposed) < room.fewest else "too_many_tasks",)
    by_id = {task.id.strip(): task for task in proposed}
    if len(by_id) != len(proposed) or not by_id.keys().isdisjoint(room.given):
        return ("duplicate_task",)
    found: list[MissionProblem] = []
    if any(task.capability not in room.capabilities for task in proposed):
        found.append("unknown_capability")
    after = {i: list(dict.fromkeys(n.strip() for n in t.after or [])) for i, t in by_id.items()}
    known = {name: CAPABILITIES[c] for name, (c, _) in room.given.items()}
    if any(name not in by_id and name not in known for waited in after.values() for name in waited):
        found.append("unknown_dependency")
    if found:  # the rest would be about a graph that does not hold
        return tuple(found)
    order = _in_order({i: [n for n in waited if n in by_id] for i, waited in after.items()})
    if order is None:
        return ("cycle",)

    declared = known | {name: CAPABILITIES[task.capability] for name, task in by_id.items()}
    if any(not _receives(declared[i], [declared[n] for n in after[i]]) for i in order):
        found.append("wrong_input")
    written = {f"a{n + 1}": address for n, address in enumerate(room.addresses)}
    named = {name: _addresses(task) for name, task in by_id.items()}
    if any(number not in written for numbers in named.values() for number in numbers):
        found.append("unknown_address")
    reads = [name for name in order if by_id[name].capability == WEB_READ.name]
    if any(not named[name] and not after[name] for name in reads):
        found.append("wrong_input")  # it needs links, or addresses
    awaited = {name for waited in after.values() for name in waited}
    ends = [by_id[name].capability for name in order if name not in awaited]
    if RESULT not in ends:
        found.append("no_result")
    if ends.count(RESULT) > 1:
        found.append("several_results")
    if any(capability != RESULT for capability in ends):
        found.append("useless_task")

    numbers = {f"b{n + 1}": base for n, base in enumerate(bases)}
    searches = [name for name in order if by_id[name].capability == "search"]
    if any(b.strip() not in numbers for i in searches for b in by_id[i].knowledge_bases or []):
        found.append("unknown_knowledge_base")
    if searches and not bases:
        found.append("unknown_knowledge_base")
    pages = {
        i: by_id[i].max_documents or len(named[i]) or min(PAGES, room.pages // len(reads))
        for i in reads
    }
    left = room.documents - sum(pages.values())
    share = left // max(1, len(searches))
    most = pages | {i: by_id[i].max_documents or share for i in searches}
    if (
        sum(most.values()) > room.documents
        or sum(pages.values()) > room.pages
        or any(n < 1 for n in most.values())
    ):
        found.append("too_many_documents")
    if any(by_id[i].recent_days not in (None, 0, *get_args(RecentDays)) for i in searches):
        found.append("wrong_input")
    texts = {
        name: (
            _one_line(task.name, MAX_TASK_NAME),
            # Of a search: the words themselves, short enough to be one.
            _one_line(task.instructions, MAX_SEARCH_TEXT_LENGTH)
            if task.capability in ("search", WEB_SEARCH.name)
            else _cleaned(task.instructions, MAX_INSTRUCTIONS),
            _one_line(task.expected, MAX_SENTENCE),
        )
        for name, task in by_id.items()
    }
    if any(not text for three in texts.values() for text in three):
        found.append("empty_text")
    if found:
        return tuple(dict.fromkeys(found))

    place = {name: n for name, (_, n) in room.given.items()}
    place |= {name: room.first + n for n, name in enumerate(order)}
    tasks = []
    for name in order:
        task, (title, instructions, expected) = by_id[name], texts[name]
        settings: dict[str, Any] = {}
        if name in pages:
            settings = {
                "max_documents": pages[name],
                "addresses": tuple(written[number] for number in named[name]),
            }
        elif name in most:
            chosen = [numbers[b.strip()] for b in task.knowledge_bases or []]
            settings = {
                "knowledge_base_ids": tuple(dict.fromkeys(chosen or bases)),
                "max_documents": most[name],
                "recent_days": task.recent_days or None,
            }
        tasks.append(
            MissionTask(
                name=title,
                capability=cast(MissionCapability, task.capability),
                instructions=instructions,
                expected=expected,
                after=tuple(sorted(place[waited] for waited in after[name])),
                **settings,
            )
        )
    return tasks


def _addresses(task: ProposedTask) -> list[str]:
    """The numbers of the addresses of a « Lire une page »; another capability has none."""
    given = task.addresses if isinstance(task, WebTask) else None
    if task.capability != WEB_READ.name or not given:
        return []
    return list(dict.fromkeys(number.strip().lower() for number in given))


def _in_order(after: Mapping[str, Sequence[str]]) -> list[str] | None:
    """The tasks, each one after those it waits for, otherwise as proposed; None: a cycle."""
    order: list[str] = []
    while len(order) < len(after):
        ready = next(
            (i for i, waited in after.items() if i not in order and set(waited) <= set(order)), None
        )
        if ready is None:
            return None
        order.append(ready)
    return order


def _receives(task: Declaration[Any], given: Sequence[Declaration[Any]]) -> bool:
    kinds = {one.gives for one in given}
    return kinds <= task.accepts and (not task.needs or bool(kinds & task.needs))


def _understanding(answer: PrepareMission) -> Understanding | None:
    goal = _one_line(answer.goal, MAX_SENTENCE)
    deliverable = _one_line(answer.deliverable, MAX_SENTENCE)
    if not goal or not deliverable:
        return None
    return Understanding(
        goal=goal,
        deliverable=deliverable,
        constraints=_sentences(answer.constraints, MAX_SENTENCES),
        assumptions=_sentences(answer.assumptions, MAX_SENTENCES),
        missing=_sentences(answer.missing, MAX_SENTENCES),
    )


def _sentences(given: Sequence[str] | None, most: int) -> tuple[str, ...]:
    shown = (_one_line(text, MAX_SENTENCE) for text in given or [])
    return tuple([text for text in shown if text][:most])


def _cleaned(text: str, most: int) -> str:
    """`text` as it can be stored and shown: neither control nor direction characters. What is
    shown is what runs: cut here, before the person sees it."""
    kept = "".join(c if c.isprintable() or c == "\n" else " " for c in text)
    return kept.strip()[:most].strip()


def _one_line(text: str, most: int) -> str:
    return _cleaned(" ".join(text.split()), most)
