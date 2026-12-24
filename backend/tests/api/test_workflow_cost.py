"""What a run costs, and what stops it, from the launch to the result (spec 018, T026; plan « Coût
maximal », « Budget pendant l'attente »; FR-11, FR-19, FR-22, FR-23; AC-6, AC-7, AC-15).

Eve, a Member of Acme, reads « Contrats ». The formula of the maximum, and the reserve of the
writings: `tests/agents/test_workflow_maximum.py`; a budget that is missing at the launch:
`test_workflow_launch.py`; what the worker gives back: `test_workflow_expiry.py`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata

from app.agents.workflow import prompts
from app.core.llm import input_bytes
from app.core.llm.costs import INPUT_MARGIN_TOKENS
from tests.agents.bench import MAX_TOKENS, PASSAGE_ID, sent
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import data_of, events_of
from tests.api.spending import COST, USAGE
from tests.api.test_spending_limits import member_limit
from tests.api.test_workflow_approval import ANSWERS, approve, refused
from tests.api.workflow import WORKFLOWS, Office, dollars
from tests.factories import Workflow, World
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import CONTRACTS, LETTER, NEWS, read, search, write
from tests.test_workflow_schemas import approve as approval

OUTPUT = 16_000  # tokens: the most one call may write, reasoning included
Meanwhile = Callable[[dict[str, Any]], TestClient]


def to_the_end(
    office: Office,
    client: TestClient,
    workflow: Workflow,
    answers: Sequence[str] = (),
    *,
    meanwhile: Meanwhile | None = None,
) -> dict[str, Any]:
    """The result of a run that Eve launches, then approves as it is each time it waits.
    `meanwhile`: what happens before each approval, and the client that gives it."""
    events = events_of(office.launch(client, workflow, answers))
    while events[-2][0] == "approval":
        shown = events[-2][1]
        if meanwhile is not None:
            client = meanwhile(shown)
        events = events_of(approve(client, shown))
    assert [name for name, _ in events][-2:] == ["final", "done"], events[-2:]
    return data_of(events, "final")


def is_reading(messages: Sequence[BaseMessage]) -> bool:
    return bool(messages[0].content == prompts.READ_PROMPT)


# --- AC-6 ---


class Greedy:
    """A model that uses all that a call may use, every time: one token for each byte it is sent and
    the margin, its whole output. Its first answer to anything is empty, billed all the same. Then
    it writes more than it is asked."""

    def __init__(self) -> None:
        self.billed: list[int] = []  # at the prices of the test model, in millionths of a dollar
        self.asked: set[str] = set()

    def __call__(self, messages: list[BaseMessage]) -> AIMessage:
        given = input_bytes(messages) + INPUT_MARGIN_TOKENS
        self.billed.append(given * 1 + OUTPUT * 2)
        usage = UsageMetadata(input_tokens=given, output_tokens=OUTPUT, total_tokens=given + OUTPUT)
        if sent(messages) not in self.asked:
            self.asked.add(sent(messages))
            return AIMessage("", usage_metadata=usage, response_metadata=MAX_TOKENS)
        if is_reading(messages):
            passage = PASSAGE_ID.findall(sent(messages))[0]
            text = "\n".join([f"Le préavis de l'accord est de trois mois [{passage}]"] * 300)
        else:
            text = writer(messages) + "\nDétail." * 4_000
        return AIMessage(text, usage_metadata=usage)


def longest(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`steps`, the instructions of each « Rédiger » as long as they can be, once escaped too."""
    return [s | {"instructions": "'" * 4_000} if s["block"] == "write" else s for s in steps]


