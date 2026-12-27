"""What the API tests of the runs of a workflow share (spec 018, T013 to T026): the person's side of
a launch and of an approval, and what the database, the accounts and the journal then say.

Eve, a Member of Acme, reads « Contrats ». Its default model is `google_genai:gemini-test`: with
`USAGE`, a call costs `COST` (`tests/api/spending.py`)."""

import uuid
from collections.abc import Sequence
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services.spending import MICROS_PER_DOLLAR
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import GEMINI, Page, allow, rows
from tests.api.spending import USAGE
from tests.conftest import connect_test_database, create_test_app
from tests.factories import KnowledgeBase, Person, Workflow, World
from tests.fakes.models import FakeModels

WORKFLOWS = "/api/workflows"
RUNS = "/api/workflow-runs"


class Office:
    def __init__(self, world: World, person: Person | None = None) -> None:
        self.world = world
        self._key = (person or world.eve).key
        allow(world, GEMINI)

    @property
    def person(self) -> Person:
        """With the session of the moment (`world.renew_sessions`)."""
        return self.world.people[self._key]

    # --- asking ---

    def workflow(
        self, steps: Sequence[dict[str, Any]], *bases: KnowledgeBase, **fields: Any
    ) -> Workflow:
        bases = bases or (self.world.contrats,)
        return self.world.workflow(self.person, list(bases), steps=steps, **fields)

    def client(self, models: FakeModels | None = None, **more: Any) -> TestClient:
        return self.world.client_as(self.person, self.world.acme, models=models, **more)

    def app(self, models: FakeModels, **settings: Any) -> FastAPI:
        world = self.world
        return create_test_app(
            world.clock,
            world.fake_google,
            models=models,
            embedder=world.embedder,
            drive=world.fake_drive,
            **settings,
        )

    def agreed(
        self,
        client: TestClient,
        workflow: Workflow,
        answers: Sequence[str] = (),
        model_id: str | None = None,
    ) -> dict[str, Any]:
        """What the screen sends, once the person has seen what the launch announces."""
        params = {} if model_id is None else {"model_id": model_id}
        shown = client.get(f"{WORKFLOWS}/{workflow.id}/launch", params=params)
        assert shown.status_code == 200, shown.text
        return {
            "model_id": shown.json()["model"]["id"],
            "fingerprint": shown.json()["fingerprint"],
            "answers": list(answers),
        }

    def launch(
        self, client: TestClient, workflow: Workflow, answers: Sequence[str] = ()
    ) -> httpx.Response:
        body = self.agreed(client, workflow, answers)
        return client.post(f"{WORKFLOWS}/{workflow.id}/runs", json=body)

    def page(
        self,
        app: FastAPI,
        workflow: Workflow,
        answers: Sequence[str] = (),
        **options: Any,
    ) -> Page:
        """The page about to launch `workflow` on `app`."""
        body = self.agreed(self.client(), workflow, answers)
        path = f"{WORKFLOWS}/{workflow.id}/runs"
        return Page(app, self.world, path, body, person=self.person, **options)

    def post(self, app: FastAPI, path: str, body: dict[str, Any] | None = None) -> Page:
        """Any other request of the person, on the same application."""
        return Page(app, self.world, path, body, person=self.person)

    # --- what is written ---

    def nothing_left_to_end(self) -> None:
        """The last step of a pass of the worker: no run is left to end, and those of deleted
        workflows, whose end is written, are erased."""
        with connect_test_database("TEST_DATABASE_WORKER_URL") as worker:
            query = "SELECT * FROM app_expire_workflow_run(%s, 0)"
            assert worker.execute(query, (self.world.now,)).fetchall() == []

    def runs(self) -> list[dict[str, Any]]:
        return rows(self.world, "workflow_runs", self.person)

    def run(self) -> dict[str, Any]:
        (found,) = self.runs()
        return found

    def reservations(self) -> list[tuple[int, int | None]]:
        """(set aside, real cost or None), in the order they were made; at the same time, those that
        are settled first, then the largest, then the cheapest."""
        found = rows(self.world, "spending_reservations", self.person)
        found.sort(
            key=lambda row: (
                row["created_at"],
                row["spent_micros"] is None,
                -row["amount_micros"],
                row["spent_micros"],
            )
        )
        return [(row["amount_micros"], row["spent_micros"]) for row in found]

    @property
    def used(self) -> int:
        """What is counted for the person this month, set aside included."""
        return self.world.spending(self.world.acme).get(self.person.id, 0)

    def journal(self, action: str = "workflow.run") -> list[dict[str, Any]]:
        return [
            {"outcome": e["outcome"], "target_id": e["target_id"], **e["details"]}
            for e in self.world.audit(self.world.acme)
            if e["action"] == action
        ]


def entry(
    office: Office, workflow: Workflow, run_id: str | uuid.UUID, result: str, **details: Any
) -> dict[str, Any]:
    """The whole entry of a run in the journal (FR-35); its usage is given by each test."""
    steps = office.world.workflow_row(workflow)
    assert steps is not None
    done = result in ("completed", "empty", "refused")
    return {
        "outcome": "success" if done else "error",
        "target_id": str(workflow.id),
        "user_id": str(office.person.id),
        "run_id": str(run_id),
        "model_id": GEMINI,
        "provider": "google_genai",
        "blocks": ",".join(step["block"] for step in steps["steps"]),
        "result": result,
        "source": "bases",
        "limits": "",
        "approvals": 0,
        **details,
    }


def usage(calls: int) -> dict[str, Any]:
    """The counters of `calls` finished calls."""
    return {
        "model_calls": calls,
        "input_tokens": calls * USAGE[0],
        "output_tokens": calls * USAGE[1],
        "cost_micros": calls * (USAGE[0] + 2 * USAGE[1]),
    }


def careful(**options: Any) -> FakeModels:
    """A model that notes and cites everything it is given."""
    return FakeModels(default=writer, usage=USAGE, **options)


def dollars(micros: int) -> float:
    return micros / MICROS_PER_DOLLAR
