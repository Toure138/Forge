"""A Mission on the mail, the calendar and an external tool, through the API (spec 044): Google and
the server do not exist. `play` answers for the person while the stream runs."""

import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import httpx
from fastapi.testclient import TestClient

from tests.agents.missions import answer, called, prepared, task
from tests.api.analyst import CLAUDE, GEMINI, allow, events_of, rows
from tests.api.missions import SETTINGS, MissionWorker, Step, approve, plan_of
from tests.api.test_calendar_connection import authorize_calendar
from tests.api.test_calendar_setting import SETTING as CALENDAR_SETTING
from tests.api.test_mail_connection import authorize_mail
from tests.api.test_mail_setting import SETTING as MAIL_SETTING
from tests.api.test_tool_server_admin import INPUT, SERVERS
from tests.conftest import DRIVE_TEST_KEY
from tests.factories import Person, World
from tests.fakes.calendar import FakeEvent
from tests.fakes.gmail import GmailMessage
from tests.fakes.google import FakeGoogle
from tests.fakes.mcp_server import HOST, FakeMcpServer
from tests.fakes.models import FakeModels
from tests.fakes.resolver import FakeResolver

ARGUMENTS = {
    "type": "object",
    "properties": {"client": {"type": "string"}},
    "required": ["client"],
}
READS = {"name": "read_orders", "description": "Lit les commandes", "inputSchema": ARGUMENTS}
ACTS = {"name": "create_order", "description": "Crée une commande", "inputSchema": ARGUMENTS}
# The models of the organization: with, or without, one for what is confidential.
MODELS = {True: [CLAUDE], False: [GEMINI]}
CALL = '{"client":"Durand"}'

MAIL = [
    task("t1", "mail", words="facture", recent_days=30, max_documents=5),
    task("t2", "read", "t1"),
    task("t3", "write", "t2"),
]
CALENDAR = [
    task("t1", "calendar", words="point", period="next_7", max_documents=5),
    task("t2", "read", "t1"),
    task("t3", "write", "t2"),
]
TOOL = [
    task("t1", "tool", tool="read_orders", calls=[CALL]),
    task("t2", "read", "t1"),
    task("t3", "write", "t2"),
]
# What the person does while the Mission waits: an answer to give, "silence", or anything that
# gives the answer.
Given = dict[str, Any] | str | Callable[[], dict[str, Any]]


def tools_by_name(tasks: Sequence[dict[str, Any]], messages: Any) -> list[dict[str, Any]]:
    """`tasks`, each tool given by the number that the prompt gives to this name."""
    numbers = dict(
        (name, number)
        for number, name in re.findall(
            r'<tool number="(x\d+)"[^>]* name="(\w+)"', str(messages[1].content)
        )
    )
    return [
        one | {"tool": numbers.get(one["tool"], "x99")} if one.get("tool") else one for one in tasks
    ]


