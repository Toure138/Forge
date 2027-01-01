"""The plan of a Mission: what the model proposes, judged by code, then asked once more (spec 033,
T004 and T007; plan P2; FR-6 to FR-10; AC-3, AC-4)."""

import dataclasses
from typing import Any
from uuid import uuid4

import pytest

from app.agents.blocks.limits import MAX_INPUT_BYTES, CallFailed
from app.agents.mission import graph as mission
from app.agents.mission.context import PlanRejected, Preparing
from app.agents.mission.cost import first_call_bytes, preparation_micros
from app.agents.mission.offered import NOTHING, Offered, OfferedTool
from app.agents.mission.plan import Prepared, PrepareMission, PrepareWebMission, checked
from app.agents.mission.prompts import PROBLEMS, TOOLS_BYTES, tool_shown
from app.schemas.missions import MAX_FULL_REQUEST, MissionPlan
from tests.agents.bench import GEMINI, Bench, model_of, sent
from tests.agents.missions import SUMMARY, THREE, UNDERSTOOD, answer, prepared, task
from tests.fakes.models import FakeModels

BASES = [uuid4(), uuid4()]


def judged(tasks: list[dict[str, Any]], **more: Any) -> Any:
    given = PrepareMission.model_validate(answer(tasks=tasks, **more))
    return checked(given, BASES, may_ask=True)


def test_a_good_plan_is_put_in_the_order_it_runs() -> None:
    """The tasks are given in any order; positions replace the ids, and the settings are filled."""
    tasks = [
        task("fin", "write", "choix", "détail"),
        task("détail", "read", "clause", "choix"),
        task("choix", "write", "lu"),
        task("clause", "search", "choix", knowledge_bases=["b2"], max_documents=1),
        task("lu", "read", "tout"),
        task("tout", "search", recent_days=30, max_documents=8),
    ]
    found = judged(tasks, not_possible=["Envoyer le courriel", " "])
    assert isinstance(found, Prepared) and found.outcome == "plan"
    plan = found.plan
    names = [one.name.removeprefix("Tâche ") for one in plan.tasks]
    assert names == ["tout", "lu", "choix", "clause", "détail", "fin"]
    assert [one.after for one in plan.tasks] == [(), (0,), (1,), (2,), (2, 3), (2, 4)]
    assert (plan.tasks[0].knowledge_base_ids, plan.tasks[0].recent_days) == (tuple(BASES), 30)
    assert plan.tasks[3].knowledge_base_ids == (BASES[1],)
    assert [one.max_documents for one in plan.tasks] == [8, None, None, 1, None, None]
    assert plan.not_possible == ("Envoyer le courriel",)


