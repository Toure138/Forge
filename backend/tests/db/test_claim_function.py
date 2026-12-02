"""`app_claim_ingestion_job` (spec 004, plan P1, migration 0004): the only way for the worker to
reserve an ingestion job across organizations.

The worker (`forge_worker`) calls it WITHOUT an organization context; the function runs as its
owner `forge_dispatcher`, whose only policy is on `ingestion_jobs`. It never reads the database
clock: `p_now` comes from the worker's injected clock, so every date here is far from the real
`now()` (2031).
"""

import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import errors

from tests.conftest import connect_test_database
from tests.db.conftest import insert, insert_user, org_row, set_context

T0 = datetime(2031, 1, 1, 12, 0, tzinfo=UTC)  # far from the database clock
LEASE_SECONDS = 120  # INGESTION_LEASE_SECONDS
MAX_ATTEMPTS = 3  # INGESTION_MAX_ATTEMPTS
CLAIM = (
    "SELECT job_id, organization_id, document_id, attempts, lease_token "
    "FROM app_claim_ingestion_job(%s, %s, %s)"
)


@dataclass(frozen=True)
class Claimed:
    job_id: uuid.UUID
    organization_id: uuid.UUID
    document_id: uuid.UUID
    attempts: int
    lease_token: uuid.UUID


def claim(conn: psycopg.Connection, now: datetime) -> Claimed | None:
    row = conn.execute(CLAIM, (now, LEASE_SECONDS, MAX_ATTEMPTS)).fetchone()
    return Claimed(*row) if row else None


