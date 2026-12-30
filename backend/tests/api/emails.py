"""What the API tests of the emails share (spec 041): a Mission of Carole that writes to the
students of a table, from her fake Gmail."""

import json
from typing import Any

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage

from tests.agents.missions import answer, called, prepared, task
from tests.api.analyst import GEMINI, allow, data_of, events_of, rows
from tests.api.missions import SETTINGS, MissionWorker, approve, plan_of
from tests.api.test_mail_sending_connection import CONNECTION, authorize_sending
from tests.api.test_mail_sending_setting import OFF, SETTING
from tests.conftest import DRIVE_TEST_KEY
from tests.db.conftest import set_context
from tests.factories import IndexedDocument, Person, World
from tests.fakes.gmail import SentMessage
from tests.fakes.google import FakeGoogle
from tests.fakes.models import FakeModels

ALWAYS = {"drive_token_encryption_key": DRIVE_TEST_KEY}
TASKS = [
    task("t1", "search") | {"instructions": "frais"},
    task("t2", "table", "t1"),
    task("t3", "calculate", "t2"),
    task("t4", "write", "t3"),
]
RECIPE = {
    "title": "Frais par étudiant",
    "operations": [{"op": "sort", "order": [{"column": "Nom"}]}],
}
TEXT = {
    "subject": "Vos frais",
    "text": "Bonjour {Nom},\n\nVous devez {Montant}.",
    "table": "C3",
    "address_column": "Courriel",
}
RESULT = "| Nom | Montant |\n| --- | --- |\n| Awa Diop | 120,50 € [C3] |\n@1 C3"
THREE = ["Awa Diop;awa@ecole.example;120,50 €", "Bilal Sow;bilal@ecole.example;75 €"]
WITHOUT = "Chloé Roy;;310 €"


def students(*lines: str) -> str:
    return "\n".join(["Nom;Courriel;Montant", *(lines or (*THREE, WITHOUT))])


def many(count: int) -> str:
    return students(*(f"Élève {n:03};e{n}@ecole.example;{n + 1} €" for n in range(count)))


class EmailDesk:
    """« frais.csv », in Contrats, and the browser of Carole, who may send."""

    def __init__(
        self,
        world: World,
        google: FakeGoogle,
        table: str | None = None,
        *,
        connected: bool = True,
        setting: dict[str, Any] | None = None,
        **steps: Any,
    ) -> None:
        self.world, self.google = world, google
        allow(world, GEMINI)
        self.file = self.add("frais.csv", table or students())
        self.text: dict[str, Any] = dict(TEXT)
        self.worker = MissionWorker(
            **{
                "prepare": self._plan,
                "recipe": lambda _: called("Recipe", **RECIPE),
                "write": lambda _: RESULT,
                "emails": lambda _: called("WriteEmails", **self.text),
            }
            | steps
        )
        self.models = FakeModels(default=self.worker, usage=(1_000, 100))
        self.alice, self.carole = self.browser(world.alice), self.browser(world.carole)
        self.allow(**(setting or {}))
        if connected:
            self.connect()
        self.mission = ""

    def _plan(self, messages: list[BaseMessage]) -> AIMessage:
        return prepared(answer(tasks=TASKS, emails=True))

    def browser(self, person: Person, organization: Any = None) -> TestClient:
        return self.world.client_as(
            person,
            organization or self.world.acme,
            models=self.models,
            settings=SETTINGS | ALWAYS,
        )

    def add(self, name: str, content: str) -> IndexedDocument:
        document = self.world.indexed_document(
            self.world.contrats, ["Les frais"], name=name, content=content.encode()
        )
        self.world.original(document)
        return document

    # --- what is allowed ---

    def allow(self, **setting: Any) -> None:
        body = OFF | {"mode": "any"} | setting
        assert self.alice.put(SETTING, json=body).status_code == 200

    def connect(self) -> None:
        account = self.world.google_account(self.world.carole)
        assert authorize_sending(self.carole, self.google, account) == "connected"

    def disconnect(self) -> None:
        assert self.carole.delete(CONNECTION).status_code == 204

    # --- the Mission, then its emails ---

    def final(self) -> dict[str, Any]:
        shown = plan_of(self.carole, self.world.contrats, message="Écris aux élèves")
        assert shown["emails"], shown
        self.mission = str(shown["mission_id"])
        return data_of(events_of(approve(self.carole, shown)), "final")

    def prepared(self) -> dict[str, Any]:
        """The batch of a new Mission."""
        final = self.final()
        assert final["no_emails"] is None, final
        return self.batch()

    @property
    def path(self) -> str:
        return f"/api/missions/{self.mission}/emails"

    def batch(self, client: TestClient | None = None) -> dict[str, Any]:
        response = (client or self.carole).get(self.path)
        assert response.status_code == 200, response.text
        return dict(response.json())

    def correct(self, shown: dict[str, Any], n: int, **changes: Any) -> httpx.Response:
        one = shown["emails"][n - 1]
        body = {key: one[key] for key in ("to", "subject", "text")} | changes
        return self.carole.put(
            f"{self.path}/messages/{n}", json={"version": shown["version"]} | body
        )

    def remove(self, shown: dict[str, Any], n: int) -> httpx.Response:
        return self.carole.delete(f"{self.path}/messages/{n}?version={shown['version']}")

    def confirm(self, shown: dict[str, Any], **more: Any) -> httpx.Response:
        return self.carole.post(f"{self.path}/send", json={"version": shown["version"]} | more)

    def confirmed(self, **more: Any) -> dict[str, Any]:
        response = self.confirm(self.prepared(), **more)
        assert response.status_code == 200, response.text
        return dict(response.json())

    def next(self, client: TestClient | None = None) -> httpx.Response:
        return (client or self.carole).post(f"{self.path}/next")

    def left(self) -> dict[str, Any]:
        """The browser asks for each email in turn, until nothing leaves any more."""
        while True:
            response = self.next()
            assert response.status_code == 200, response.text
            if response.json()["status"] != "sending":
                return dict(response.json())

    @property
    def delivered(self) -> list[SentMessage]:
        return self.google.gmail.delivered

    @property
    def row(self) -> dict[str, Any]:
        (found,) = [
            one
            for one in rows(self.world, "email_batches")
            if str(one["mission_id"]) == self.mission
        ]
        return found

    def write(self, statement: str, *params: Any) -> None:
        """As Carole, what no route does."""
        set_context(self.world.conn, org=self.world.acme, user=self.world.carole.id)
        self.world.conn.execute(statement, params)  # type: ignore[arg-type]
        self.world.conn.commit()

    @property
    def journal(self) -> list[dict[str, Any]]:
        """What the journal of Acme says of the batches that are over."""
        return [
            {"by": e["actor_user_id"], **e["details"]}
            for e in self.world.audit(self.world.acme)
            if e["action"] == "mail.batch_ended"
        ]

    def states(self, view: dict[str, Any] | None = None) -> list[str]:
        return [one["state"] for one in (view or self.batch())["emails"]]


def plain(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
