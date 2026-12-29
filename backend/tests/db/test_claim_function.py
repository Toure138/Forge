"""`app_claim_ingestion_job` (spec 004, plan P1, migration 0004; redefined by 0006 to wait for a
deferred job's `available_at`) and `app_claim_drive_mount` (spec 006, plan P5, migration 0006):
the only ways for the worker to reserve an ingestion job, or a mounted Drive folder to
synchronize or purge, across organizations.

The worker (`forge_worker`) calls it WITHOUT an organization context; the function runs as its
owner `forge_dispatcher`, whose only policy is on `ingestion_jobs`. It never reads the database
clock: `p_now` comes from the worker's injected clock, so every date here is far from the real
`now()` (2031).
"""

import re
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import errors

from tests.conftest import connect_test_database
from tests.db.conftest import insert, insert_user, org_row, set_context, suspend

DRIVE_LEASE_SECONDS = 120  # DRIVE_SYNC_LEASE_SECONDS
CLAIM_MOUNT = (
    "SELECT mount_id, organization_id, lease_token, purpose FROM app_claim_drive_mount(%s, %s)"
)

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


def test_content_precedes_an_older_context_job(
    queue: "Queue", pg_worker_autocommit: psycopg.Connection
) -> None:
    refresh, _ = queue.add_job(queue.acme, T0 - timedelta(hours=1))
    content, _ = queue.add_job(queue.globex, T0)
    with connect_test_database("TEST_DATABASE_WORKER_URL") as conn:
        set_context(conn, org=queue.acme)
        conn.execute("UPDATE ingestion_jobs SET kind = 'context' WHERE id = %s", (refresh,))
    sql = "SELECT job_id, kind FROM app_claim_ingestion_job(%s, %s, %s)"
    args = (T0, LEASE_SECONDS, MAX_ATTEMPTS)
    assert pg_worker_autocommit.execute(sql, args).fetchone() == (content, "content")
    assert pg_worker_autocommit.execute(sql, args).fetchone() == (refresh, "context")
    assert pg_worker_autocommit.execute(sql, args).fetchone() is None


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
        available_at: datetime | None = None,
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
        ) | {"available_at": available_at}
        with connect_test_database("TEST_DATABASE_URL") as conn:
            set_context(conn, org=org, user=user)
            insert(conn, "documents", document)
            insert(conn, "ingestion_jobs", job)
        return job["id"], document["id"]

    def add_mount(self, org: uuid.UUID, **overrides: Any) -> uuid.UUID:
        """A mounted Drive folder of `org`'s base, as the API creates it (forge_app, under the
        organization's context); by default due at no time (no request, next sync tomorrow)."""
        user = self.users[org]
        mount = (
            org_row(
                "drive_mounts",
                org,
                user,
                knowledge_base_id=self.bases[org],
                sync_requested_at=None,
                next_sync_at=T0 + timedelta(days=1),
            )
            | overrides
        )
        with connect_test_database("TEST_DATABASE_URL") as conn:
            set_context(conn, org=org, user=user)
            insert(conn, "drive_mounts", mount)
        return mount["id"]

    def mount_lease_of(self, org: uuid.UUID, mount: uuid.UUID) -> tuple[Any, ...]:
        """(sync_lease_token, sync_lease_expires_at), read by the worker under `org`."""
        with connect_test_database("TEST_DATABASE_WORKER_URL") as conn:
            set_context(conn, org=org)
            row = conn.execute(
                "SELECT sync_lease_token, sync_lease_expires_at FROM drive_mounts WHERE id = %s",
                (mount,),
            ).fetchone()
        assert row is not None
        return tuple(row)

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
        "kind",  # spec 011: a closed type (`content` or `context`), never a content
    ]
    assert len(cursor.fetchall()) == 1

    result, source = pg_owner.execute(
        "SELECT pg_get_function_result(p.oid), p.prosrc FROM pg_proc p "
        "WHERE p.proname = 'app_claim_ingestion_job'"
    ).fetchone()  # type: ignore[misc]
    assert result == (
        "TABLE(job_id uuid, organization_id uuid, document_id uuid, attempts integer, "
        "lease_token uuid, kind text)"
    )
    for other_table in ("documents", "chunks", "knowledge_bases", "users"):
        assert other_table not in source, other_table
    assert re.findall(r"\bo\.(\w+)", source) == ["id", "deletion_due_at"]  # of organizations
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