@pytest.mark.parametrize(
    ("problem", "tasks"),
    [
        ("too_few_tasks", THREE[:1]),
        ("too_many_tasks", [*THREE, *(task(f"s{n}", "search") for n in range(6))]),
        ("duplicate_task", [*THREE, task("t1", "search")]),
        ("unknown_capability", [*THREE, task("t4", "send_mail", "t3")]),
        ("unknown_dependency", [*THREE[:2], task("t3", "write", "t9")]),
        ("cycle", [task("t1", "search", "t3"), *THREE[1:]]),
        ("cycle", [*THREE[:2], task("t3", "write", "t3")]),
        ("wrong_input", [task("t1", "read"), task("t2", "write", "t1")]),
        ("wrong_input", [*THREE, task("t4", "read", "t2"), task("t5", "write", "t3", "t4")]),
        ("wrong_input", [task("t1", "search", recent_days=12), *THREE[1:]]),
        # Spec 035: rows are for a calculation only, and a calculation needs some.
        (
            "wrong_input",
            [task("t1", "search"), task("t2", "calculate", "t1"), task("t3", "write", "t2")],
        ),
        (
            "wrong_input",
            [task("t1", "search"), task("t2", "table", "t1"), task("t3", "write", "t2")],
        ),
        ("useless_task", [*THREE, task("t4", "search")]),
        ("several_results", [*THREE, task("t4", "write", "t2")]),
        ("no_result", THREE[:2]),
        ("unknown_knowledge_base", [task("t1", "search", knowledge_bases=["b3"]), *THREE[1:]]),
        ("too_many_documents", [task("t1", "search", max_documents=21), *THREE[1:]]),
        ("empty_text", [task("t1", "search", instructions=" \x07 "), *THREE[1:]]),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_a_wrong_plan_is_refused_whole(problem: str, tasks: list[dict[str, Any]]) -> None:
    """AC-4: the plan that follows every rule but one is refused, for that reason."""
    assert isinstance(judged(THREE), Prepared)
    assert problem in judged(tasks)


def test_a_plan_that_calculates() -> None:
    """Spec 035, FR-1, FR-5: tables, then a calculation, one more from it, then the text."""
    found = judged(
        [
            task("t1", "search"),
            task("t2", "table", "t1"),
            task("t3", "calculate", "t2"),
            task("t4", "calculate", "t3", "t2"),
            task("t5", "write", "t3", "t4"),
        ]
    )
    assert isinstance(found, Prepared)
    assert [t.capability for t in found.plan.tasks][1:4] == ["table", "calculate", "calculate"]


def test_a_plan_says_what_to_expect() -> None:
    """Spec 034, FR-7: 1 to 8 items; a form or a language that nobody knows is that of a text, or
    none."""
    for items in (None, [], [{"text": " "}], [{"text": "Le préavis"}] * 9):
        assert judged(THREE, expected_items=items) == ("wrong_items",)
    items = [{"text": "Les\npréavis", "form": "Table"}, {"text": "Le risque", "form": "poème"}]
    found = judged(THREE, expected_items=items, language=" FR ")
    assert [(one.text, one.form) for one in found.plan.expected_items] == [
        ("Les préavis", "table"),
        ("Le risque", "text"),
    ]
    assert found.plan.language == "fr"
    assert judged(THREE, language="klingon").plan.language is None


def test_an_expected_item_may_be_a_sentence_alone() -> None:
    """Spec 058, FR-12: what Claude Haiku 5.5 really answers."""
    found = judged(THREE, expected_items=["Le document utilisé", "Le résumé du projet"])
    assert [(one.text, one.form) for one in found.plan.expected_items] == [
        ("Le document utilisé", "text"),
        ("Le résumé du projet", "text"),
    ]
    assert judged(THREE, expected_items=[" "]) == ("wrong_items",)


def test_what_is_wanted_at_regular_dates_is_only_said() -> None:
    """Spec 063, FR-1: by the model, never as a task; the rhythm is read by code."""
    assert judged(THREE, regular=True).plan.regular
    assert not judged(THREE).plan.regular


async def prepare(bench: Bench, models: FakeModels, **more: Any) -> Prepared:
    context = Preparing(
        meter=bench.meter(None), request="Compare", bases=[(i, "RH") for i in BASES], **more
    )
    output = await mission.build(model_of(models)).ainvoke({}, context=context)
    found = output["prepared"]
    assert isinstance(found, Prepared)
    return found


async def test_a_wrong_plan_is_asked_once_more_in_our_words(bench: Bench) -> None:
    """AC-4: one new attempt, told what was wrong and nothing of the refused plan; then the end."""
    wrong = prepared(answer(tasks=[*THREE, task("t4", "send_mail", "t3", name="CANARI")]))
    models = FakeModels(default=[wrong, prepared(answer(tasks=THREE))])
    found = await prepare(bench, models)
    assert found.outcome == "plan" and len(found.plan.tasks) == 3
    first, second = map(sent, models.received)
    assert PROBLEMS["unknown_capability"] not in first
    assert PROBLEMS["unknown_capability"] in second and "CANARI" not in second

    for unusable in (wrong, "Voici le plan : cherche puis lis."):
        models = FakeModels(default=[unusable, unusable, prepared(answer(tasks=THREE))])
        with pytest.raises(PlanRejected) as refused:
            await prepare(bench, models)
        assert len(models.received) == 2
        assert set(refused.value.problems) <= set(PROBLEMS)


async def test_two_calls_at_most_whatever_fails(bench: Bench) -> None:
    models = FakeModels(by_model={GEMINI.id: RuntimeError("canari")})
    with pytest.raises(CallFailed):
        await prepare(bench, models)
    assert len(models.calls) == 2


async def test_questions_are_asked_once(bench: Bench) -> None:
    """AC-3: 1 to 3 questions, then never again even if the model wants to."""
    asks = prepared(answer("questions", questions=[f"Q{n} ?" for n in range(5)]))
    found = await prepare(bench, FakeModels(default=[asks]))
    assert (found.outcome, found.plan.questions) == ("questions", ("Q0 ?", "Q1 ?", "Q2 ?"))
    models = FakeModels(default=[asks, prepared(answer(tasks=THREE))])
    assert (await prepare(bench, models, may_ask=False)).outcome == "plan"
    # Spec 058, FR-3: asked again twice, or a wrong plan then: the questions, never an error.
    wrong = prepared(answer(tasks=THREE[:1]))
    for answers in ([asks, asks], [asks, wrong], [wrong, asks]):
        found = await prepare(bench, FakeModels(default=answers), may_ask=False)
        assert (found.outcome, found.plan.questions) == ("questions", ("Q0 ?", "Q1 ?", "Q2 ?"))
    with pytest.raises(PlanRejected):
        await prepare(bench, FakeModels(default=[wrong, wrong]), may_ask=False)


async def test_simple_and_impossible_requests(bench: Bench) -> None:
    """AC-3, FR-9, FR-10: no task in either case, and what Forge cannot do is said."""
    found = await prepare(bench, FakeModels(default=[prepared(answer("simple", tasks=THREE))]))
    assert (found.outcome, found.plan) == ("simple", MissionPlan(understanding=UNDERSTOOD))
    cannot = prepared(answer("impossible", not_possible=["Envoyer un courriel"]))
    found = await prepare(bench, FakeModels(default=[cannot]))
    assert (found.outcome, found.plan.not_possible) == ("impossible", ("Envoyer un courriel",))
    silent = PrepareMission.model_validate(answer("impossible"))
    assert checked(silent, BASES, may_ask=True) == ("empty_text",)


@pytest.mark.parametrize("outcome", ["impossible", "plan"])
async def test_an_assistant_is_made_elsewhere(bench: Bench, outcome: str) -> None:
    """Spec 060, AC-1: no plan, whatever else the model wrote, nor that Forge cannot make one."""
    wanted = answer(outcome, tasks=THREE, not_possible=["Créer un assistant"], assistant=True)
    found = await prepare(bench, FakeModels(default=[prepared(wanted)]))
    assert found.outcome == "impossible"
    assert found.plan == MissionPlan(understanding=UNDERSTOOD, assistant=True)


@pytest.mark.parametrize(("web", "services"), [(False, False), (True, False), (True, True)])
async def test_the_most_a_preparation_costs_is_known(
    bench: Bench, web: bool, services: bool
) -> None:
    """FR-11: two of the largest calls, whatever the person writes and corrects, and whatever the
    external servers say of their tools (spec 044)."""
    address = "https://regles.example.com/" + "&" * 1_000
    longest = " ".join(f"{address}{n}" for n in range(5)) if web else ""
    longest += '"' * (MAX_FULL_REQUEST - len(longest))
    huge = [task(f"t{n}", "search", instructions=longest, name=longest) for n in range(7)]
    huge.append(task("t9", "write", *(f"t{n}" for n in range(7)), instructions=longest))
    previous = judged(huge, **{key: longest for key in SUMMARY})
    assert isinstance(previous, Prepared)
    meter = bench.meter(None)
    context = Preparing(
        meter=meter,
        request=longest,
        bases=(bases := [(uuid4(), '"' * 100) for _ in range(10)]),
        files=[(base, '"' * 255) for base, _ in bases] * 3,
        earlier=[longest] * 5,
        previous=previous.plan,
        web=web,
        offered=Offered(mail=True, calendar=True, tools=as_many_tools_as_shown())
        if services
        else NOTHING,
    )
    models = FakeModels(default=[prepared({"outcome": "?"})] * 2)
    with pytest.raises(PlanRejected):
        await mission.build(model_of(models)).ainvoke({}, context=context)
    assert len(models.received) == 2
    # The fake model does not say what it used: each call keeps its whole reservation.
    assert 0 < meter.spent_micros <= preparation_micros(GEMINI)
    assert first_call_bytes() <= MAX_INPUT_BYTES


def as_many_tools_as_shown() -> tuple[OfferedTool, ...]:
    one = OfferedTool(uuid4(), "S" * 80, "h.example.com", "t" * 60, "read", "a" * 64, "&" * 900)
    size = len(tool_shown(one, 100).encode()) + 1
    return (one,) * (TOOLS_BYTES // size)


ADDRESSES = ("https://regles.example.com/a", "https://autre.example.com/b")
WEB = [
    task("t1", "web_search", instructions=" délais  de paiement \n 2026 "),
    task("t2", "web_read", "t1"),
    task("t3", "read", "t2"),
    task("t4", "write", "t3"),
]


def on_the_web(tasks: list[dict[str, Any]], bases: list[Any] = BASES, web: bool = True) -> Any:
    given = PrepareWebMission.model_validate(answer(tasks=tasks))
    return checked(given, bases, may_ask=True, web=web, addresses=ADDRESSES)


def test_a_plan_on_the_web() -> None:
    """Spec 037, FR-2 and FR-5: the words are shown as they will leave, on one line; an address is
    one of the person, by its number; no base is needed."""
    found = on_the_web(WEB, bases=[])
    assert isinstance(found, Prepared)
    first, second, *_ = found.plan.tasks
    assert first.instructions == "délais de paiement 2026"
    assert (first.max_documents, first.knowledge_base_ids) == (None, ())
    assert (second.max_documents, second.addresses) == (5, ())

    given = [task("t1", "web_read", addresses=["A2", "a1", "a2"]), task("t2", "write", "t1")]
    found = on_the_web(given)
    assert found.plan.tasks[0].addresses == (ADDRESSES[1], ADDRESSES[0])
    assert found.plan.tasks[0].max_documents == 2

    hidden = task("t1", "web_search", instructions="délais\u200b\U000e0041\ufe01 de paiement")
    (search, *_) = on_the_web([hidden, *WEB[1:]]).plan.tasks
    assert search.instructions == "délais   de paiement"

    both = on_the_web([*WEB[:3], task("s", "search"), task("t4", "write", "t3", "s")])
    assert {one.max_documents for one in both.plan.tasks} == {None, 5, 15}  # 20 in all


@pytest.mark.parametrize(
    ("problem", "tasks"),
    [
        ("unknown_address", [task("t1", "web_read", addresses=["a3"]), *WEB[2:]]),
        (
            "unknown_address",
            [task("t1", "web_read", addresses=["https://x.example.com"]), *WEB[2:]],
        ),
        ("wrong_input", [task("t2", "web_read"), *WEB[2:]]),
        ("wrong_input", [task("t0", "search"), task("t1", "web_search", "t0"), *WEB[1:]]),
        ("wrong_input", [*WEB[:2], task("t3", "table", "t2"), task("t4", "write", "t3")]),
        ("wrong_input", [WEB[0], task("t4", "write", "t1")]),  # links are not something read
        ("too_many_documents", [WEB[0], WEB[1] | {"max_documents": 16}, *WEB[2:]]),
        ("unknown_knowledge_base", [*WEB[:3], task("s", "search"), task("t4", "write", "t3", "s")]),
    ],
)
def test_a_plan_that_misuses_the_web_is_refused(problem: str, tasks: list[dict[str, Any]]) -> None:
    tasks = [
        one | {"after": ["t1"]} if one["id"] == "t3" and problem == "unknown_address" else one
        for one in tasks
    ]
    assert problem in on_the_web(tasks, bases=[])


async def test_the_web_is_only_offered_when_it_may_be_used(bench: Bench) -> None:
    """FR-14, FR-15: without it, neither the rules nor the tool speak of it, and a plan that uses it
    is refused."""
    assert on_the_web(WEB, web=False) == ("unknown_capability",)
    good = prepared(answer(tasks=WEB))
    context = Preparing(
        meter=bench.meter(None), request=f"Résume {ADDRESSES[0]}.", bases=[(BASES[0], "Contrats")]
    )
    for web in (False, True):
        models = FakeModels(default=[good, prepared(answer(tasks=THREE))])
        graph = mission.build(model_of(models))
        await graph.ainvoke({}, context=dataclasses.replace(context, web=web))
        first = sent(models.received[0])
        assert ("web_search" in first) == web and ("search the web" in first) != web
        assert (f'<address number="a1">{ADDRESSES[0]}</address>' in first) == web
        assert len(models.received) == (1 if web else 2)