@pytest.mark.parametrize("example", ["A", "B", "C"])
def test_greediest_model_stays_under_the_maximum(kb_world: World, example: str) -> None:
    """AC-6 (FR-3, FR-11, FR-19, FR-22): every call costs the most it can and is made twice. What is
    billed is what is counted, to the millionth, and never more than what the launch announced;
    « Lire » stops in time for the last text to be written at its second attempt; the rest is given
    back. « Demander », « Chercher » and « Faire valider » cost nothing."""
    steps, documents = {"A": (CONTRACTS, 12), "B": (NEWS, 20), "C": (LETTER, 3)}[example]
    world, office, model = kb_world, Office(kb_world), Greedy()
    for n in range(documents):
        passages = [f"contrat Acme {n}, partie {p} " + "x" * 1_900 for p in range(3)]
        world.indexed_document(world.contrats, passages, name=f"{n:02}.pdf")
    workflow = office.workflow(longest(steps))
    eve = office.client(FakeModels(default=model))
    announced = eve.get(f"{WORKFLOWS}/{workflow.id}/launch").json()["max_cost_usd"]
    waits: list[int] = []

    def meanwhile(shown: dict[str, Any]) -> TestClient:
        spent = sum(model.billed)
        waits.append(len(model.billed))
        maximum = office.run()["max_cost_micros"]
        assert shown["approval"]["spent_usd"] == dollars(spent)
        assert shown["approval"]["reserved_usd"] == dollars(maximum - spent)
        assert office.reservations() == [(maximum, spent), (maximum - spent, None)]
        return eve

    answers = [] if example == "B" else ANSWERS
    final = to_the_end(office, eve, workflow, answers, meanwhile=meanwhile)

    # A waits after the free steps, B never, C after both attempts of its first text.
    assert waits == {"A": [0], "B": [], "C": [2]}[example]
    assert (final["outcome"], final["failed_step"]) == ("answered", None)
    assert final["limits"] == ([] if example == "C" else ["cost"])
    run, spent = office.run(), sum(model.billed)
    assert dollars(run["max_cost_micros"]) == announced
    assert spent <= run["max_cost_micros"]
    assert (run["spent_micros"], final["cost_usd"], office.used) == (spent, dollars(spent), spent)
    assert None not in [settled for _, settled in office.reservations()]
    (logged,) = office.journal()
    assert (logged["cost_micros"], logged["model_calls"]) == (spent, len(model.billed))