# --- Spec 006 (migration 0006): deferred jobs ------------------------------------------------


def test_claim_ingestion_job_waits_for_available_at(
    queue: Queue, pg_worker_autocommit: psycopg.Connection
) -> None:
    """Plan P8: a job deferred after a failure of Google (`available_at` in the future) is
    skipped, even if it is the oldest, until `p_now` reaches `available_at`; a job without
    `available_at` is available at once."""
    deferred, _ = queue.add_job(
        queue.acme, T0 - timedelta(hours=1), available_at=T0 + timedelta(minutes=5)
    )
    ready, _ = queue.add_job(queue.globex, T0)
    worker = pg_worker_autocommit

    first = claim(worker, T0)
    assert first is not None and first.job_id == ready
    # `ready` is under its lease (until T0 + 120 s): only the deferred job could be claimed.
    assert claim(worker, T0 + timedelta(seconds=LEASE_SECONDS)) is None
    again = claim(worker, T0 + timedelta(minutes=5))  # the oldest: the deferred one, now
    assert again is not None and (again.job_id, again.attempts) == (deferred, 1)


# --- Spec 006 (migration 0006): `app_claim_drive_mount` ---------------------------------------


@dataclass(frozen=True)
class ClaimedMount:
    mount_id: uuid.UUID
    organization_id: uuid.UUID
    lease_token: uuid.UUID
    purpose: str


def claim_mount(conn: psycopg.Connection, now: datetime) -> ClaimedMount | None:
    row = conn.execute(CLAIM_MOUNT, (now, DRIVE_LEASE_SECONDS)).fetchone()
    return ClaimedMount(*row) if row else None


def suspension(purge_at: datetime) -> dict[str, Any]:
    return {
        "state": "suspended",
        "suspension_reason": "holder_not_editor",
        "suspended_at": purge_at - timedelta(days=30),
        "purge_at": purge_at,
    }


MINUTE = timedelta(minutes=1)
# Each case: the mount's columns, then the purpose it is claimed for at T0 (None: not due).
MOUNT_CASES: dict[str, tuple[dict[str, Any], str | None]] = {
    # A manual request (FR-26), or the first synchronization of a new mount.
    "demande": ({"sync_requested_at": T0 - MINUTE}, "sync"),
    # The nightly hour reached (FR-18), and not yet reached.
    "heure_atteinte": ({"next_sync_at": T0}, "sync"),
    "heure_pas_atteinte": ({"next_sync_at": T0 + timedelta(seconds=1)}, None),
    # Delayed after a failure of Google (FR-27): neither a request nor the hour passes before.
    "retarde": (
        {"sync_requested_at": T0 - MINUTE, "next_sync_at": T0, "delayed_until": T0 + MINUTE},
        None,
    ),
    "retard_fini": ({"sync_requested_at": T0 - MINUTE, "delayed_until": T0}, "sync"),
    # A lease running (another worker synchronizes it), then expired (that worker stopped).
    "bail_tenu": (
        {
            "sync_requested_at": T0 - MINUTE,
            "sync_lease_token": uuid.uuid4(),
            "sync_lease_expires_at": T0 + MINUTE,
        },
        None,
    ),
    "bail_expire": (
        {
            "sync_requested_at": T0 - MINUTE,
            "sync_lease_token": uuid.uuid4(),
            "sync_lease_expires_at": T0 - timedelta(seconds=1),
        },
        "sync",
    ),
    # Suspended: still synchronized at its hour, to see whether its cause disappeared (FR-17).
    "suspendu": (suspension(T0 + timedelta(days=29)) | {"next_sync_at": T0}, "sync"),
    "suspendu_pas_du": (suspension(T0 + timedelta(days=29)), None),
    # Suspended for 30 days (Q2): purged, even if delayed and not due for a synchronization.
    "purge": (suspension(T0) | {"delayed_until": T0 + timedelta(hours=1)}, "purge"),
}


