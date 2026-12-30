"""What becomes of an example of Forge once it is copied (spec 019, T002; FR-6, FR-9, FR-10, FR-12,
FR-14; AC-3, AC-6, AC-7, AC-9, AC-10, AC-12): a workflow like any other. The server does not know
that a workflow comes from an example, and no rule bends for it.

The examples are the real ones, checked in `tests/test_workflow_examples.py`. A copy is what the
editor sends: the example, and the bases chosen. Carole and Eve, Members of Acme, read « Contrats »;
neither reads « RH ».
"""

import html
import uuid
from copy import deepcopy
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.test_require_kb import KB_NOT_FOUND, snapshot
from tests.api.test_workflow_cost import Greedy, to_the_end
from tests.api.test_workflow_injection import zones_of
from tests.api.test_workflows import WORKFLOWS, entries, names_of
from tests.api.workflow import Office, careful, dollars
from tests.conftest import BACKEND_DIR
from tests.factories import KnowledgeBase, Person, Workflow, World
from tests.fakes.models import FakeModels
from tests.test_workflow_examples import EXAMPLES, IDS, sent

BY_ID = {example["id"]: example for example in EXAMPLES}
each_example = pytest.mark.parametrize("example", EXAMPLES, ids=IDS)


def kept(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """As they are read back: `period` is a setting of the calendar only (spec 029)."""
    return [step | ({"period": None} if step["block"] == "search" else {}) for step in steps]


def copy(
    client: TestClient, example: dict[str, Any], /, *bases: KnowledgeBase, **fields: Any
) -> Any:
    chosen = [base.id for base in bases]
    return client.post(WORKFLOWS, json=sent(example, *chosen, **fields))


def saved(world: World, owner: Person, answer: Any) -> Workflow:
    assert answer.status_code == 201, answer.text
    made = answer.json()
    return Workflow(uuid.UUID(made["id"]), world.acme, owner, made["name"])


def step_of(example: dict[str, Any], block: str) -> dict[str, Any]:
    found: dict[str, Any] = next(step for step in example["steps"] if step["block"] == block)
    return found


def answers_to(example: dict[str, Any]) -> list[str]:
    questions = [q for step in example["steps"] for q in step.get("questions", [])]
    return ["contrat Acme" if q["kind"] == "short" else "Une longue lettre" for q in questions]


def index(world: World, example: dict[str, Any], documents: int, *, long: bool = False) -> None:
    """`documents` that the search of `example` finds, by topic or as recent ones."""
    words = f"{step_of(example, 'search')['text']} contrat Acme"
    for n in range(documents):
        parts = [f"{words} {n}, partie {p} " + "x" * 1_900 for p in range(3)]
        world.indexed_document(
            world.contrats, parts if long else [f"{words} {n}"], name=f"{n:02}.pdf"
        )


@each_example
def test_each_example_is_created_as_it_is(kb_world: World, example: dict[str, Any]) -> None:
    """AC-3 (FR-5, FR-6, FR-9): the example and one base are enough. Carole owns a private workflow
    with exactly these texts and these steps, and no default model; the journal tells its size, not
    where it comes from. She may copy the same example again, under the same name."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    for _ in range(2):
        answer = copy(carole, example, world.contrats)
        workflow = saved(world, world.carole, answer)
        detail = carole.get(f"{WORKFLOWS}/{workflow.id}").json()
        assert answer.json() == detail
        assert detail["steps"] == kept(example["steps"])
        assert (detail["name"], detail["description"]) == (example["name"], example["description"])
        assert detail["default_model_id"] is None
        assert detail["knowledge_bases"] == [{"id": str(world.contrats.id), "name": "Contrats"}]
        assert (detail["shared_with_organization"], detail["shares"]) == (False, [])
        assert entries(world)[-1] == (
            world.carole.id,
            "workflow.created",
            "success",
            "workflow",
            str(workflow.id),
            {"step_count": len(example["steps"]), "knowledge_base_count": 1},
        )
    assert names_of(world, world.carole) == [example["name"]] * 2


def test_copies_are_independent(kb_world: World) -> None:
    """AC-6 (FR-7, FR-10): Eve changes an instruction of her copy, moves a step, then deletes it.
    The copy of Carole stays as it was, and a new copy is still the example."""
    world, example = kb_world, BY_ID["letter"]
    carole, eve = (world.client_as(person, world.acme) for person in (world.carole, world.eve))
    theirs = saved(world, world.carole, copy(carole, example, world.contrats))
    mine = saved(world, world.eve, copy(eve, example, world.contrats))
    path = f"{WORKFLOWS}/{theirs.id}"
    before = (world.workflow_row(theirs), carole.get(path).json())

    ask, search, facts, approve, letter = deepcopy(example["steps"])
    letter["instructions"] = "Écris une lettre en anglais."
    steps = [ask, search, approve, facts, letter]
    answer = eve.put(
        f"{WORKFLOWS}/{mine.id}", json=sent(example, world.contrats.id, steps=steps, name="À moi")
    )
    assert (answer.status_code, answer.json()["steps"]) == (200, kept(steps))
    assert (world.workflow_row(theirs), carole.get(path).json()) == before

    assert eve.delete(f"{WORKFLOWS}/{mine.id}").status_code == 204
    assert world.workflow_row(mine) is None
    assert (world.workflow_row(theirs), carole.get(path).json()) == before
    assert copy(eve, example, world.contrats).json()["steps"] == kept(example["steps"])


def test_copy_outlives_its_example(kb_world: World) -> None:
    """AC-7 (FR-10): the texts of a copy are those of no example any more, as after a new version of
    Forge. It opens, changes and launches as before: nothing in the application reads the file of
    the examples, nor holds one of their texts."""
    world, office = kb_world, Office(kb_world, kb_world.carole)
    former = deepcopy(BY_ID["contracts"]) | {"name": "Exemple retiré", "description": "Ancien."}
    for step in former["steps"]:
        step["name"] = f"Ancien : {step['name']}"
        if "instructions" in step:
            step["instructions"] = "Une consigne d'une ancienne version."
    index(world, former, 1)
    carole = office.client(careful())
    workflow = saved(world, world.carole, copy(carole, former, world.contrats))
    path = f"{WORKFLOWS}/{workflow.id}"
    assert carole.get(path).json()["steps"] == kept(former["steps"])
    changed = sent(former, world.contrats.id, description="Encore utile.")
    assert carole.put(path, json=changed).json()["description"] == "Encore utile."
    final = to_the_end(office, carole, workflow, answers_to(former))
    assert (final["outcome"], final["incomplete"]) == ("answered", False)

    instructions = [s["instructions"] for e in EXAMPLES for s in e["steps"] if "instructions" in s]
    texts = ["examples.json", *(e["name"] for e in EXAMPLES), *instructions]
    sources = list((BACKEND_DIR / "app").rglob("*.py"))
    assert sources
    for source in sources:
        code = source.read_text(encoding="utf-8")
        assert [text for text in texts if text in code] == [], source


@each_example
def test_example_gives_no_right(kb_world: World, example: dict[str, Any]) -> None:
    """AC-9 (FR-9, FR-12): « RH » is not among the bases offered to Eve. Sent all the same, alone or
    with one she reads, it answers as a base of Globex and as one that does not exist. Saying that
    the workflow comes from an example, or adding a sixth block, is refused as for any workflow.
    Nothing is created."""
    world = kb_world
    eve = world.client_as(world.eve, world.acme)
    offered = eve.get("/api/knowledge-bases")
    assert offered.status_code == 200 and str(world.contrats.id) in offered.text
    assert str(world.rh.id) not in offered.text and world.rh.name not in offered.text

    for readable in ([], [world.contrats.id]):
        answers: list[Any] = [
            eve.post(WORKFLOWS, json=sent(example, *readable, base))
            for base in (world.rh.id, world.ventes.id, uuid.uuid4())
        ]
        assert (answers[0].status_code, answers[0].json()) == (404, KB_NOT_FOUND)
        assert snapshot(answers[0]) == snapshot(answers[1]) == snapshot(answers[2])

    invented = {"block": "send", "name": "Envoyer", "instructions": "Envoie le résultat."}
    for wrong in (
        {"example": example["id"]},
        {"steps": [*example["steps"][:-1], invented, example["steps"][-1]]},
    ):
        assert copy(eve, example, world.contrats, **wrong).status_code == 422
    assert names_of(world, world.eve) == []
    assert "workflow.created" not in [action for _, action, *_ in entries(world)]


@each_example
def test_greediest_model_stays_under_the_maximum(kb_world: World, example: dict[str, Any]) -> None:
    """AC-10 (FR-9): as many long documents as the example takes, and a model that uses all that
    each call may use, twice. Carole approves what she is shown, and the run ends with a result;
    what is billed is what is counted, and never more than what the launch announced."""
    world, model = kb_world, Greedy()
    office = Office(world, world.carole)
    index(world, example, step_of(example, "search")["max_documents"], long=True)
    carole = office.client(FakeModels(default=model))
    workflow = saved(world, world.carole, copy(carole, example, world.contrats))
    announced = carole.get(f"{WORKFLOWS}/{workflow.id}/launch").json()["max_cost_usd"]

    final = to_the_end(office, carole, workflow, answers_to(example))

    assert (final["outcome"], final["failed_step"]) == ("answered", None)
    run, spent = office.run(), sum(model.billed)
    assert run["status"] == "completed"
    assert dollars(run["max_cost_micros"]) == announced
    assert 0 < spent <= run["max_cost_micros"]
    assert (run["spent_micros"], final["cost_usd"], office.used) == (spent, dollars(spent), spent)
    approvals = sum(step["block"] == "approve" for step in example["steps"])
    (logged,) = office.journal()
    assert (logged["cost_micros"], logged["approvals"]) == (spent, approvals)


@each_example
def test_texts_reach_the_model_in_the_usual_zone(kb_world: World, example: dict[str, Any]) -> None:
    """AC-12 (FR-14): the texts of an example have no trust of their own. In each call, the system
    message is ours, whole; the instructions and the name of the step are in the zones where those
    of any creator are, escaped like them (`test_workflow_injection.py`), and so are the questions
    with their answers. What the approval says is sent to no model."""
    world, models = kb_world, careful()
    office = Office(world, world.carole)
    index(world, example, 1)
    carole = office.client(models)
    workflow = saved(world, world.carole, copy(carole, example, world.contrats))
    answers = answers_to(example)
    to_the_end(office, carole, workflow, answers)

    paid = [step for step in example["steps"] if "instructions" in step]
    assert len(models.received) == len(paid)
    asked = example["steps"][0].get("questions", [])
    for messages, step in zip(models.received, paid, strict=True):
        _, instructions, name, answered = zones_of(messages)
        assert (instructions.text or "").strip() == step["instructions"]
        assert name.text == step["name"]
        given = [(zone.get("question"), (zone.text or "").strip()) for zone in answered]
        assert given == [(q["text"], a) for q, a in zip(asked, answers, strict=True)]
        system, content = (str(message.content) for message in messages)
        assert step["instructions"] not in system and step["name"] not in system
        written = html.escape(step["instructions"], quote=True)
        assert content.count(f"<instructions>\n{written}\n</instructions>") == 1
        for approval in (s for s in example["steps"] if s["block"] == "approve"):
            assert approval["message"] not in html.unescape(content)
