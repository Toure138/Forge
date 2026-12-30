"""The sheet of the support access (spec 031, FR-9, FR-10; AC-7, AC-8): the causes and exact
numbers, and never a word of the organization but its own name."""

import re
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import ModelConnectionError
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from app.services import support as service
from tests.api.test_model_choice import run
from tests.api.test_model_rules import CLAUDE, GEMINI, set_rules
from tests.conftest import connect_test_database
from tests.db.conftest import (
    NOW,
    TwoOrgs,
    insert,
    insert_support_request,
    org_row,
    set_context,
    two_orgs,
)
from tests.factories import World
from tests.fakes.clock import FakeClock
from tests.fakes.google import FakeGoogle
from tests.fakes.models import FakeModels
from tests.support import PARTS, Support

__all__ = ["two_orgs"]  # the fixture of `tests/db`, used here


def test_the_causes_and_exact_numbers(drive_world: World) -> None:
    """AC-7."""
    world = drive_world
    world.document(world.contrats, "a.pdf", "error", "password_protected")
    world.document(world.contrats, "b.pdf", "error", "password_protected")
    world.document(world.contrats, "c.pdf", "error", "no_text")
    world.document(world.contrats, "d.pdf", "indexed")
    world.document(world.contrats, "e.pdf")
    world.document(world.ventes, "other.pdf", "error", "unreadable")
    synced = world.now - timedelta(days=2)
    world.mount(
        world.contrats,
        world.drive.shared_folder,
        world.carole,
        state="suspended",
        suspension_reason="holder_not_editor",
        suspended_at=world.now,
        purge_at=world.now + timedelta(days=30),
        last_success_at=synced,
    )
    world.clock.advance(minutes=1)
    world.mount(world.contrats, world.drive.archives, world.carole)
    set_rules(world, world.acme, [CLAUDE, GEMINI], CLAUDE)
    models = FakeModels(by_model={GEMINI: ModelConnectionError("zebra refused"), CLAUDE: ["Oui."]})
    carole = world.client_as(world.carole, world.acme, models=models)
    run(carole, "Bonjour", mode="stream", model_id=GEMINI)
    assert run(carole, "Bonjour", model_id=CLAUDE).status_code == 200
    spent = sum(world.spending(world.acme).values())
    assert spent > 0

    support = Support(world)
    request, omar = support.opened(), support.operator()

    def part(name: str) -> dict[str, Any]:
        answer = support.sheet(request, name, by=omar)
        assert answer.status_code == 200, answer.text
        sheet: dict[str, Any] = answer.json()
        assert sheet.pop("part") == name
        return sheet

    bases = part("documents")["bases"]
    assert [b.pop("number") for b in bases] == [1, 2]
    assert sorted(bases, key=lambda b: len(b["statuses"])) == [
        {"statuses": {}, "reasons": {}},
        {
            "statuses": {"error": 3, "indexed": 1, "pending": 1},
            "reasons": {"password_protected": 2, "no_text": 1},
        },
    ]
    assert part("drive")["folders"] == [
        {
            "number": 1,
            "state": "suspended",
            "last_success_at": synced.isoformat().replace("+00:00", "Z"),
            "reason": "holder_not_editor",
        },
        {"number": 2, "state": "active", "last_success_at": None, "reason": None},
    ]
    (failure,) = part("errors")["errors"]
    assert {k: v for k, v in failure.items() if k != "occurred_at"} == {
        "agent": "assistant",
        "model_id": GEMINI,
        "reason": "connection",
    }
    assert part("spending") == {"month": "2026-11-01", "used_micros": spent}
    assert part("organization")["members"] == {"owner": 1, "admin": 1, "member": 3, "guest": 1}
    settings = part("settings")
    assert settings["allowed_model_ids"] == [CLAUDE, GEMINI]
    assert (settings["mail_access"], settings["copilot_access"]) == ("off", "off")


def test_the_errors_are_the_last_hundred_of_thirty_days(world: World) -> None:
    def fail(count: int, **details: Any) -> None:
        with connect_test_database("TEST_DATABASE_URL") as conn:
            set_context(conn, org=world.acme, user=world.alice.id)
            for _ in range(count):
                values = {
                    "occurred_at": world.now,
                    "action": "agent.run",
                    "target_type": "agent",
                    "target_id": "rag",
                    "outcome": "error",
                    "details": Jsonb(details),
                }
                row = org_row("audit_events", world.acme, world.alice.id, **values)
                insert(conn, "audit_events", row)

    fail(3, result="too_old")
    world.clock.advance(days=30)
    world.renew_sessions()
    fail(20, result="overflow")
    fail(100, result="internal_error")
    support = Support(world)
    errors = support.sheet(support.opened(), "errors").json()["errors"]
    assert [e["reason"] for e in errors] == ["internal_error"] * 100


# --- AC-8 ---

