"""What the API tests of the spending limits share (spec 013): one way to ask any agent, limits that
are reached, and what the accounts then say.

`google_genai:gemini-test` costs 1 $ per million tokens read and 2 $ written: with `USAGE`, a call
costs `COST`; before it leaves, at least `OUTPUT` is set aside.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import spending
from tests.api.analyst import allow
from tests.api.test_conversations import conversations_of
from tests.conftest import connect_test_database
from tests.db.conftest import set_context
from tests.factories import Agent, KnowledgeBase, Person, World

GEMINI = "google_genai:gemini-test"
LOCAL = "ollama:local-test"
USAGE = (1_000, 50)
COST = 1_100
OUTPUT = 32_000  # 16 000 tokens written
REACHED = 10_000  # a limit under the cost of any call
QUESTION = "Quel est le délai de préavis ?"
AGENT_ERROR = {"code": "agent_error", "message": "The agent encountered an error."}


class Desk:
    """Eve, a Member who reads « Contrats », and every way to ask an agent there. Acme allows a
    paid model, its default, and a free one."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.person: Person = world.eve
        self.shared: Agent = world.agent(
            world.carole, [world.contrats], shared_with=[world.eve], instructions="Sois bref."
        )
        allow(world, GEMINI, LOCAL)

    def path(self, agent: str, mode: str) -> str:
        if agent == "configured":
            return f"/api/configured-agents/{self.shared.id}/{mode}"
        return f"/api/agents/{agent}/{mode}"

    def body(self, agent: str, message: str = QUESTION, **more: Any) -> dict[str, Any]:
        body = {"message": message, **more}
        if agent in ("rag", "analyst") and "thread_id" not in body:
            body.setdefault("knowledge_base_ids", [str(self.world.contrats.id)])
        return body

    def ask(
        self,
        client: TestClient,
        agent: str,
        mode: str = "stream",
        message: str = QUESTION,
        *,
        bases: list[KnowledgeBase] | None = None,
        **more: Any,
    ) -> httpx.Response:
        if bases is not None:
            more["knowledge_base_ids"] = [str(kb.id) for kb in bases]
        return client.post(self.path(agent, mode), json=self.body(agent, message, **more))

    def reach(self, limit: str) -> dict[str, Any]:
        """Lower `limit` under the cost of any call; the settings of the next application."""
        match limit:
            case "person":
                self.world.set_spending_limits(self.world.acme, member=REACHED)
            case "organization":
                self.world.set_spending_limits(self.world.acme, organization=REACHED)
            case "platform":
                return {"platform_monthly_cap_usd": REACHED / spending.MICROS_PER_DOLLAR}
        return {}

    def refusal(self, limit: str, *, free: bool = True) -> dict[str, Any]:
        """The whole answer to a message that a limit refuses: no amount (FR-17, FR-20)."""
        month = spending.spending_month(self.world.now)
        return {
            "code": "spending_limit_reached",
            "message": "The spending limit of the month is reached.",
            "spending": {
                "limit": limit,
                "renews_on": spending.renewal_date(month).isoformat(),
                "free_model_available": free,
            },
        }

    # --- what is counted ---

    @property
    def used(self) -> dict[uuid.UUID, int]:
        return self.world.spending(self.world.acme)

    def reservations(self, person: Person | None = None) -> list[tuple[int, int | None]]:
        """(set aside, real cost or None) of each reservation of `person`, by amount (the clock
        of the tests stands still: they have no order in time)."""
        set_context(self.world.conn, org=self.world.acme, user=(person or self.person).id)
        rows = self.world.conn.execute(
            "SELECT amount_micros, spent_micros FROM spending_reservations"
            " ORDER BY amount_micros, spent_micros"
        ).fetchall()
        self.world.conn.commit()
        return [(amount, spent) for amount, spent in rows]

    def conversations(self) -> list[Any]:
        return [row["id"] for row in conversations_of(self.world, self.world.acme, self.person)]

    def last_run(self) -> dict[str, Any]:
        return [e for e in self.world.audit(self.world.acme) if e["action"] == "agent.run"][-1]


def spend(
    world: World, org: uuid.UUID, person: Person, micros: int, *, month: date | None = None
) -> None:
    """`person` used `micros` more in `org`, in `month` (now by default)."""
    set_context(world.conn, org=org, user=person.id)
    world.conn.execute(
        "INSERT INTO person_spending AS p (organization_id, user_id, month, used_micros)"
        " VALUES (%s, %s, %s, %s) ON CONFLICT (organization_id, user_id, month)"
        " DO UPDATE SET used_micros = p.used_micros + EXCLUDED.used_micros",
        (org, person.id, month or spending.spending_month(world.now), micros),
    )
    world.conn.commit()


def set_aside(
    world: World,
    org: uuid.UUID,
    person: Person,
    micros: int,
    *,
    month: date | None = None,
    lifetime: timedelta = spending.CALL_LIFETIME,
) -> None:
    """A call of `person` is running: `micros` counted, not settled yet."""
    month = month or spending.spending_month(world.now)
    spend(world, org, person, micros, month=month)
    set_context(world.conn, org=org, user=person.id)
    world.conn.execute(
        "INSERT INTO spending_reservations (id, organization_id, user_id, month, amount_micros,"
        " created_at, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (uuid.uuid4(), org, person.id, month, micros, world.now, world.now + lifetime),
    )
    world.conn.commit()


@contextmanager
def unavailable_account(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The turn of the platform is held by someone who never ends: no account answers in time."""
    monkeypatch.setattr(spending, "LOCK_TIMEOUT_MS", 100)
    month = spending.spending_month(world.now)
    count = "SELECT app_count_platform_spending(%s, 0, NULL)"
    with connect_test_database("TEST_DATABASE_URL") as other:
        other.execute(count, (month,))
        other.commit()
        other.execute(count, (month,))
        yield
        other.rollback()
