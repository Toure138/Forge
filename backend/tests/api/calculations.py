"""What the API tests of the calculations share (spec 035): a file of sales, and a Mission of Carole
that adds them up."""

import re
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage

from tests.agents.missions import answer, called, prepared, task
from tests.api.analyst import GEMINI, allow, data_of, events_of
from tests.api.missions import MissionWorker, approve, desk_of, plan_of
from tests.factories import IndexedDocument, Person, World
from tests.fakes.models import FakeModels

# Ten amounts, and a cell that is none: the column is still one of numbers.
AMOUNTS = ["3A;10,10 €", "3B;20,20 €", *["3A;0,85 €"] * 8]
SALES = "\n".join(["Classe;Montant", *AMOUNTS, "3B;à voir"])
RECIPE: dict[str, Any] = {
    "title": "Total par classe",
    "operations": [
        {
            "op": "group",
            "by": ["Classe"],
            "measures": [{"measure": "sum", "column": "Montant", "name": "Total"}],
        }
    ],
}
TABLE = "| Classe | Total |\n| --- | --- |\n| 3A | 16,90 € [C3] |\n| 3B | 20,20 € [C3] |"
TASKS = [
    task("t1", "search") | {"instructions": "ventes"},
    task("t2", "table", "t1"),
    task("t3", "calculate", "t2"),
    task("t4", "write", "t3"),
]


def planned(messages: list[BaseMessage]) -> AIMessage:
    return prepared(answer(tasks=TASKS, expected_items=[{"text": "Les totaux", "form": "table"}]))


def calculating(text: str = TABLE, recipe: dict[str, Any] = RECIPE, **steps: Any) -> MissionWorker:
    given: dict[str, Any] = {
        "prepare": planned,
        "recipe": lambda _: called("Recipe", **recipe),
        "write": lambda _: f"{text}\n@1 C3",
    }
    return MissionWorker(**given | steps)


class Sales:
    """« ventes.csv », in Contrats, and the browser of Carole."""

    def __init__(self, world: World, worker: MissionWorker | None = None) -> None:
        allow(world, GEMINI)
        self.world = world
        self.file = self.add("ventes.csv", SALES)
        self.models = FakeModels(default=worker or calculating(), usage=(1_000, 100))
        self.carole = desk_of(world, self.models)
        self.mission: dict[str, Any] = {}
        self.thread = ""

    def add(self, name: str, content: str) -> IndexedDocument:
        document = self.world.indexed_document(
            self.world.contrats, ["Les ventes"], name=name, content=content.encode()
        )
        self.world.original(document)
        return document

    def change(self, content: str) -> None:
        """Another content in the place of the original; the passages stay."""
        self.world.store.path_for(self.world.acme, self.file.id).write_text(content, "utf-8")

    def events(self) -> list[tuple[str, Any]]:
        self.mission = plan_of(self.carole, self.world.contrats)
        return events_of(approve(self.carole, self.mission))

    def result(self) -> dict[str, Any]:
        events = self.events()
        assert "final" in dict(events), events[-2]
        self.thread = data_of(events, "metadata")["thread_id"]
        return data_of(events, "final")

    @property
    def path(self) -> str:
        return f"/api/missions/{self.mission['mission_id']}"

    def of(self, person: Person, organization: Any = None) -> TestClient:
        return self.world.client_as(
            person,
            organization or self.world.acme,
            models=FakeModels(),
            settings={"missions_enabled": True},
        )


def numbers_in_brackets(text: str) -> set[int]:
    return {int(n) for n in re.findall(r"\[(\d+)\]", text)}
