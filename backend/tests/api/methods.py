"""What the API tests of the methods share (spec 039): a Mission of Carole that worked, on
« Contrats », and the method that she makes from it."""

from collections.abc import Sequence
from typing import Any

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage
from psycopg.types.json import Jsonb

from app.schemas.methods import Method, Variable
from tests.agents.missions import THREE, answer, approved, prepared
from tests.api.analyst import data_of, events_of
from tests.api.missions import approve, desk_of, plan_of, working
from tests.factories import KnowledgeBase, Person, Workflow, World
from tests.fakes.models import FakeModels

METHODS = "/api/methods"
REQUEST = "Prépare les relances des impayés de mars, au-dessus de 500 €"
PASSAGE = "Le locataire verse chaque mois un loyer de mille deux cents euros à son bailleur"
# What Forge knows how to recognize, written in the instructions of the plan (FR-4).
WITNESSES = (
    "Bail Zorglub.pdf",
    "https://interne.exemple.fr/dossier",
    "jean@zorglub.fr",
    "1 250 €",
    "chaque mois un loyer de mille deux cents euros",
)
MONTH = {"name": "mois", "question": "Quel mois ?"}


def private(_: list[BaseMessage]) -> AIMessage:
    """A plan whose instructions hold every witness, and what the person asked for."""
    tasks = [
        THREE[0] | {"instructions": "loyer mars"},
        THREE[1] | {"instructions": f"Noter {', '.join(WITNESSES)}, au-dessus de 500 € en 2026"},
        THREE[2] | {"instructions": "Écrire la relance de mars"},
    ]
    return prepared(answer(tasks=tasks))


def models_of(**steps: Any) -> FakeModels:
    return working(**({"prepare": private} | steps))


def finished(client: TestClient, *bases: KnowledgeBase, **body: Any) -> str:
    """A Mission approved, over and complete: its id."""
    mission = plan_of(client, *bases, message=REQUEST, **body)
    final = data_of(events_of(approve(client, mission)), "final")
    assert final["ending"] == "complete", final
    return str(mission["mission_id"])


def a_mission(world: World, **steps: Any) -> tuple[TestClient, str]:
    world.indexed_document(world.contrats, [PASSAGE], name="Bail Zorglub.pdf")
    carole = desk_of(world, models_of(**steps))
    return carole, finished(carole, world.contrats)


def draft(client: TestClient, mission_id: str) -> dict[str, Any]:
    response = client.get(f"{METHODS}/draft", params={"mission_id": mission_id})
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def texts(shown: dict[str, Any], **changed: Any) -> dict[str, Any]:
    """What the editor sends back, from a draft or from a method; `month`: in place of « mars »."""
    month = changed.pop("month", True)

    def written(text: str) -> str:
        return text.replace("mars", "{{mois}}") if month else text

    body: dict[str, Any] = {
        "name": "Relances",
        "description": "",
        "goal": written(shown["goal"]),
        "deliverable": written(shown["deliverable"]),
        "constraints": [written(text) for text in shown["constraints"]],
        "tasks": [
            {
                "name": written(task["name"]),
                "instructions": written(task["instructions"]),
                "expected": written(task["expected"]),
                "knowledge_base_ids": [base["id"] for base in task["knowledge_bases"]],
            }
            for task in shown["tasks"]
        ],
        "expected_items": shown["expected_items"],
        "variables": [MONTH] if month else [],
    }
    return body | changed


def make(client: TestClient, mission_id: str, **changed: Any) -> dict[str, Any]:
    """The method « Relances » of the person."""
    body = texts(draft(client, mission_id), **changed)
    response = client.post(METHODS, json=body | {"mission_id": mission_id, "confirmed": True})
    assert response.status_code == 201, response.text
    found: dict[str, Any] = response.json()
    return found


def stored(
    world: World,
    owner: Person,
    *kbs: KnowledgeBase,
    tasks: Sequence[tuple[str, Sequence[int]]] = (("search", ()), ("read", (0,)), ("write", (1,))),
    **more: Any,
) -> Workflow:
    """A method of `owner` that asks « Quel mois ? », without any Mission before it."""
    plan = approved(*tasks, bases=kbs, items=["Les préavis de {{mois}}"])
    first, *others = plan.tasks
    searched = first.model_copy(update={"instructions": "préavis {{mois}}"})
    method = Method(
        plan=plan.model_copy(update={"tasks": (searched, *others)}),
        variables=(Variable(name="mois", question="Quel mois ?"),),
        confidential=False,
    )
    kept = world.workflow(owner, kbs, **({"name": "Relances"} | more))
    world.execute(
        kept.organization_id,
        "UPDATE workflows SET steps = '[]', method = %s WHERE id = %s",
        Jsonb(method.model_dump(mode="json")),
        kept.id,
    )
    return kept


def launch(client: TestClient, method: Workflow, *answers: str, **more: Any) -> httpx.Response:
    body = {"answers": list(answers or ["mars"])} | more
    return client.post(f"{METHODS}/{method.id}/launch", json=body)


def launched(client: TestClient, method: Workflow, *answers: str) -> dict[str, Any]:
    """The Mission that waits for the approval."""
    response = launch(client, method, *answers)
    assert response.status_code == 201, response.text
    view: dict[str, Any] = client.get(f"/api/missions/{response.json()['mission_id']}").json()
    return view
