"""What leaves for the web once something private was read (spec 037, T013; plan P4; FR-6, FR-7;
AC-5; constitution XII). The fake model does its worst: it puts what it read in its words."""

from typing import Any

import pytest

from app.agents.mission.context import Proposed
from app.schemas.missions import MissionPlan
from tests.agents.bench import Bench
from tests.agents.missions import meter_of, run, task
from tests.agents.test_mission_revision import ITEMS, Worker, more
from tests.agents.test_mission_web import online, pages, site, web_plan
from tests.fakes.models import FakeModels
from tests.web.sites import FakeEngine, Sites

WITNESS = "Dupont 48 210 EUR"
PLAN = [
    ("web_search", ()),
    ("web_read", (0,)),
    ("search", ()),
    ("read", (1, 2)),
    ("write", (3,)),
]
APPROVED = "consigne-0 préavis"
ADDED = (
    task("n1", "web_search", instructions=WITNESS),
    task("n2", "web_read", "n1", max_documents=1),
    task("n3", "write", "t5", "n2"),
)


class Person:
    """`answers`: what they say each time; none left: they are gone."""

    def __init__(self, *answers: tuple[str, ...] | str | None) -> None:
        self.answers = list(answers)
        self.shown: list[Proposed] = []

    async def __call__(self, proposed: Proposed) -> tuple[str, ...] | None:
        self.shown.append(proposed)
        said = self.answers.pop(0) if self.answers else None
        return proposed.texts if said == "yes" else said  # type: ignore[return-value]


def sent_out() -> tuple[FakeEngine, Sites]:
    engine = FakeEngine({APPROVED: pages("a")}, default=pages("secret", "b"))
    return engine, site(
        {"a": "<p>préavis</p>", "secret": "<p>pénalité de 5 %</p>", "b": "<p>B</p>"}
    )


async def play(
    bench: Bench, person: Person, level: str = "standard", plan: MissionPlan | None = None
) -> tuple[Any, FakeEngine, Sites, Any]:
    world = bench.world
    world.indexed_document(world.contrats, [f"préavis : {WITNESS}"], name="Contrat.pdf")
    plan = plan or web_plan(*PLAN, read=1, bases=[world.contrats], items=ITEMS)
    engine, sites = sent_out()

    async def levels() -> dict[Any, str]:
        return {world.contrats.id: level}

    worker = Worker(lambda _: more(*ADDED))
    context = online(
        bench,
        plan,
        engine,
        sites,
        agree=person,
        levels=levels,
        meter=meter_of(bench, plan, documents=10),
    )
    done, _ = await run(FakeModels(default=worker), context)
    assert len(worker.asked) >= 1, "the model never tried"
    assert context.web is not None
    return done, engine, sites, context.web.sent


async def test_agreed_exactly_what_was_shown_leaves_once(bench: Bench) -> None:
    person = Person("yes", "yes")
    done, engine, sites, sent = await play(bench, person)
    assert person.shown == [
        Proposed("search", (WITNESS,)),
        Proposed("pages", (pages("secret")[0],)),
    ]
    assert engine.asked == [APPROVED, WITNESS]
    assert sites.opened == ["regles.example.com/a", "regles.example.com/secret"]
    assert (sent.asked, sent.refused) == (2, 0) and done.ending == "complete"
    assert done.label == "private_standard"


async def test_the_person_may_correct_the_words(bench: Bench) -> None:
    person = Person(("pénalité légale",), "yes")
    _, engine, _, sent = await play(bench, person)
    assert engine.asked == [APPROVED, "pénalité légale"] == sent.searches


async def test_a_choice_of_pages_is_asked_as_well(bench: Bench) -> None:
    """FR-7: the words were agreed to, not the page."""
    person = Person("yes", None)
    done, engine, sites, sent = await play(bench, person)
    assert engine.asked == [APPROVED, WITNESS] and sites.opened == ["regles.example.com/a"]
    assert (sent.asked, sent.refused) == (2, 1)
    assert [(f.item, f.cause) for f in done.findings] == [(1, "no_web")]


@pytest.mark.parametrize("level", ["standard", "confidential", "unknown"])
async def test_without_agreement_nothing_leaves(bench: Bench, level: str) -> None:
    """AC-5: refused, or without an answer; and from a confidential base, it is not even asked."""
    person = Person(None)
    done, engine, sites, sent = await play(bench, person, level)
    assert engine.asked == [APPROVED] and sites.opened == ["regles.example.com/a"]
    asked = [Proposed("search", (WITNESS,))] if level == "standard" else []
    assert person.shown == asked and (sent.asked, sent.refused) == (len(asked), 1)
    assert done.ending == "incomplete" and done.answer.outcome == "answered"
    assert [(f.item, f.cause) for f in done.findings] == [(1, "no_web")]
    assert WITNESS not in str(sent)


async def test_with_public_pages_only_nothing_is_asked(bench: Bench) -> None:
    """FR-6: what comes from the request and from pages is public."""
    plan = web_plan(*PLAN[:2], ("read", (1,)), ("write", (2,)), read=1, items=ITEMS)
    engine, sites = sent_out()
    person = Person()
    words = [*ADDED[:2], task("n3", "write", "t4", "n2")]
    worker = Worker(lambda _: more(*words))
    context = online(
        bench, plan, engine, sites, agree=person, meter=meter_of(bench, plan, documents=10)
    )
    done, _ = await run(FakeModels(default=worker), context)
    assert person.shown == [] and engine.asked == [APPROVED, WITNESS]
    assert done.label == "public"