def test_what_was_spent_before_an_approval_still_counts(kb_world: World) -> None:
    """FR-19, FR-22, FR-24: the maximum is that of the whole run. Before the approval, both attempts
    took two thirds of it: after, a call that could cost more than the rest does not leave. The
    first text is shown again, and the result names the limit and the step."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["contrat Acme : préavis"], name="Acme.pdf")

    def reply(messages: list[BaseMessage]) -> str:
        return "" if len(models.received) == 1 else writer(messages)

    models = FakeModels(default=reply, usage=(1_000, OUTPUT))  # 33 000 each, on 100 000
    eve = office.client(models, settings={"analyst_max_cost_usd": 0.1})
    final = to_the_end(office, eve, office.workflow(LETTER), ANSWERS)

    assert len(models.received) == 2
    assert (final["outcome"], final["failed_step"]) == ("answered", 4)
    assert (final["limits"], final["incomplete"]) == (["cost"], True)
    assert final["text"].startswith("Voici.")
    run = office.run()
    assert (run["max_cost_micros"], run["spent_micros"], office.used) == (100_000, 66_000, 66_000)


# --- AC-7 ---


def test_lowered_limit_does_not_stop_a_run(kb_world: World) -> None:
    """AC-7 (FR-11, FR-19): Bob takes away all that Eve may spend while her run reads, and all that
    Acme may spend while it waits. The run goes on, approval included, to its complete result: its
    maximum was set aside at the launch. Another launch is refused."""
    world, office = kb_world, Office(kb_world)
    for name in ("Acme", "Globex"):
        world.indexed_document(world.contrats, [f"contrat {name}"], name=f"{name}.pdf")
    workflow = office.workflow([search(), read(), write(), approval(), write()])

    def reply(messages: list[BaseMessage]) -> str:
        if len(models.received) == 1:
            bob = world.client_as(world.bob, world.acme)
            lowered = bob.put(member_limit(world.eve.id), json={"limit_usd": 0})
            assert lowered.status_code == 204, lowered.text
        return writer(messages)

    def meanwhile(shown: dict[str, Any]) -> TestClient:
        assert len(models.received) == 3
        answer = office.launch(eve, workflow)
        assert refused(answer) == (409, "spending_limit_reached")
        told = answer.json()["spending"]
        assert (told["limit"], told["available_usd"]) == ("person", 0)
        world.set_spending_limits(world.acme, organization=1)
        return eve

    models = FakeModels(default=reply, usage=USAGE)
    eve = office.client(models)
    final = to_the_end(office, eve, workflow, meanwhile=meanwhile)
    assert (final["outcome"], final["incomplete"], final["limits"]) == ("answered", False, [])
    assert [r["reading"] for r in final["readings"]] == ["full", "full"]
    assert len(models.received) == 4
    assert office.used == 4 * COST
    assert [run["status"] for run in office.runs()] == ["completed"]


# --- AC-15 ---


@dataclass(frozen=True)
class Case:
    documents: int
    readings: list[str]  # those of the result, in order
    settings: dict[str, Any] = field(default_factory=dict)


CASES = {
    "documents": Case(4, ["full"] * 2, {"analyst_max_documents": 2}),
    "volume": Case(2, ["partial"] * 2, {"analyst_max_characters": 1_200}),
    # 13 minutes for each reading, 10 of the 30 being kept for the two texts to write.
    "duration": Case(4, ["full"] * 2 + ["unread"] * 2),
    "cost": Case(9, [], {"analyst_max_cost_usd": 0.4}),  # each reading at the most it may write
}


@pytest.mark.parametrize("limit", list(CASES))
def test_each_limit_is_named_and_waits_do_not_count(kb_world: World, limit: str) -> None:
    """AC-15 (FR-19, FR-22, FR-23, R1): each limit reached while reading: what was read serves to
    write, and the result is incomplete, names this limit and tells what was not read. It is kept by
    the approval that follows « Rédiger ». Eve takes 20 hours for each of her two approvals: none of
    it counts in the 30 minutes, which would otherwise be over before the first reading."""
    world, office, case = kb_world, Office(kb_world), CASES[limit]
    names = [f"{n}.pdf" for n in range(case.documents)]
    for name in names:
        blocks = [f"Préavis {name}, passage {p}. " + "x" * 400 for p in range(2)]
        world.indexed_document(world.contrats, blocks, name=name)
    recent = search(mode="recent", text="", recent_days=30, max_documents=20)
    workflow = office.workflow([recent, approval(), read(), write(), approval(), write()])

    def reply(messages: list[BaseMessage]) -> str:
        if limit == "duration" and is_reading(messages):
            world.clock.advance(minutes=13)
        return writer(messages)

    def used(messages: list[BaseMessage]) -> tuple[int, int]:
        return (1_000, OUTPUT) if limit == "cost" and is_reading(messages) else USAGE

    models = FakeModels(default=reply, usage=used)
    kept: list[list[str]] = []

    def meanwhile(shown: dict[str, Any]) -> TestClient:
        kept.append(office.run()["limits"])
        world.clock.advance(hours=20)
        world.renew_sessions()
        return office.client(models, settings=case.settings)

    eve = office.client(models, settings=case.settings)
    final = to_the_end(office, eve, workflow, meanwhile=meanwhile)

    assert kept == [["documents"] if limit == "documents" else [], [limit]]
    assert (final["limits"], final["incomplete"]) == ([limit], True)
    assert (final["outcome"], final["failed_step"], final["truncated"]) == ("answered", None, False)
    assert final["citations"]
    readings = [reading["reading"] for reading in final["readings"]]
    if limit == "cost":
        done = readings.count("full")
        assert 0 < done < case.documents
        assert readings == ["full"] * done + ["unread"] * (case.documents - done)
    else:
        assert readings == case.readings
    assert [reading["name"] for reading in final["readings"]] == names[: len(readings)]
    (logged,) = office.journal()
    told = {key: logged[key] for key in ("result", "limits", "approvals")}
    assert told == {"result": "completed", "limits": limit, "approvals": 2}
    assert office.used == logged["cost_micros"] <= office.run()["max_cost_micros"]
