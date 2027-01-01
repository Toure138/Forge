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

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from app.agents.capabilities.registry import (
    CALENDAR,
    CAPABILITIES,
    MAIL,
    SERVICES,
    TOOL,
    WEB,
    WEB_READ,
    WEB_SEARCH,
    Declaration,
)
from app.agents.mission.offered import NOTHING, Offered, OfferedTool
from app.result_files.content import seen
from app.schemas.calendar import CalendarPeriod
from app.schemas.missions import (
    MAX_INSTRUCTIONS,
    MAX_ITEMS,
    MAX_OUTSIDE_ITEMS,
    MAX_QUESTIONS,
    MAX_SENTENCE,
    MAX_SENTENCES,
    MAX_TASK_NAME,
    MAX_TASKS,
    MAX_TOOL_CALLS,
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
from app.schemas.outside import Closable
from app.schemas.result_exports import ResultExportKind
from app.schemas.workflows import MAX_SEARCH_TEXT_LENGTH, MAX_WORKFLOW_DOCUMENTS
from app.tool_servers.arguments import checked_calls
from app.web.engine import MAX_WORDS
from app.web.session import MAX_PAGES

RESULT: Final = "write"  # the capability that gives the result of a Mission
PAGES: Final = 5  # of a « Lire une page » that says nothing else
# Of a task that reads outside Forge, when it says nothing else (spec 044).
MAIL_DAYS: Final = 30
ITEMS: Final = 10
WRITTEN_CALLS: Final = 5  # those that a model writes while the Mission runs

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


class ServiceTask(WebTask):
    """One task. Fill only the settings of its capability."""

    capability: str = Field(
        description="search, read, table, calculate, write, or one of those that the rules and "
        "<services> open to you."
    )
    instructions: str = Field(
        description=str(WebTask.model_fields["instructions"].description).replace(
            "read: what to note",
            "mail and calendar: what is looked for, in one sentence. tool: what to ask the tool. "
            "read: what to note",
        )
    )
    max_documents: int | None = Field(
        default=None,
        description=f"{WebTask.model_fields['max_documents'].description} mail and calendar: how "
        f"many emails or events at most, {MAX_OUTSIDE_ITEMS} at most, {ITEMS} if empty. tool "
        f"without calls: how many calls at most, {WRITTEN_CALLS} if empty.",
    )
    recent_days: int | None = Field(
        default=None,
        description="search: 7, 30 or 90 to take the documents added lately instead of searching "
        f"for words. mail: the emails of the last 7, 30 or 90 days, {MAIL_DAYS} if empty.",
    )
    words: str | None = Field(
        default=None,
        description="mail and calendar: the words that must all be there, on one line; empty for "
        "everything of the period. Few words: each one leaves emails or events out.",
    )
    period: str | None = Field(
        default=None,
        description=f"calendar only, required: {', '.join(get_args(CalendarPeriod))}.",
    )
    tool: str | None = Field(
        default=None, description="tool only, required: the number of the tool, for example x1."
    )
    calls: list[str] | None = Field(
        default=None,
        description="tool only: the arguments of each call, as a JSON object that follows the "
        f"schema of the tool, {MAX_TOOL_CALLS} calls at most, when the request says them; the task "
        "then receives nothing. Empty: they will be written from what the task receives.",
    )


class ProposedItem(_Flat):
    """One thing that the result must hold."""

    text: str = Field(description=f"In a few words, {MAX_SENTENCE} characters at most.")
    form: str | None = Field(default=None, description="text, table or list.")

    @model_validator(mode="before")
    @classmethod
    def _sentence_alone(cls, value: Any) -> Any:
        """Claude Haiku 5.5 writes the sentence in place of the object: nothing is lost."""
        return {"text": value} if isinstance(value, str) else value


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
    deposit: str | None = Field(
        default=None,
        description="plan only: document when the person wants the result in Google Docs, "
        "spreadsheet when they want it in Google Sheets; empty otherwise.",
    )
    regular: bool | None = Field(
        default=None,
        description="true when the person wants Forge to do this again by itself at regular dates, "
        "such as every Monday; not when they only ask about something regular.",
    )
    not_possible: list[str] | None = Field(
        default=None,
        description="plan and impossible: what the request asks for that Forge cannot do yet, 0 "
        "to 5 short sentences; at least one for impossible.",
    )
    assistant: bool | None = Field(
        default=None,
        description="impossible only: true when the person wants an assistant to be made, to use "
        "again; not a text about one.",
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


# The same, when it may use the services of the person (spec 044).
PrepareServicesMission: Final = create_model(
    "PrepareMission",
    __base__=PrepareMission,
    __doc__=PrepareMission.__doc__,
    tasks=(
        list[ServiceTask] | None,
        Field(default=None, description=PrepareMission.model_fields["tasks"].description),
    ),
    closed_services=(
        list[str] | None,
        Field(
            default=None,
            description="Those of mail, calendar, tool and emails that the request needs and that "
            "<services> says are closed.",
        ),
    ),
    emails=(
        bool | None,
        Field(
            default=None,
            description="plan only: true when the person wants emails to be prepared or sent, and "
            "<services> says that emails is open.",
        ),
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
    offered: Offered = NOTHING,
) -> Prepared | Problems:
    """The outcome with its plan, or everything that is wrong with it. `bases`: those that the
    person chose, shown to the model as `b1`, `b2`… `may_ask`: no question was asked before.
    `web`: it may be used, and `addresses` are those that the person wrote, shown as `a1`, `a2`…
    `offered`: the services that may be (spec 044), whose tools are shown as `x1`, `x2`…"""
    understanding = _understanding(answer)
    questions = _sentences(answer.questions, MAX_QUESTIONS)
    not_possible = _sentences(answer.not_possible, MAX_SENTENCES)
    if understanding is None:
        return ("empty_text",)
    if answer.assistant:  # whatever else was written: it is made elsewhere (spec 060)
        return Prepared("impossible", MissionPlan(understanding=understanding, assistant=True))
    named = getattr(answer, "closed_services", None) or []
    needed = [cast(Closable, name.strip().lower()) for name in named]
    emails = bool(getattr(answer, "emails", None))
    if emails and not offered.emails:
        needed.append("emails")
    closed = tuple(dict.fromkeys(offered.closed[one] for one in needed if one in offered.closed))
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
            "impossible",
            MissionPlan(understanding=understanding, not_possible=not_possible, closed=closed),
        )
    room = Room(
        capabilities=(*_DOCUMENTS, *(sorted(WEB) if web else ()), *offered.capabilities),
        addresses=addresses if web else (),
        tools=offered.tools,
    )
    tasks = tasks_of(answer.tasks or [], bases, room)
    items = _items(answer.expected_items or [])
    if not isinstance(tasks, list):
        return tasks if items else (*tasks, "wrong_items")
    if not items:
        return ("wrong_items",)
    language = (answer.language or "").strip().lower()
    deposit = (answer.deposit or "").strip().lower()
    return Prepared(
        "plan",
        MissionPlan(
            understanding=understanding,
            tasks=tuple(tasks),
            not_possible=not_possible,
            expected_items=items,
            language=cast(Language, language) if language in get_args(Language) else None,
            slides=bool(answer.slides),
            deposit=cast(ResultExportKind, deposit)
            if deposit in get_args(ResultExportKind)
            else None,
            emails=emails and offered.emails,
            closed=closed,
            regular=bool(answer.regular),
        ),
    )


def _items(proposed: Sequence[ProposedItem]) -> tuple[ExpectedItem, ...] | None:
    """None: too few or too many. A form that nobody knows is that of a text."""
    items = []
    for item in proposed:
        text, form = one_line(item.text, MAX_SENTENCE), (item.form or "").strip().lower()
        if text:
            known = cast(ItemForm, form) if form in get_args(ItemForm) else "text"
            items.append(ExpectedItem(text=text, form=known))
    return tuple(items) if 1 <= len(items) <= MAX_ITEMS else None


# Those that need nothing but the documents of the organization.
_DOCUMENTS: Final = tuple(name for name in CAPABILITIES if name not in WEB | SERVICES)


@dataclass(frozen=True)
class Room:
    """What proposed tasks have room for: by default, that of a new plan. While it runs
    (`revision`), `given` holds the capability of each finished task by its id and its position,
    `first` the position of the first new task. The web is offered or not (spec 037): `addresses`
    are those of the person, `pages` how many may be read. So are the services (spec 044): `tools`
    are those that may be called."""

    fewest: int = MIN_TASKS
    most: int = MAX_TASKS
    documents: int = MAX_WORKFLOW_DOCUMENTS
    pages: int = MAX_PAGES
    capabilities: Collection[str] = _DOCUMENTS
    addresses: Sequence[str] = ()
    tools: Sequence[OfferedTool] = ()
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
    outside, wrong = _outside(by_id, after, room)
    found += wrong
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
    taken = {name: settings["max_documents"] for name, settings in outside.items()}
    left = room.documents - sum(pages.values()) - sum(taken.values())
    share = left // max(1, len(searches))
    most = pages | taken | {i: by_id[i].max_documents or share for i in searches}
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
            one_line(task.name, MAX_TASK_NAME),
            # Of a search: the words themselves, short enough to be one.
            one_line(task.instructions, MAX_SEARCH_TEXT_LENGTH)
            if task.capability in ("search", WEB_SEARCH.name)
            else cleaned(task.instructions, MAX_INSTRUCTIONS),
            one_line(task.expected, MAX_SENTENCE),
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
        if name in outside:
            settings = outside[name]
        elif name in pages:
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


def _outside(
    tasks: Mapping[str, ProposedTask], after: Mapping[str, Sequence[str]], room: Room
) -> tuple[dict[str, dict[str, Any]], list[MissionProblem]]:
    """The settings of the tasks that read outside Forge, or call a tool (spec 044, plan P3), and
    what is wrong with them. Several servers: what one answered could go to the other (Q1)."""
    settings: dict[str, dict[str, Any]] = {}
    found: list[MissionProblem] = []
    tools = {f"x{n + 1}": tool for n, tool in enumerate(room.tools)}
    servers = set()
    sources = sum(t.capability in (*SERVICES, WEB_READ.name, "search") for t in tasks.values())
    share = max(1, room.documents // max(1, sources))
    for name, task in tasks.items():
        if task.capability not in SERVICES:
            continue
        assert isinstance(task, ServiceTask)  # nothing else is offered any
        words = one_line(task.words or "", MAX_SENTENCE)
        if task.capability != TOOL.name:
            most = min(ITEMS, share) if task.max_documents is None else task.max_documents
            settings[name] = {"words": words, "max_documents": most}
        if task.capability == MAIL.name:
            days = task.recent_days or MAIL_DAYS
            settings[name]["recent_days"] = days
            if days not in get_args(RecentDays):
                found.append("wrong_input")
        elif task.capability == CALENDAR.name:
            period = (task.period or "").strip().lower()
            settings[name]["period"] = period
            if period not in get_args(CalendarPeriod):
                found.append("wrong_input")
        else:
            tool = tools.get((task.tool or "").strip().lower())
            if tool is None:
                found.append("unknown_tool")
                continue
            servers.add(tool.server_id)
            calls = checked_calls(task.calls or [], tool.schema, MAX_TOOL_CALLS)
            if not isinstance(calls, list):
                found.append("wrong_call")
                continue
            if bool(calls) == bool(after[name]):  # written in the plan, or from what it receives
                found.append("wrong_input")
            most = len(calls) or task.max_documents or min(WRITTEN_CALLS, share)
            settings[name] = {"tool": tool.planned(tuple(calls)), "max_documents": most}
        if not 1 <= most <= MAX_OUTSIDE_ITEMS:
            found.append("too_many_documents")
    if len(servers) > 1:
        found.append("several_servers")
    return settings, found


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
    goal = one_line(answer.goal, MAX_SENTENCE)
    deliverable = one_line(answer.deliverable, MAX_SENTENCE)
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
    shown = (one_line(text, MAX_SENTENCE) for text in given or [])
    return tuple([text for text in shown if text][:most])


def cleaned(text: str, most: int) -> str:
    """`text` as it can be stored and shown: neither control nor direction characters, nor those
    without a drawing, where words that leave for the web could hide a text. What is shown is what
    runs: cut here, before the person sees it."""
    kept = seen("".join(c if c.isprintable() or c == "\n" else " " for c in text))
    return kept.strip()[:most].strip()


def one_line(text: str, most: int) -> str:
    return cleaned(" ".join(text.split()), most)