@pytest.mark.parametrize("case", list(MOUNT_CASES))
def test_claim_drive_mount_due(
    queue: Queue, pg_worker_autocommit: psycopg.Connection, case: str
) -> None:
    """Plan P5: a mount is claimed when its lease is free or expired and it is due: its purge
    date reached (`purge`), or a synchronization requested or its hour reached, and no delay
    running (`sync`). The new lease is `p_now` + the given seconds, with a new token."""
    columns, purpose = MOUNT_CASES[case]
    mount = queue.add_mount(queue.globex, **columns)
    worker = pg_worker_autocommit
    before = queue.mount_lease_of(queue.globex, mount)

    claimed = claim_mount(worker, T0)
    if purpose is None:
        assert claimed is None
        assert queue.mount_lease_of(queue.globex, mount) == before
        return
    assert claimed is not None
    assert (claimed.mount_id, claimed.organization_id, claimed.purpose) == (
        mount,
        queue.globex,
        purpose,
    )
    assert claimed.lease_token != before[0]
    assert queue.mount_lease_of(queue.globex, mount) == (
        claimed.lease_token,
        T0 + timedelta(seconds=DRIVE_LEASE_SECONDS),
    )
    assert claim_mount(worker, T0) is None  # now leased


def test_claim_drive_mount_oldest_due_first(
    queue: Queue, pg_worker_autocommit: psycopg.Connection
) -> None:
    """The mount due the longest first, across organizations (a request counts from its date, a
    purge from its purge date); a worker without a context sees no mount at all."""
    worker = pg_worker_autocommit
    later = queue.add_mount(queue.acme, next_sync_at=T0 - MINUTE)
    earliest = queue.add_mount(queue.globex, sync_requested_at=T0 - timedelta(hours=2))
    purge = queue.add_mount(queue.acme, **suspension(T0 - timedelta(hours=1)))
    assert worker.execute("SELECT count(*) FROM drive_mounts").fetchone() == (0,)

    order = [claim_mount(worker, T0) for _ in range(4)]
    assert [(c.mount_id, c.purpose) if c else None for c in order] == [
        (earliest, "sync"),
        (purge, "purge"),
        (later, "sync"),
        None,
    ]


def test_claim_drive_mount_takes_one_whatever_the_plan(
    queue: Queue, pg_worker_autocommit: psycopg.Connection, pg_owner: psycopg.Connection
) -> None:
    """Migration 0015: the mount is chosen once. Statistics taken when there was a single mount
    make PostgreSQL scan the choice again for each mount, and SKIP LOCKED then took another one:
    several leases for one claim, and an error in the worker."""
    mounts = {queue.add_mount(queue.acme, sync_requested_at=T0)}
    pg_owner.execute("ANALYZE drive_mounts")
    pg_owner.commit()
    mounts |= {queue.add_mount(queue.globex, sync_requested_at=T0) for _ in range(3)}

    claimed = [
        pg_worker_autocommit.execute(CLAIM_MOUNT, (T0, DRIVE_LEASE_SECONDS)).fetchall()
        for _ in mounts
    ]

    assert [len(rows) for rows in claimed] == [1] * len(mounts)
    assert {rows[0][0] for rows in claimed} == mounts