# Written by hand: every field of FR-9, and no other.
FIELDS = {
    "organization": {"part", "name", "created_at", "members", "members.owner"},
    "settings": {
        "part",
        "allowed_model_ids",
        "default_model_id",
        "confidential_model_ids",
        "organization_limit_micros",
        "member_limit_micros",
        "guest_limit_micros",
        "result_export_enabled",
        "result_files_enabled",
        "mail_access",
        "calendar_access",
        "mail_sending",
        "copilot_access",
        "copilot_acts",
        "web_enabled",
    },
    "documents": {
        "part",
        "bases",
        "bases.number",
        "bases.statuses",
        "bases.statuses.pending",
        "bases.reasons",
    },
    "drive": {
        "part",
        "folders",
        "folders.number",
        "folders.state",
        "folders.last_success_at",
        "folders.reason",
    },
    "errors": {
        "part",
        "errors",
        "errors.occurred_at",
        "errors.agent",
        "errors.model_id",
        "errors.reason",
    },
    "spending": {"part", "month", "used_micros"},
}
DATE = re.compile(r"\d{4}-\d{2}-\d{2}([T ].*)?")
WITNESS = "Zébra parle à lynx@acme.example"


def fields(value: Any, path: str = "") -> set[str]:
    if isinstance(value, dict):
        below = {k: fields(v, f"{path}{k}.") for k, v in value.items()}
        return {f"{path}{k}" for k in value} | set().union(*below.values(), set())
    if isinstance(value, list):
        return set().union(*(fields(v, path) for v in value), set())
    return set()


def texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        if not DATE.fullmatch(value):
            yield value
    elif isinstance(value, dict | list):
        for below in value.values() if isinstance(value, dict) else value:
            yield from texts(below)


def every_text_of_the_database() -> set[str]:
    """Each text and each identifier of each row, of every table, seen without any policy."""
    found: set[str] = set()
    with connect_test_database("TEST_DATABASE_OWNER_URL") as owner:
        names = [
            name
            for (name,) in owner.execute(
                "SELECT relname FROM pg_class WHERE relkind = 'r'"
                " AND relnamespace = 'public'::regnamespace"
            )
        ]
        for name in names:
            owner.execute(f"ALTER TABLE {name} NO FORCE ROW LEVEL SECURITY")
            for (row,) in owner.execute(f"SELECT to_jsonb(t) FROM {name} t").fetchall():
                found |= set(texts(row))
        owner.rollback()
    return found


@pytest.fixture
def omar(
    two_orgs: TwoOrgs, clock: FakeClock, fake_google: FakeGoogle
) -> Iterator[tuple[TestClient, str]]:
    """Omar, with an access to the Acme of `two_orgs`: a row of every table, whose log tells
    failures with a text where only codes are expected."""
    with connect_test_database("TEST_DATABASE_URL") as conn:
        world = World(clock, fake_google, conn)
        support = Support(world)
        set_context(conn, org=two_orgs.acme, user=two_orgs.alice)
        agent = str(uuid.uuid4())
        for target, details in (
            (agent, {"model_id": WITNESS, "result": WITNESS}),
            (WITNESS, {"category": "Clé refusée : sk-zebra", "model_id": "anthropic: zebra"}),
            ("rag", {"model_id": CLAUDE, "result": "provider_error", "note": WITNESS}),
        ):
            values = {
                "action": "agent.run",
                "target_type": "agent",
                "target_id": target,
                "outcome": "error",
                "details": Jsonb(details),
            }
            row = org_row("audit_events", two_orgs.acme, two_orgs.alice, **values)
            insert(conn, "audit_events", row)
        conn.commit()
        request = insert_support_request(
            two_orgs.acme,
            support.omar.id,
            status="open",
            decided_at=NOW,
            decided_by=two_orgs.alice,
        )
        try:
            yield support.operator(), str(request)
        finally:
            world.close()


def test_the_sheet_is_a_closed_list(
    two_orgs: TwoOrgs, omar: tuple[TestClient, str], pg_app: psycopg.Connection
) -> None:
    client, request = omar
    sheets = {
        part: client.get(f"/api/support/requests/{request}/sheet/{part}").json() for part in PARTS
    }
    assert {part: fields(sheet) for part, sheet in sheets.items()} == FIELDS

    shown = set(texts([{k: v for k, v in s.items() if k != "part"} for s in sheets.values()]))
    models = {CLAUDE, sheets["settings"]["default_model_id"]}
    assert shown == {"Acme", "off", "active", "rag", "configured", "provider_error"} | models
    # The names of the fields aside, nothing the database holds is said but these.
    held = every_text_of_the_database()
    assert len(held) > 150 and WITNESS in held and str(two_orgs.alice) in held
    said = "\n".join(shown)
    assert {text for text in held - shown if len(text) >= 8 and text in said} <= {"anthropic"}


@pytest.mark.parametrize("part", PARTS)
def test_an_unexpected_field_is_never_shown(omar: tuple[TestClient, str], part: str) -> None:
    client, request = omar
    sheet = client.get(f"/api/support/requests/{request}/sheet/{part}").json()
    assert service._SHEETS.validate_python(sheet)
    with pytest.raises(ValidationError):
        service._SHEETS.validate_python(sheet | {"instructions": WITNESS})