@dataclass
class Queue:
    """Acme and Globex, one base each; `add_job` enqueues a document and its job, as the API does
    (forge_app, under the organization's context, in one transaction)."""

    acme: uuid.UUID
    globex: uuid.UUID
    users: dict[uuid.UUID, uuid.UUID]
    bases: dict[uuid.UUID, uuid.UUID]

    def add_job(
        self,
        org: uuid.UUID,
        created_at: datetime,
        *,
        attempts: int = 0,
        lease_expires_at: datetime | None = None,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        user = self.users[org]
        document = org_row("documents", org, user, knowledge_base_id=self.bases[org])
        job = org_row(
            "ingestion_jobs",
            org,
            user,
            document_id=document["id"],
            created_at=created_at,
            attempts=attempts,
            lease_token=None if lease_expires_at is None else uuid.uuid4(),
            lease_expires_at=lease_expires_at,
        )
        with connect_test_database("TEST_DATABASE_URL") as conn:
            set_context(conn, org=org, user=user)
            insert(conn, "documents", document)
            insert(conn, "ingestion_jobs", job)
        return job["id"], document["id"]

    def lease_of(self, org: uuid.UUID, job: uuid.UUID) -> tuple[Any, ...]:
        """(attempts, lease_token, lease_expires_at), read by the worker under `org`'s context."""
        with connect_test_database("TEST_DATABASE_WORKER_URL") as conn:
            set_context(conn, org=org)
            row = conn.execute(
                "SELECT attempts, lease_token, lease_expires_at FROM ingestion_jobs WHERE id = %s",
                (job,),
            ).fetchone()
        assert row is not None
        return tuple(row)


@pytest.fixture
def queue(clean_db: None) -> Queue:
    acme, globex = uuid.uuid4(), uuid.uuid4()
    users: dict[uuid.UUID, uuid.UUID] = {}
    bases: dict[uuid.UUID, uuid.UUID] = {}
    with connect_test_database("TEST_DATABASE_URL") as conn:
        for org, name in ((acme, "Alice"), (globex, "Gina")):
            users[org] = insert_user(conn, name)
            conn.commit()
            set_context(conn, org=org, user=users[org])
            for table in ("organizations", "memberships", "knowledge_bases"):
                row = org_row(table, org, users[org])
                if table == "knowledge_bases":
                    bases[org] = row["id"]
                insert(conn, table, row)
            conn.commit()
    return Queue(acme, globex, users, bases)


@pytest.fixture
def pg_worker_autocommit(pg_worker: psycopg.Connection) -> psycopg.Connection:
    """The worker's connection, each claim committed at once (as the worker loop does)."""
    pg_worker.autocommit = True
    return pg_worker


def test_claims_oldest_free_job_with_lease_from_given_now(
    queue: Queue, pg_worker_autocommit: psycopg.Connection
) -> None:
    """Oldest free job first (created_at, then id), across organizations; a job under a running
    lease is skipped, a job whose lease expired is free again. The lease is `p_now` + the given
    seconds, with a new token; `attempts` counts the reservations."""
    acme, globex = queue.acme, queue.globex
    busy, _ = queue.add_job(
        acme, T0 - timedelta(hours=2), lease_expires_at=T0 + timedelta(minutes=5)
    )
    oldest_free, oldest_document = queue.add_job(globex, T0 - timedelta(hours=1))
    expired, _ = queue.add_job(
        acme, T0 - timedelta(minutes=30), attempts=1, lease_expires_at=T0 - timedelta(seconds=1)
    )
    newest, _ = queue.add_job(acme, T0)
    worker = pg_worker_autocommit

    # Without a context, the worker sees no job at all: only the function reaches them.
    assert worker.execute("SELECT count(*) FROM ingestion_jobs").fetchone() == (0,)

    first = claim(worker, T0)
    assert first is not None
    assert (first.job_id, first.organization_id, first.document_id, first.attempts) == (
        oldest_free,
        globex,
        oldest_document,
        1,
    )
    assert queue.lease_of(globex, oldest_free) == (
        1,
        first.lease_token,
        T0 + timedelta(seconds=LEASE_SECONDS),
    )

    second = claim(worker, T0)
    assert second is not None
    assert (second.job_id, second.attempts) == (expired, 2)
    third = claim(worker, T0)
    assert third is not None
    assert (third.job_id, third.attempts) == (newest, 1)
    assert claim(worker, T0) is None  # `busy` is still leased
    assert queue.lease_of(acme, busy)[0] == 0
    tokens = {first.lease_token, second.lease_token, third.lease_token}
    assert len(tokens) == 3


def test_concurrent_claims_never_return_same_job(queue: Queue) -> None:
    """FOR UPDATE SKIP LOCKED: a job reserved by an open transaction is skipped at once (no
    waiting), and concurrent workers never get the same job."""
    jobs = {queue.add_job(queue.acme, T0 + timedelta(seconds=i))[0] for i in range(2)}
    with (
        connect_test_database("TEST_DATABASE_WORKER_URL") as a,
        connect_test_database("TEST_DATABASE_WORKER_URL") as b,
    ):
        # B must never wait for A's row lock: a wait fails the test after 2 s.
        b.execute("SET lock_timeout = '2s'")
        b.commit()
        first = claim(a, T0 + timedelta(minutes=1))  # A's transaction stays open
        second = claim(b, T0 + timedelta(minutes=1))
        assert first is not None and second is not None
        assert {first.job_id, second.job_id} == jobs
        assert claim(b, T0 + timedelta(minutes=1)) is None
        a.commit()
        b.commit()

    # Two workers draining a queue of 40 jobs at the same time, while the two jobs above are
    # still leased (until T0 + 1 min + the lease).
    many = {
        queue.add_job(org, T0 + timedelta(hours=1, seconds=i))[0]
        for i, org in enumerate([queue.acme, queue.globex] * 20)
    }
    claimed: dict[str, list[Claimed]] = {"a": [], "b": []}
    start = threading.Barrier(2)

    def drain(name: str) -> None:
        with connect_test_database("TEST_DATABASE_WORKER_URL") as conn:
            conn.autocommit = True
            start.wait()
            while (job := claim(conn, T0 + timedelta(minutes=2))) is not None:
                claimed[name].append(job)

    threads = [threading.Thread(target=drain, args=(name,)) for name in claimed]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    all_claims = claimed["a"] + claimed["b"]
    assert len(all_claims) == len(many)
    assert {job.job_id for job in all_claims} == many  # each job once, none twice
    assert {job.attempts for job in all_claims} == {1}


def test_expired_lease_is_reclaimed_and_attempts_increase(
    queue: Queue, pg_worker_autocommit: psycopg.Connection
) -> None:
    """FR-29: a job whose worker stopped keeps its lease until it expires (strictly after
    `p_now` + lease), then is reserved again with `attempts` + 1 and a new token; the old token no
    longer renews the lease."""
    job, _ = queue.add_job(queue.globex, T0)
    worker = pg_worker_autocommit

    first = claim(worker, T0)
    assert first is not None and (first.job_id, first.attempts) == (job, 1)
    for elapsed in (60, LEASE_SECONDS):
        assert claim(worker, T0 + timedelta(seconds=elapsed)) is None, elapsed

    again = claim(worker, T0 + timedelta(seconds=LEASE_SECONDS + 1))
    assert again is not None
    assert (again.job_id, again.attempts) == (job, 2)
    assert again.lease_token != first.lease_token

    # Renewal (worker, under the job's organization): the stale token matches no row.
    renew = "UPDATE ingestion_jobs SET lease_expires_at = %s WHERE id = %s AND lease_token = %s"
    with connect_test_database("TEST_DATABASE_WORKER_URL") as conn:
        set_context(conn, org=queue.globex)
        later = T0 + timedelta(minutes=5)
        assert conn.execute(renew, (later, job, first.lease_token)).rowcount == 0
        assert conn.execute(renew, (later, job, again.lease_token)).rowcount == 1


def test_returns_identifiers_only(
    queue: Queue, pg_worker_autocommit: psycopg.Connection, pg_owner: psycopg.Connection
) -> None:
    """The function returns identifiers and counters, never a document's name or content, and
    reads no table but `ingestion_jobs`."""
    queue.add_job(queue.acme, T0)
    cursor = pg_worker_autocommit.execute(
        "SELECT * FROM app_claim_ingestion_job(%s, %s, %s)", (T0, LEASE_SECONDS, MAX_ATTEMPTS)
    )
    assert cursor.description is not None
    assert [column.name for column in cursor.description] == [
        "job_id",
        "organization_id",
        "document_id",
        "attempts",
        "lease_token",
    ]
    assert len(cursor.fetchall()) == 1

    result, source = pg_owner.execute(
        "SELECT pg_get_function_result(p.oid), p.prosrc FROM pg_proc p "
        "WHERE p.proname = 'app_claim_ingestion_job'"
    ).fetchone()  # type: ignore[misc]
    assert result == (
        "TABLE(job_id uuid, organization_id uuid, document_id uuid, attempts integer, "
        "lease_token uuid)"
    )
    for other_table in ("documents", "chunks", "knowledge_bases", "organizations", "users"):
        assert other_table not in source, other_table
    assert "now()" not in source.lower() and "current_timestamp" not in source.lower()


def test_api_role_cannot_claim(queue: Queue, pg_app: psycopg.Connection) -> None:
    """P16: the API (forge_app) can enqueue a job but neither reserve nor read one."""
    queue.add_job(queue.acme, T0)
    with pytest.raises(errors.InsufficientPrivilege, match="app_claim_ingestion_job"):
        claim(pg_app, T0)
    pg_app.rollback()
    set_context(pg_app, org=queue.acme)
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        pg_app.execute("SELECT id FROM ingestion_jobs")
    pg_app.rollback()
