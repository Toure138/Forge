"""What the API tests of the rules share (spec 045): a method of Carole that writes to the students
of a table, two batches that she sent herself, and the third one that waits on her screen."""

from typing import Any

import httpx
from fastapi.testclient import TestClient

from tests.api.analyst import data_of, events_of, rows
from tests.api.emails import EmailDesk
from tests.api.methods import METHODS, texts
from tests.api.missions import approve
from tests.factories import World
from tests.fakes.google import FakeGoogle

RULES = "/api/email-rules"
SETTING = "/api/organization/mail-rules"
PLACES = [{"name": "Nom", "kind": "name"}, {"name": "Montant", "kind": "number"}]
TERMS: dict[str, Any] = {
    "subject": "Vos frais",
    "text": "Bonjour {Nom},\n\nVous devez {Montant}.",
    "places": PLACES,
    "per_sending": 10,
    "per_day": 20,
    "every_days": 7,
    "days": 60,
}


class RuleDesk(EmailDesk):
    """`method`: made from the first Mission of Carole."""

    def __init__(
        self,
        world: World,
        google: FakeGoogle,
        table: str | None = None,
        *,
        to_whom: str = "",
        **more: Any,
    ) -> None:
        super().__init__(world, google, table, **more)
        self.prepared()
        shown = self.carole.get(f"{METHODS}/draft", params={"mission_id": self.mission}).json()
        body = texts(shown, month=False) | {"mission_id": self.mission, "confirmed": True}
        self.answers: list[str] = []
        if to_whom:  # the method asks for the addresses each time
            self.answers = [to_whom]
            body["variables"] = [{"name": "eleves", "question": "À qui ?"}]
            body["tasks"][-1]["instructions"] = "Écrire à {{eleves}}"
        made = self.carole.post(METHODS, json=body)
        assert made.status_code == 201, made.text
        self.method = str(made.json()["id"])
        assert self.alice.put(SETTING, json={"allowed": True}).status_code == 200

    def launch(self, client: TestClient | None = None) -> dict[str, Any]:
        """The method again; `mission` is this one."""
        client = client or self.carole
        response = client.post(f"{METHODS}/{self.method}/launch", json={"answers": self.answers})
        assert response.status_code == 201, response.text
        shown = client.get(f"/api/missions/{response.json()['mission_id']}").json()
        self.mission = str(shown["mission_id"])
        return data_of(events_of(approve(client, shown)), "final")

    def by_hand(self) -> dict[str, Any]:
        """A launch whose emails the person sends with a click."""
        assert self.launch()["no_emails"] is None
        response = self.confirm(self.batch())
        assert response.status_code == 200, response.text
        return self.left()

    def third(self) -> dict[str, Any]:
        """Two batches sent by hand, then ten days later the one that waits; signed in again."""
        for _ in range(2):
            assert self.by_hand()["status"] == "finished"
        self.world.clock.advance(days=10)
        self.sign_in()
        self.launch()
        return self.batch()

    def sign_in(self) -> None:
        self.world.renew_sessions()
        self.alice, self.carole = self.browser(self.world.alice), self.browser(self.world.carole)

    def new_table(self, *lines: str, header: str = "Nom;Courriel;Montant") -> None:
        """« frais.csv » again, with other rows: another document, of the same name."""
        self.world.execute(self.world.acme, "DELETE FROM documents WHERE id = %s", self.file.id)
        self.file = self.add("frais.csv", "\n".join([header, *lines]))

    # --- the rule ---

    def terms(self, **changes: Any) -> dict[str, Any]:
        return TERMS | {"mission_id": self.mission, "version": self.batch()["version"]} | changes

    def draft(self) -> httpx.Response:
        return self.carole.get(f"{RULES}/draft", params={"mission_id": self.mission})

    def trial(self, **changes: Any) -> httpx.Response:
        return self.carole.post(f"{RULES}/trial", json=self.terms(**changes))

    def activate(self, **changes: Any) -> httpx.Response:
        digest = changes.pop("digest", None) or self.trial(**changes).json()["digest"]
        return self.carole.post(RULES, json=self.terms(**changes) | {"digest": digest})

    def activated(self, **changes: Any) -> dict[str, Any]:
        """The rule, active, and ten days more: the next launch may write to everybody."""
        self.third()
        response = self.activate(**changes)
        assert response.status_code == 201, response.text
        self.world.clock.advance(days=10)
        self.sign_in()
        return dict(response.json())

    def rule(self) -> dict[str, Any]:
        """The last one of Carole."""
        found = self.carole.get(RULES)
        assert found.status_code == 200, found.text
        return dict(max(found.json()["rules"], key=lambda one: one["created_at"]))

    def rule_batch(self) -> dict[str, Any]:
        response = self.carole.get(self.path, params={"by_rule": True})
        assert response.status_code == 200, response.text
        return dict(response.json())

    def next_by_rule(self) -> httpx.Response:
        return self.carole.post(f"{self.path}/next", params={"by_rule": True})

    def left_by_rule(self) -> dict[str, Any]:
        """The page asks for each email in turn, without a click."""
        while True:
            response = self.next_by_rule()
            assert response.status_code == 200, response.text
            if response.json()["status"] != "sending":
                return dict(response.json())

    def batches(self) -> list[dict[str, Any]]:
        return [
            one
            for one in rows(self.world, "email_batches")
            if str(one["mission_id"]) == self.mission
        ]

    def told(self) -> list[dict[str, Any]]:
        """What the journal of Acme says of the rules."""
        return [
            {"action": e["action"], **{k: v for k, v in e["details"].items() if k != "rule_id"}}
            for e in self.world.audit(self.world.acme)
            if e["action"].startswith("mail.rule_")
        ]