def test_claim_drive_mount_skips_locked(queue: Queue) -> None:
    """FOR UPDATE SKIP LOCKED: a mount being reserved by an open transaction is skipped at once
    (no waiting); two workers never get the same mount."""
    mounts = {queue.add_mount(org, sync_requested_at=T0) for org in (queue.acme, queue.globex)}
    with (
        connect_test_database("TEST_DATABASE_WORKER_URL") as a,
        connect_test_database("TEST_DATABASE_WORKER_URL") as b,
    ):
        b.execute("SET lock_timeout = '2s'")  # a wait fails the test
        b.commit()
        first = claim_mount(a, T0)  # A's transaction stays open
        second = claim_mount(b, T0)
        assert first is not None and second is not None
        assert {first.mount_id, second.mount_id} == mounts
        assert claim_mount(b, T0) is None
        a.commit()
        b.commit()


def test_claim_drive_mount_returns_ids_and_purpose_only(
    queue: Queue,
    pg_worker_autocommit: psycopg.Connection,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
) -> None:
    """The function returns identifiers and the purpose, never a folder name, a path or a holder;
    it reads `drive_mounts` only and never the database clock. The API cannot call it."""
    queue.add_mount(queue.acme, sync_requested_at=T0)
    cursor = pg_worker_autocommit.execute(
        "SELECT * FROM app_claim_drive_mount(%s, %s)", (T0, DRIVE_LEASE_SECONDS)
    )
    assert cursor.description is not None
    assert [column.name for column in cursor.description] == [
        "mount_id",
        "organization_id",
        "lease_token",
        "purpose",
    ]
    assert len(cursor.fetchall()) == 1

    result, source = pg_owner.execute(
        "SELECT pg_get_function_result(p.oid), p.prosrc FROM pg_proc p "
        "WHERE p.proname = 'app_claim_drive_mount'"
    ).fetchone()  # type: ignore[misc]
    assert result == "TABLE(mount_id uuid, organization_id uuid, lease_token uuid, purpose text)"
    for other_table in (
        "drive_items",
        "drive_connections",
        "documents",
        "knowledge_bases",
        "users",
    ):
        assert other_table not in source, other_table
    assert re.findall(r"\bo\.(\w+)", source) == ["id", "deletion_due_at"]  # of organizations
    for column in ("folder_name", "folder_id", "holder_user_id", "page_token", "ancestor_ids"):
        assert column not in source, column
    assert "now()" not in source.lower() and "current_timestamp" not in source.lower()

    with pytest.raises(errors.InsufficientPrivilege, match="app_claim_drive_mount"):
        claim_mount(pg_app, T0)
    pg_app.rollback()


def test_a_suspended_organization_gives_no_work(
    queue: Queue, pg_worker_autocommit: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """Spec 030 (FR-5, FR-9): neither its documents nor its folders are taken, and those of the
    others are; a folder whose purge was due is still purged; a cancellation gives all back."""
    waiting, _ = queue.add_job(queue.acme, T0 - timedelta(hours=1))
    other, _ = queue.add_job(queue.globex, T0)
    folder = queue.add_mount(queue.acme, sync_requested_at=T0 - MINUTE)
    purged = queue.add_mount(queue.acme, **suspension(T0))
    suspend(pg_app, queue.acme, queue.users[queue.acme])

    worker = pg_worker_autocommit
    taken = [claim(worker, T0), claim(worker, T0)]
    assert [job and job.job_id for job in taken] == [other, None]
    mounts = [claim_mount(worker, T0), claim_mount(worker, T0)]
    assert [m and (m.mount_id, m.purpose) for m in mounts] == [(purged, "purge"), None]

    set_context(pg_app, org=queue.acme)
    pg_app.execute(
        "UPDATE organizations SET deletion_requested_by = NULL, deletion_requested_at = NULL,"
        " deletion_due_at = NULL"
    )
    pg_app.commit()
    job, mount = claim(worker, T0), claim_mount(worker, T0)
    assert job is not None and job.job_id == waiting
    assert mount is not None and mount.mount_id == folder