class ServiceDesk:
    def __init__(
        self, world: World, google: FakeGoogle, *, confidential_model: bool = False, **steps: Step
    ) -> None:
        self.world, self.google = world, google
        allow(world, *MODELS[confidential_model], confidential=[CLAUDE] * confidential_model)
        self.server = FakeMcpServer(pages=[[READS, ACTS]])
        self.tasks: list[dict[str, Any]] = MAIL
        self._played: tuple[str, Person | None] = ("", None)
        self.more: dict[str, Any] = {}  # of the answer that proposes the plan
        self.worker = MissionWorker(**{"prepare": self._plan, "calls": _calls} | steps)
        self.models = FakeModels(default=self.worker, usage=(1_000, 100))
        self.alice = self.browser(world.alice)
        self.carole = self.browser(world.carole)

    def _plan(self, messages: Any) -> Any:
        return prepared(answer(tasks=tools_by_name(self.tasks, messages)) | self.more)

    def browser(self, person: Person, **settings: Any) -> TestClient:
        given = {"mcp_allowed_hosts": [HOST], "drive_token_encryption_key": DRIVE_TEST_KEY}
        client = self.world.client_as(
            person, self.world.acme, models=self.models, settings=SETTINGS | given | settings
        )
        service = client.app.state.tool_servers  # type: ignore[attr-defined]
        service.resolver, service.transport_factory = FakeResolver(), self.server.transport
        return client

    # --- what is open ---

    def open_mail(
        self, *subjects: str, mode: str = "standard", person: Person | None = None
    ) -> None:
        """The mail of `person` (Carole), with these emails."""
        world, whose = self.world, person or self.world.carole
        self.set_mail(mode)
        account = world.google_account(whose)
        client = self.carole if person is None else self.browser(whose)
        assert authorize_mail(client, self.google, account) == "connected"
        for n, subject in enumerate(subjects):
            message = GmailMessage(
                f"private-id-{whose.email[:3]}-{n}",
                world.now,
                f"sender-{n}@example.test",
                subject,
                f"facture : {subject} à trente jours",
            )
            self.google.gmail.add(account, message)

    def set_mail(self, mode: str) -> None:
        assert self.alice.put(MAIL_SETTING, json={"mode": mode}).status_code == 200

    def open_calendar(self, *titles: str, mode: str = "standard") -> None:
        world = self.world
        self.set_calendar(mode)
        account = world.google_account(world.carole)
        assert authorize_calendar(self.carole, self.google, account) == "connected"
        start = world.now.replace(minute=0, second=0, microsecond=0)
        for n, title in enumerate(titles):
            event = FakeEvent(
                f"rawid{n}",
                start + timedelta(days=n + 1),
                summary=title,
                description=f"point : {title}, salle verte",
            )
            self.google.calendar.add(account, event)

    def set_calendar(self, mode: str) -> None:
        assert self.alice.put(CALENDAR_SETTING, json={"mode": mode}).status_code == 200

    def open_server(self, level: str = "standard", name: str = "Gestion") -> str:
        """An external server, with a tool that reads and one that acts."""
        made = self.alice.post(SERVERS, json=INPUT | {"name": name, "level": level})
        assert made.status_code == 201, made.text
        server = made.json()
        for tool in server["tools"]:
            kind = "action" if tool["name"] == "create_order" else "read"
            body = {"open": True, "kind": kind, "fingerprint": tool["fingerprint"]}
            path = f"{SERVERS}/{server['id']}/tools/{tool['name']}"
            assert self.alice.put(path, json=body).status_code == 200
        return str(server["id"])

    # --- a Mission ---

    def plan(self, *, message: str = "Compare mes factures", **body: Any) -> dict[str, Any]:
        return plan_of(self.carole, self.world.contrats, message=message, **body)

    def play(
        self,
        *answers: Given,
        mission: dict[str, Any] | None = None,
        person: Person | None = None,
    ) -> list[Any]:
        """The Mission, its person giving `answers` in order. Its events. `person`: somebody else
        than Carole."""
        browser = self.carole if person is None else self.browser(person)
        shown = mission or self.plan()
        self._played = str(shown["mission_id"]), person
        with ThreadPoolExecutor(1) as pool:
            running = pool.submit(approve, browser, shown)
            try:
                self._answer(browser, shown, running, answers, person)
            except BaseException:
                # The Mission would wait for ever: the clock is not that of the wall.
                while not running.done():
                    self.world.clock.advance(minutes=11)
                    time.sleep(0.05)
                raise
            return events_of(running.result(timeout=60))

    def _answer(
        self,
        browser: TestClient,
        shown: dict[str, Any],
        running: Future[httpx.Response],
        answers: Sequence[Given],
        person: Person | None,
    ) -> None:
        asked = ""
        for given in answers:
            asked = self._asked(shown, running, asked, person)
            if given == "silence":
                self.world.clock.advance(minutes=11)
                continue
            said = given() if callable(given) else given
            assert isinstance(said, dict)
            path = f"/api/missions/{shown['mission_id']}/sending"
            response = browser.post(path, json={"sending_id": asked} | said)
            assert response.status_code == 204, response.text

    def _asked(
        self,
        shown: dict[str, Any],
        running: Future[httpx.Response],
        last: str,
        person: Person | None,
    ) -> str:
        until = time.monotonic() + 20
        while time.monotonic() < until:
            row = next(
                r
                for r in rows(self.world, "missions", person)
                if str(r["id"]) == shown["mission_id"]
            )
            if row["sending"] and row["sending"]["id"] != last:
                assert set(row["sending"]) == {"id"}  # never what is asked
                return str(row["sending"]["id"])
            if running.done():
                raise AssertionError(running.result().text)
            time.sleep(0.02)
        raise AssertionError("nothing was asked")

    @property
    def row(self) -> dict[str, Any]:
        """The row of the last Mission played."""
        mission, person = self._played
        return next(r for r in rows(self.world, "missions", person) if str(r["id"]) == mission)

    @property
    def calls(self) -> list[dict[str, Any]]:
        """The arguments that reached the external server."""
        return [
            payload["params"]["arguments"]
            for _, payload in self.server.requests
            if payload["method"] == "tools/call"
        ]

    @property
    def emails_read(self) -> list[str]:
        """The text of these emails was asked for."""
        return [
            request.url.path.rsplit("/", 1)[-1]
            for request in self.google.gmail.requests
            if request.url.params.get("format") == "full"
        ]


def _calls(messages: Any) -> Any:
    return called("ProposedCalls", calls=[CALL])


YES: dict[str, Any] = {"agreed": True}
NO: dict[str, Any] = {"agreed": False}
