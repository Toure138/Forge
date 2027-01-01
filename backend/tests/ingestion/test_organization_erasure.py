"""Erasing an organization (spec 030, FR-9 to FR-15; plan P5, ADR-0025; AC-8 to AC-13): nothing
of it is left anywhere, nothing of the others moves, and whatever stops it, it goes on."""

import asyncio
import contextlib
import logging
import re
import shutil
import threading
import uuid
from collections.abc import Callable, Coroutine, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.db import tables
from app.ingestion import conversation_expiry, organization_erasure
from app.ingestion.organization_erasure import Step
from app.services.storage import OriginalStore
from tests.api.test_suspended_routes import DELETION, schedule
from tests.conftest import connect_test_database, create_test_worker_engine
from tests.db.conftest import (
    NOW,
    SPENDING_MONTH,
    TwoOrgs,
    insert,
    org_row,
    set_context,
    suspend,
    two_orgs,
)
from tests.factories import World
from tests.fakes.reader import FakeReader
from tests.ingestion.conftest import worker_session
from tests.ingestion.test_worker import records

Rows = dict[str, list[str]]
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
TRACES = "erased_organizations"

__all__ = ["two_orgs"]  # the fixture of `tests/db`, used here


@contextlib.contextmanager
def without_rls() -> Iterator[psycopg.Connection]:
    """The owner of the tables, whom no policy filters, for this block only (rolled back)."""
    with connect_test_database("TEST_DATABASE_OWNER_URL") as conn:
        for name in tables_of(conn):
            conn.execute(
                sql.SQL("ALTER TABLE {} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(name))
            )
        yield conn
        conn.rollback()


def tables_of(conn: psycopg.Connection) -> list[str]:
    found = conn.execute(
        "SELECT relname FROM pg_class WHERE relkind = 'r'"
        " AND relnamespace = 'public'::regnamespace ORDER BY relname"
    ).fetchall()
    return [name for (name,) in found]


def everything(where: str = "", *params: Any) -> Rows:
    """Every row of every table of the database, seen by a role or not."""
    with without_rls() as conn:
        names = tables_of(conn)
        if where:
            owned = {t.name for t in tables.metadata.tables.values() if "organization_id" in t.c}
            names = [name for name in names if name in owned]
        return {
            name: sorted(
                text
                for (text,) in conn.execute(
                    sql.SQL("SELECT t::text FROM {} t " + where).format(sql.Identifier(name)),
                    params,
                ).fetchall()
            )
            for name in names
        }


def give_tools(org: uuid.UUID, person: uuid.UUID) -> None:
    """What `two_orgs` does not write (spec 024): a server, a tool, a confirmation to give."""
    server, conversation = uuid.uuid4(), uuid.uuid4()
    with connect_test_database("TEST_DATABASE_URL") as conn:
        set_context(conn, org=org, user=person)
        named = {"organization_id": org, "name": "Outils"}
        address = {"url": "https://tools.example.test/mcp", "host": "tools.example.test"}
        dates = {"created_at": NOW, "updated_at": NOW}
        insert(conn, "tool_servers", {"id": server, "level": "standard"} | named | address | dates)
        described = {"server_id": server, "description": "Read", "read_at": NOW}
        shape = {"input_schema_text": '{"type":"object"}', "fingerprint": "a" * 64}
        insert(conn, "tool_server_tools", named | described | shape)
        talk = {"id": conversation, "agent_name": "assistant", "tool_server_id": server}
        row = org_row("conversations", org, person, had_tool_server=True, **talk)
        insert(conn, "conversations", row)
        asked = {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": person,
            "conversation_id": conversation,
            "server_id": server,
            "tool_name": "read",
            "tool_call_id": "call",
            "fingerprint": "a" * 64,
            "arguments_digest": "b" * 64,
            "status": "pending",
            "created_at": NOW,
            "expires_at": NOW + timedelta(hours=1),
        }
        insert(conn, "tool_confirmations", asked)
        give_own_account(conn, org, person)


def give_own_account(conn: psycopg.Connection, org: uuid.UUID, person: uuid.UUID) -> None:
    """A server where each person has their own account (spec 056), connected and connecting."""
    server = uuid.uuid4()
    of_server = {"organization_id": org, "server_id": server}
    address = {"url": "https://own.example.test/mcp", "host": "own.example.test"}
    dates = {"created_at": NOW, "updated_at": NOW}
    named = {"id": server, "organization_id": org, "name": "Comptes", "level": "standard"}
    insert(conn, "tool_servers", named | address | dates | {"sign_in": "person"})
    login = {
        "issuer": "https://login.example.test",
        "resource": address["url"],
        "authorization_url": "https://login.example.test/authorize",
        "token_url": "https://login.example.test/token",
        "scopes": "",
        "says_issuer": False,
        "client_id": "fictional",
        "auth_method": "none",
        "created_at": NOW,
    }
    insert(conn, "tool_server_logins", of_server | login)
    connection = {
        "user_id": person,
        "connection_id": uuid.uuid4(),
        "tokens_ciphertext": b"fictional",
        "status": "connected",
        "granted_at": NOW,
        "updated_at": NOW,
    }
    insert(conn, "tool_server_connections", of_server | connection)
    authorization = {
        "token_hash": uuid.uuid4().bytes,
        "user_id": person,
        "session_token_hash": b"fictional",
        "state": "fictional",
        "code_verifier": "fictional",
        "created_at": NOW,
        "expires_at": NOW + timedelta(minutes=10),
    }
    insert(conn, "tool_server_authorizations", of_server | authorization)


@pytest.fixture
def store(tmp_path: Path) -> OriginalStore:
    return OriginalStore(tmp_path / "originals", tmp_path / "staging", sleep=lambda _: None)


def give_originals(store: OriginalStore, *orgs: uuid.UUID) -> None:
    for org in orgs:
        for _ in range(2):
            staged = store.new_staging_path()
            staged.write_bytes(b"%PDF- a fictional original")
            store.put_from_staging(staged, org, uuid.uuid4())


def with_worker[T](work: Callable[[AsyncEngine], Coroutine[Any, Any, T]]) -> T:
    async def run() -> T:
        engine = create_test_worker_engine(poolclass=NullPool)
        try:
            return await work(engine)
        finally:
            await engine.dispose()

    return asyncio.run(run(), loop_factory=selector_loop_factory)


def erase(
    store: OriginalStore, now: datetime, *, most: int = 200, skip: tuple[uuid.UUID, ...] = ()
) -> list[Step]:
    """The steps of a worker, until there is nothing to do, or `most` of them."""

    async def work(engine: AsyncEngine) -> list[Step]:
        steps: list[Step] = []
        passed_over = list(skip)
        while len(steps) < most:
            step = await organization_erasure.next_step(engine, store, now=now, skip=passed_over)
            if step is None:
                return steps
            steps.append(step)
            if step.outcome in ("locked", "failed"):
                passed_over.append(step.organization_id)
        return steps

    return with_worker(work)


def endings(steps: list[Step]) -> list[tuple[uuid.UUID, str]]:
    return [(step.organization_id, step.outcome) for step in steps if step.outcome != "going_on"]


@pytest.fixture
def condemned(two_orgs: TwoOrgs, pg_app: psycopg.Connection, store: OriginalStore) -> datetime:
    """Acme with at least one row of every table that belongs to an organization, and two files,
    like Globex; its deletion is asked. The date of its erasure."""
    give_tools(two_orgs.acme, two_orgs.alice)
    give_tools(two_orgs.globex, two_orgs.gina)
    give_originals(store, two_orgs.acme, two_orgs.globex)
    with connect_test_database("TEST_DATABASE_OWNER_URL") as owner:
        insert(owner, "platform_spending", {"month": SPENDING_MONTH, "used_micros": 5_000})
    return suspend(pg_app, two_orgs.acme, two_orgs.alice)


def test_nothing_is_left(two_orgs: TwoOrgs, condemned: datetime, store: OriginalStore) -> None:
    """AC-9, AC-10: a table added later without its row here, or without its erasure, fails."""
    of_acme = everything("WHERE t.organization_id = %s", two_orgs.acme)
    assert [name for name, rows in of_acme.items() if not rows] == []
    before = everything()
    others = {
        name: [row for row in rows if str(two_orgs.acme) not in row or name == "users"]
        for name, rows in before.items()
    }

    assert endings(erase(store, condemned)) == [(two_orgs.acme, "erased")]

    after = everything()
    (trace,) = after.pop(TRACES)
    assert others.pop(TRACES) == []
    assert after == others  # Globex, the accounts, their connections, the month of the platform
    kept = "\n".join(row for rows in after.values() for row in rows)
    known = set(UUID.findall("\n".join(row for rows in of_acme.values() for row in rows)))
    of_others = set(UUID.findall("\n".join(row for rows in others.values() for row in rows)))
    assert len(known - of_others) > 30
    assert [found for found in known - of_others if found in kept] == []
    assert not (store.root / str(two_orgs.acme)).exists()
    assert len(list((store.root / str(two_orgs.globex)).iterdir())) == 2
    # AC-12: who, when, and nothing else.
    assert str(two_orgs.acme) in trace and str(two_orgs.alice) in trace
    assert trace.count(",") == 3


def test_not_before_its_date(two_orgs: TwoOrgs, condemned: datetime, store: OriginalStore) -> None:
    """AC-8."""
    before = everything()
    assert erase(store, condemned - timedelta(seconds=1)) == []
    assert everything() == before


@pytest.mark.parametrize("first", ["the cancellation", "the erasure"])
def test_cancelling_and_erasing_together(world: World, first: str) -> None:
    """AC-8: two connections, and two clocks that do not agree. One wins, whole."""
    assert world.store is not None
    due = schedule(world)  # the API still believes that the date is ahead
    alice = world.client_as(world.alice, world.acme)
    if first == "the cancellation":
        with connect_test_database("TEST_DATABASE_URL") as api:
            set_context(api, org=world.acme, user=world.alice.id)
            api.execute("SELECT 1 FROM organizations FOR NO KEY UPDATE")
            assert erase(world.store, due) == []  # passed over, not waited for
        assert alice.delete(DELETION).status_code == 204
        assert erase(world.store, due) == []
        assert len(world.roles(world.acme)) == 4
        return
    answers: list[int] = []
    with connect_test_database("TEST_DATABASE_WORKER_URL") as worker:
        worker.execute("SELECT * FROM app_erase_organization(%s, '{}')", (due,))
        cancelling = threading.Thread(
            target=lambda: answers.append(alice.delete(DELETION).status_code)
        )
        cancelling.start()
        cancelling.join(0.5)
        assert answers == []  # it waits for the batch
        worker.commit()
    cancelling.join(10)
    assert answers == [404]
    assert endings(erase(world.store, due)) == [(world.acme, "erased")]


@pytest.mark.parametrize("stopped", ["between_batches", "locked_file", "database_down"])
def test_resumes_after(
    two_orgs: TwoOrgs,
    condemned: datetime,
    store: OriginalStore,
    monkeypatch: pytest.MonkeyPatch,
    stopped: str,
) -> None:
    """AC-11: never called finished before it is, and finished the next time."""
    if stopped == "between_batches":
        assert endings(erase(store, condemned, most=5)) == []
    elif stopped == "locked_file":

        def in_use(path: Path) -> None:
            raise PermissionError("in use")

        monkeypatch.setattr(shutil, "rmtree", in_use)
        assert endings(erase(store, condemned)) == [(two_orgs.acme, "locked")]
        monkeypatch.undo()
    else:

        async def nobody() -> None:
            engine = create_async_engine(
                "postgresql+psycopg://nobody@127.0.0.1:1/none", connect_args={"connect_timeout": 2}
            )
            with pytest.raises(OperationalError):
                await organization_erasure.next_step(engine, store, now=condemned, skip=[])
            await engine.dispose()

        asyncio.run(nobody(), loop_factory=selector_loop_factory)
    assert everything()[TRACES] == []
    assert endings(erase(store, condemned)) == [(two_orgs.acme, "erased")]
    assert len(everything()[TRACES]) == 1


@pytest.mark.parametrize("held", ["knowledge_bases", "organizations"])
def test_a_forgotten_table_stops_the_erasure(
    two_orgs: TwoOrgs,
    condemned: datetime,
    store: OriginalStore,
    pg_app: psycopg.Connection,
    pg_owner: psycopg.Connection,
    held: str,
) -> None:
    """FR-14: a table that the erasure does not know refuses the end, and is told by its code; the
    next organization is erased all the same."""
    suspend(pg_app, two_orgs.globex, two_orgs.gina, at=NOW + timedelta(hours=1))
    target = two_orgs.acme_kb if held == "knowledge_bases" else two_orgs.acme
    pg_owner.execute(f"CREATE TABLE forgotten (id uuid REFERENCES {held} (id))")
    pg_owner.execute("ALTER TABLE forgotten DISABLE ROW LEVEL SECURITY")
    pg_owner.execute(f"ALTER TABLE {held} NO FORCE ROW LEVEL SECURITY")
    pg_owner.execute("INSERT INTO forgotten VALUES (%s)", (target,))
    pg_owner.execute(f"ALTER TABLE {held} FORCE ROW LEVEL SECURITY")
    pg_owner.commit()
    try:
        steps = erase(store, condemned + timedelta(days=1))
        assert endings(steps) == [(two_orgs.acme, "failed"), (two_orgs.globex, "erased")]
        assert [step.sqlstate for step in steps if step.outcome == "failed"] == ["23503"]
        (trace,) = everything()[TRACES]
        assert str(two_orgs.globex) in trace
    finally:
        pg_owner.execute("DROP TABLE forgotten")
        pg_owner.commit()


def test_the_worker_erases_and_tells_no_name(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-12: the pass of the worker, the trace, forgotten after a year, and the logs."""
    caplog.set_level(logging.DEBUG)
    name = "ZebraOrganization"
    world.execute(world.acme, "UPDATE organizations SET name = %s WHERE id = %s", name, world.acme)
    due = schedule(world)
    with worker_session(world, reader=FakeReader({})) as session:
        world.clock.advance(days=14)
        session.run(session.worker.erasure_pass())
        (told,) = records(caplog, "organization_erased")
        assert told.getMessage() == f"organization_erased organization_id={world.acme}"
        assert len(everything()[TRACES]) == 1
        world.clock.advance(days=365)
        session.run(session.worker.erasure_pass())
        assert everything()[TRACES] == []
    assert due <= world.now
    said = "\n".join(record.getMessage() for record in caplog.records)
    assert name not in said and world.alice.email not in said


def test_retention_goes_on(two_orgs: TwoOrgs, condemned: datetime, store: OriginalStore) -> None:
    """AC-13 (FR-9): a conversation whose time is over goes before the organization does."""
    days = 5
    assert everything("WHERE t.organization_id = %s", two_orgs.acme)["conversations"]

    async def expire(engine: AsyncEngine) -> int:
        return await conversation_expiry.expire_batch(
            engine, now=NOW + timedelta(days=days + 1), retention_days=days
        )

    assert with_worker(expire) > 0
    assert everything("WHERE t.organization_id = %s", two_orgs.acme)["conversations"] == []
    assert condemned > NOW + timedelta(days=days + 1)
