"""Fixtures and helpers for SQL-level tests (synchronous psycopg, no event loop).

Under FORCE ROW LEVEL SECURITY, `forge_owner` has no policy on the organization tables: it can
neither read nor insert there (only TRUNCATE). Test data is therefore written as `forge_app`,
inside a transaction whose context is set with `set_config(..., true)`, exactly like the API.
"""

import hashlib
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from tests.conftest import connect_test_database

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
SPENDING_MONTH = date(2026, 11, 1)  # the month of `NOW` in Paris (spec 013)

# The platform default model of the tests (`LLM_MODEL` of `settings_for_tests()`): the initial
# rules of an organization and the model of a conversation (spec 003, FR-9). From migration 0003
# on, both must be written explicitly.
DEFAULT_MODEL_ID = "anthropic:claude-opus-5-5"

# Spec 004 (migration 0004): the models whose data stay on the platform are the local ones, and
# their ids carry this prefix (`tests/llm/test_catalog.py::test_migration_confidential_rule_…`).
LOCAL_MODEL_PREFIX = "ollama:"

# Spec 013 (migration 0012): without a declared usage, a fake reply keeps its whole reservation.
# The organizations of the tests therefore have limits no scenario reaches (a million dollars);
# the tests of the limits set their own.
UNREACHED_LIMIT_MICROS = 1_000_000_000_000


def organization_rules(
    allowed: tuple[str, ...] = (DEFAULT_MODEL_ID,),
    default: str | None = None,
    confidential: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """The model-rule columns of an `organizations` row (default: the first allowed model), and
    its spending limits (spec 013), never reached.

    `confidential_model_ids` (spec 004, FR-53): by default, the rule of migration 0004 and of the
    creation of an organization, i.e. the allowed models whose data stay on the platform."""
    if confidential is None:
        confidential = tuple(m for m in allowed if m.startswith(LOCAL_MODEL_PREFIX))
    return {
        "allowed_model_ids": list(allowed),
        "default_model_id": default or allowed[0],
        "confidential_model_ids": list(confidential),
        "organization_limit_micros": UNREACHED_LIMIT_MICROS,
        "member_limit_micros": UNREACHED_LIMIT_MICROS,
        "guest_limit_micros": UNREACHED_LIMIT_MICROS,
    }


# The organization tables (specs 001 and 004) and the column that carries their organization, in
# insertion order (a knowledge base member needs its base and its organization membership).
ORG_TABLES: dict[str, str] = {
    "organizations": "id",
    "memberships": "organization_id",
    "invitations": "organization_id",
    "conversations": "organization_id",
    "audit_events": "organization_id",
    "knowledge_bases": "organization_id",
    "knowledge_base_members": "organization_id",
    "documents": "organization_id",
    # Spec 006 (migration 0006): a mounted Drive folder (forge_app writes it), and the mirror of
    # its tree, written by the worker only (forge_app: SELECT): inserted as forge_worker by
    # `two_orgs`; the generic tests of `forge_app` (which insert) skip it.
    "drive_mounts": "organization_id",
    "drive_items": "organization_id",
    # The live checks of a reader's Drive access, cached 5 minutes: organization AND user, like
    # `conversations` (plan P12).
    "drive_access_checks": "organization_id",
    # forge_app may only INSERT a job (with its document): the generic tests of `forge_app`
    # (`test_isolation.py`, which read the tables) skip it; `test_new_tables_leak` covers it.
    "ingestion_jobs": "organization_id",
    # Written by the worker only (forge_app: SELECT): inserted as forge_worker by `two_orgs`;
    # the generic tests of `forge_app` (which insert) skip it, `test_new_tables_leak` covers it.
    "chunks": "organization_id",
    # Spec 028 (migration 0023): the previews of a document, written by the worker only, like its
    # passages; read by whoever may read the document.
    "document_previews": "organization_id",
    # Migration 0005: a conversation's bases and RAG messages, and the checkpoints of `assistant`
    # (owner only, like `conversations`).
    "conversation_knowledge_bases": "organization_id",
    "conversation_messages": "organization_id",
    # `organization_id` and `user_id` are GENERATED from the thread key: the generic tests of
    # `forge_app` (which move a row by updating `organization_id`) skip them.
    "checkpoints": "organization_id",
    "checkpoint_blobs": "organization_id",
    "checkpoint_writes": "organization_id",
    # Spec 007 (migration 0008): the state of the backfill of the search terms, filled by the
    # migration (here by `insert_backfill_state`), read and updated by the worker only; forge_app
    # has no right on it. The generic tests of `forge_app` skip it.
    "search_backfill": "organization_id",
    # Spec 009 (migration 0010): a configured agent, the bases plugged into it, its named shares.
    "configured_agents": "organization_id",
    "configured_agent_knowledge_bases": "organization_id",
    "configured_agent_shares": "organization_id",
    # Spec 015 (migration 0024): the versions kept of an agent, and its draft.
    "configured_agent_versions": "organization_id",
    "configured_agent_drafts": "organization_id",
    # Spec 012 (migration 0011): the plan of an analysis and its documents (owner only, like
    # `conversations`).
    "analyses": "organization_id",
    "analysis_documents": "organization_id",
    # Spec 033 (migration 0028): a Mission, owner only like an analysis.
    "missions": "organization_id",
    # Spec 013 (migration 0012): the spending of a person per month (read by the whole
    # organization, written by the person only), and her reservations (hers only).
    "person_spending": "organization_id",
    "spending_reservations": "organization_id",
    # Spec 018 (migration 0013): a workflow, the bases plugged into it, and its runs, visible to
    # their person only, like `conversations`. Spec 020 (migration 0017): its named shares.
    "workflows": "organization_id",
    "workflow_knowledge_bases": "organization_id",
    "workflow_shares": "organization_id",
    "workflow_runs": "organization_id",
    # Spec 022 (migration 0018): the sendings of a result to Google, read by the organization
    # (like `workflow_shares`); forge_app writes their outcome only.
    "result_exports": "organization_id",
    # Spec 041 (migration 0038): the emails a Mission prepared, its person's only; the lines that
    # count what left, read by the organization, written by the person only.
    "email_batches": "organization_id",
    "email_sendings": "organization_id",
    # Spec 045 (migration 0040): the rules that send by themselves, read by the organization; what
    # they say, their person's only.
    "email_rules": "organization_id",
    "email_rule_contents": "organization_id",
    "regular_tasks": "organization_id",  # spec 063 (migration 0052): its person's only
    "agent_guides": "organization_id",  # spec 049 (migration 0043): its person's only
    "agent_favorites": "organization_id",  # spec 050 (migration 0044): its person's only
    # Spec 042 (migration 0025): the sites the organization refuses to the browser copilot.
    "copilot_forbidden_sites": "organization_id",
    # Spec 052 (migration 0046): the databases of the organization, the people of one, its opened
    # tables.
    "data_sources": "organization_id",
    "data_source_people": "organization_id",
    "data_source_tables": "organization_id",
    "copilot_action_sites": "organization_id",  # spec 043 (migration 0039): where it may act
    # Spec 031 (migration 0027): the code of the organization, and the requests of the operators,
    # which `app_request_support` alone writes.
    "support_codes": "organization_id",
    "support_requests": "organization_id",
}
CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
# Spec 006 (ADR-0007, decision 4): the « personal » tables, a third closed category besides the
# global and the organization ones. A row belongs to a person, not to an organization: no
# `organization_id`, RLS forced, the policy of forge_app is `user_id = app_current_user()`.
PERSONAL_TABLES = (
    "drive_connections",
    "drive_authorization_requests",
    # Spec 022 (migration 0018, ADR-0018): the authorization to send, never mixed with the Drive
    # connection.
    "drive_export_connections",
    # Spec 023 (migration 0019, ADR-0019): the authorization to read one's mail, never mixed with
    # the two others.
    "gmail_connections",
    # Spec 029 (migration 0036, ADR-0032): likewise for one's calendar.
    "calendar_connections",
    # Spec 041 (migration 0038, ADR-0034): likewise for sending an email.
    "gmail_send_connections",
)
# Tables the generic tests of `forge_app` cannot exercise (it may not INSERT, or not SELECT, or
# the organization column is generated).
APP_GENERIC_EXCLUDED = {
    "ingestion_jobs",
    "chunks",
    "document_previews",
    "drive_items",
    *CHECKPOINT_TABLES,
    "search_backfill",
    "support_requests",
}


def agent_content(org: uuid.UUID) -> dict[str, Any]:
    """What a version and a draft of a configured agent both hold (spec 015)."""
    return {
        "organization_id": org,
        "agent_id": uuid.uuid4(),
        "name": "Juridique",
        "description": "",
        "instructions": "",
        "default_model_id": None,
        "knowledge_base_ids": [uuid.uuid4()],
        "suggested_questions": ["Quel est le préavis ?"],
    }


def drive_id(prefix: str = "f") -> str:
    """A fresh Drive identifier, of the `DriveId` form (`^[A-Za-z0-9_-]{10,128}$`)."""
    return f"{prefix}{uuid.uuid4().hex}"


def thread_key(org: uuid.UUID, user: uuid.UUID, conversation: uuid.UUID) -> str:
    """The checkpoint key of a conversation (`AgentRegistry`, spec 001)."""
    return f"{org}/{user}/{conversation}"


# Dimension of `chunks.embedding` (bge-m3, plan P9).
EMBEDDING_DIMENSION = 1024
EMBEDDING_MODEL = "fake-embedder@1"


# What the table accepts as a JPEG: its first bytes (a real one is made in `tests/ingestion`).
FAKE_JPEG = b"\xff\xd8\xff\xe0fake\xff\xd9"


def vector_literal(hot: int = 0, dimension: int = EMBEDDING_DIMENSION) -> str:
    """A unit vector (text form of pgvector), 1 at index `hot`."""
    values = ["0"] * dimension
    values[hot % dimension] = "1"
    return "[" + ",".join(values) + "]"


def set_context(
    conn: psycopg.Connection,
    *,
    org: uuid.UUID | None = None,
    user: uuid.UUID | None = None,
    email: str | None = None,
) -> None:
    """Transaction-local context, as the API does (`set_config(name, value, is_local => true)`)."""
    for name, value in (
        ("app.organization_id", org),
        ("app.user_id", user),
        ("app.user_email", email),
    ):
        if value is not None:
            conn.execute("SELECT set_config(%s, %s, true)", (name, str(value)))


def insert(conn: psycopg.Connection, table: str, row: dict[str, Any]) -> None:
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, row)),
        sql.SQL(", ").join(sql.Placeholder() * len(row)),
    )
    conn.execute(query, list(row.values()))


def insert_chunk(conn: psycopg.Connection, row: dict[str, Any]) -> None:
    """Insert a passage as the worker writes it (spec 007, migration 0008): with its search
    terms, computed by `app_search_vector` from its document's name (as `conn` sees it: NULL when
    the document is out of reach), its headings and its text."""
    query = sql.SQL(
        "INSERT INTO chunks ({}, search_vector) VALUES ({}, app_search_vector("
        "(SELECT d.name FROM documents d WHERE d.organization_id = %s AND d.id = %s),"
        " %s::text[], %s))"
    ).format(
        sql.SQL(", ").join(map(sql.Identifier, row)),
        sql.SQL(", ").join(sql.Placeholder() * len(row)),
    )
    terms = (row["organization_id"], row["document_id"], row["heading_path"], row["text"])
    conn.execute(query, [*row.values(), *terms])


def suspend(
    conn: psycopg.Connection, org: uuid.UUID, user: uuid.UUID, *, at: datetime = NOW
) -> datetime:
    """`user` asks for the deletion of `org` at `at` (spec 030); its due date. Committed."""
    due = at + timedelta(days=14)
    set_context(conn, org=org, user=user)
    conn.execute(
        "UPDATE organizations SET deletion_requested_by = %s, deletion_requested_at = %s,"
        " deletion_due_at = %s WHERE id = %s",
        (user, at, due, org),
    )
    conn.commit()
    return due


def insert_backfill_state(
    org: uuid.UUID, remaining: int, completed_at: datetime | None = None
) -> None:
    """The backfill state of `org`, as migration 0008 fills it: as owner, FORCE ROW LEVEL
    SECURITY lifted for this INSERT only, inside one transaction (no role may insert there)."""
    with connect_test_database("TEST_DATABASE_OWNER_URL") as owner:
        owner.execute("ALTER TABLE search_backfill NO FORCE ROW LEVEL SECURITY")
        insert(
            owner,
            "search_backfill",
            {"organization_id": org, "remaining": remaining, "completed_at": completed_at},
        )
        owner.execute("ALTER TABLE search_backfill FORCE ROW LEVEL SECURITY")


def insert_support_request(
    org: uuid.UUID | None, operator: uuid.UUID, **overrides: Any
) -> uuid.UUID:
    """A request for a support access, as its owner writes it: no login role may (spec 031)."""
    row = org_row("support_requests", org or uuid.uuid4(), operator) | {"organization_id": org}
    row |= overrides
    with connect_test_database("TEST_DATABASE_OWNER_URL") as owner:
        owner.execute("ALTER TABLE support_requests NO FORCE ROW LEVEL SECURITY")
        insert(owner, "support_requests", row)
        owner.execute("ALTER TABLE support_requests FORCE ROW LEVEL SECURITY")
    request: uuid.UUID = row["id"]
    return request


def insert_user(conn: psycopg.Connection, name: str, email: str | None = None) -> uuid.UUID:
    """`users` is global (no RLS)."""
    user_id = uuid.uuid4()
    email = email or f"{name.lower()}@example.com"
    insert(
        conn,
        "users",
        {
            "id": user_id,
            "google_sub": f"sub-{user_id}",
            "email": email,
            "email_normalized": email.lower(),
            "name": name,
            "created_at": NOW,
            "last_login_at": NOW,
        },
    )
    return user_id


# Spec 018: the shape of the steps is the code's (`app/schemas/workflows.py`); the database only
# counts them.
WORKFLOW_STEPS: list[dict[str, Any]] = [
    {"block": block} for block in ("search", "approve", "read", "write")
]


def org_row(table: str, org: uuid.UUID, user: uuid.UUID, **overrides: Any) -> dict[str, Any]:
    """A valid row of organization table `table`, belonging to `org` (and `user`)."""
    thread = thread_key(org, user, uuid.uuid4())
    rows: dict[str, dict[str, Any]] = {
        "organizations": {"id": org, "name": "Org", "created_at": NOW, **organization_rules()},
        "memberships": {
            "organization_id": org,
            "user_id": user,
            "role": "owner",
            "created_at": NOW,
            "updated_at": NOW,
        },
        "invitations": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "email_normalized": f"invitee-{uuid.uuid4().hex[:8]}@example.com",
            "role": "member",
            "invited_by": user,
            "created_at": NOW,
            "expires_at": NOW + timedelta(days=7),
            "status": "pending",
        },
        "conversations": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "agent_name": "research",
            "created_at": NOW,
            "last_message_at": NOW,
            "model_id": DEFAULT_MODEL_ID,
        },
        "audit_events": {
            "organization_id": org,
            "occurred_at": NOW,
            "actor_user_id": user,
            "action": "organization.created",
            "target_type": "organization",
            "target_id": str(org),
            "outcome": "success",
            "details": Jsonb({}),
        },
        # Spec 004 (migration 0004).
        "knowledge_bases": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "name": "Contrats",
            "level": "standard",
            "created_by": user,
            "created_at": NOW,
            "updated_at": NOW,
        },
        "knowledge_base_members": {
            "organization_id": org,
            "knowledge_base_id": uuid.uuid4(),  # a real base: pass `knowledge_base_id=`
            "user_id": user,
            "role": "owner",
            "added_as_admin_at": None,
            "created_at": NOW,
            "updated_at": NOW,
        },
        "documents": document_row(org, user),
        "ingestion_jobs": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "document_id": uuid.uuid4(),  # a real document: pass `document_id=`
            "attempts": 0,
            "lease_token": None,
            "lease_expires_at": None,
            "created_at": NOW,
        },
        "chunks": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "knowledge_base_id": uuid.uuid4(),  # a real base: pass `knowledge_base_id=`
            "document_id": uuid.uuid4(),  # a real document of that base: pass `document_id=`
            "ordinal": 0,
            "text": "Le préavis de résiliation est de trois mois.",
            "heading_path": ["Contrat", "Résiliation"],
            "page_start": 1,
            "page_end": 1,
            "location_kind": "page",
            "token_count": 9,
            "embedding": vector_literal(),
            "embedding_model": EMBEDDING_MODEL,
            "created_at": NOW,
        },
        "document_previews": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "document_id": uuid.uuid4(),  # a real document: pass `document_id=`
            "page": 1,
            "kind": "page",
            "media_type": "image/jpeg",
            "width": 1600,
            "height": 1200,
            "content": FAKE_JPEG,
            "created_at": NOW,
        },
        # Spec 006 (migration 0006).
        "drive_mounts": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "knowledge_base_id": uuid.uuid4(),  # a real base: pass `knowledge_base_id=`
            "folder_id": drive_id("d"),
            "drive_id": None,
            "folder_name": "Contrats partagés",
            "ancestor_ids": [],
            "holder_user_id": user,
            "created_by": user,
            "created_at": NOW,
            "state": "active",
            "suspension_reason": None,
            "suspended_at": None,
            "purge_at": None,
            "page_token": None,
            "reconcile_pending": True,
            "reconcile_generation": 0,
            "last_success_at": None,
            "next_sync_at": NOW + timedelta(days=1),
            "sync_requested_at": NOW,
            "last_manual_request_at": None,
            "delayed_until": None,
            "delay_count": 0,
            "limit_reached": None,
            "sync_lease_token": None,
            "sync_lease_expires_at": None,
        },
        "drive_items": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "mount_id": uuid.uuid4(),  # a real mount: pass `mount_id=`
            "file_id": drive_id(),
            "kind": "file",
            "parent_file_id": drive_id("d"),
            "depth": 1,
            "name": "Contrat Dupont.pdf",
            "path": ["Contrats partagés"],
            "mime_type": "application/pdf",
            "size_bytes": 1024,
            "remote_version": "9e107d9d372bb6826bd81d3542a419d6",
            "indexed_version": None,
            "content_fingerprint": None,
            "acl_emails": ["alice@example.com"],
            "acl_uncertain": False,
            "skip_reason": None,
            "listed": False,
            "seen_generation": 1,
            "updated_at": NOW,
        },
        "drive_access_checks": {
            "organization_id": org,
            "user_id": user,
            "connection_id": uuid.uuid4(),
            "file_id": drive_id(),
            "allowed": True,
            "checked_at": NOW,
        },
        # Migration 0005. A real conversation of `user`: pass `conversation_id=` (or `thread_id=`).
        "conversation_knowledge_bases": {
            "organization_id": org,
            "conversation_id": uuid.uuid4(),
            "user_id": user,
            "knowledge_base_id": uuid.uuid4(),  # no foreign key: a deleted base still counts
        },
        "conversation_messages": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "conversation_id": uuid.uuid4(),
            "user_id": user,
            "seq": 0,
            "role": "assistant",
            "content": "Le préavis est de trois mois [1].",
            "outcome": "answered",
            "citations": Jsonb([citation()]),
            "partial_access": None,
            "created_at": NOW,
        },
        "checkpoints": {
            "thread_id": thread,
            "checkpoint_ns": "",
            "checkpoint_id": str(uuid.uuid4()),
            "parent_checkpoint_id": None,
            "type": None,
            "checkpoint": Jsonb({"v": 1}),
            "metadata": Jsonb({}),
        },
        "checkpoint_blobs": {
            "thread_id": thread,
            "checkpoint_ns": "",
            "channel": "messages",
            "version": str(uuid.uuid4()),
            "type": "msgpack",
            "blob": b"\x00",
        },
        # Spec 007 (migration 0008).
        "search_backfill": {"organization_id": org, "remaining": 3, "completed_at": None},
        # Spec 009 (migration 0010).
        "configured_agents": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "owner_user_id": user,
            "kind": "rag",
            "name": "Juridique",
            "description": "",
            "instructions": "",
            "default_model_id": None,
            "shared_with_organization": False,
            "created_at": NOW,
            "updated_at": NOW,
        },
        "configured_agent_knowledge_bases": {
            "organization_id": org,
            "agent_id": uuid.uuid4(),  # a real agent: pass `agent_id=`
            "knowledge_base_id": uuid.uuid4(),  # a real base: pass `knowledge_base_id=`
            "created_at": NOW,
        },
        "configured_agent_shares": {
            "organization_id": org,
            "agent_id": uuid.uuid4(),  # a real agent: pass `agent_id=`
            "user_id": user,
            "created_at": NOW,
        },
        # Spec 015 (migration 0024). A real agent: pass `agent_id=`.
        "configured_agent_versions": agent_content(org)
        | {"number": 1, "changed_fields": [], "published_at": NOW},
        "configured_agent_drafts": agent_content(org)
        | {"revision": uuid.uuid4(), "updated_at": NOW},
        # Spec 012 (migration 0011). A real conversation of `user`: pass `conversation_id=`.
        "analyses": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "conversation_id": uuid.uuid4(),
            "request": "Compare le préavis de nos contrats.",
            "understanding": "Comparer le préavis de chaque contrat.",
            "status": "pending",
            "searches_used": 2,
            "spent_micros": 12_000,
            "max_cost_micros": 940_000,
            "limits": [],
            "created_at": NOW,
            "expires_at": NOW + timedelta(hours=1),
            "lease_expires_at": None,
            "finished_at": None,
            "message_id": None,
        },
        # Spec 033 (migration 0028). A real conversation of `user`: pass `conversation_id=`.
        "missions": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "conversation_id": uuid.uuid4(),
            "request": "Compare nos contrats.",
            "full_request": "Compare nos contrats.",
            "asked": False,
            "plan": Jsonb({"understanding": {}, "tasks": []}),
            "status": "pending",
            "task_states": ["waiting", "waiting"],
            "readings": Jsonb([]),
            "limits": [],
            "label": None,
            "created_at": NOW,
            "expires_at": NOW + timedelta(hours=24),
            "lease_expires_at": None,
            "finished_at": None,
            "message_id": None,
        },
        # Spec 041 (migration 0038). A real Mission of `user`: pass `mission_id=`.
        "email_batches": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "mission_id": uuid.uuid4(),
            "status": "draft",
            "reason": None,
            "version": 1,
            "content": b"gAAAAA-not-a-real-content",
            "states": ["ready", "ready"],
            "set_aside": 1,
            "copy_to_me": False,
            "current": None,
            "claimed_at": None,
            "stop_requested": False,
            "created_at": NOW,
            "expires_at": NOW + timedelta(hours=24),
            "confirmed_at": None,
            "active_at": NOW,
            "ended_at": None,
        },
        "email_sendings": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "sent_at": NOW,
            "digest": uuid.uuid4().bytes * 2,
        },
        # Spec 045 (migration 0040). A real method: pass `workflow_id=`; a real rule: `rule_id=`.
        "email_rules": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "workflow_id": uuid.uuid4(),
            "method_revision": uuid.uuid4(),
            "connection_id": uuid.uuid4(),
            "status": "active",
            "reason": None,
            "per_sending": 30,
            "per_day": 30,
            "every_days": 7,
            "created_at": NOW,
            "ends_at": NOW + timedelta(days=90),
            "ended_at": None,
            "last_counts": [22, 20],
            "sent_total": 0,
            "last_sent_at": None,
        },
        "email_rule_contents": {
            "rule_id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "content": b"gAAAAA-not-a-real-content",
        },
        "regular_tasks": {  # spec 063 (migration 0052)
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "first_mission_id": uuid.uuid4(),
            "conversation_id": None,
            "request": "Chaque lundi, le point des ventes",
            "plan": Jsonb({}),
            "model_id": DEFAULT_MODEL_ID,
            "automatic": False,
            "terms": "0" * 64,
            "max_cost_micros": 1_000,
            "cadence": "weekly",
            "weekday": 0,
            "month_day": None,
            "at_minute": 480,
            "timezone": "Europe/Paris",
            "status": "active",
            "reason": None,
            "next_at": NOW + timedelta(days=7),
            "last_at": None,
            "claimed_until": None,
            "created_at": NOW,
        },
        # Spec 049 (migration 0043): not over yet, by the clock of the database.
        "agent_guides": {
            "organization_id": org,
            "user_id": user,
            "id": uuid.uuid4(),
            "revision": uuid.uuid4(),
            "confidential": False,
            "turns": Jsonb([]),
            "draft": None,
            "created_at": NOW,
            "expires_at": datetime(2100, 1, 1, tzinfo=UTC),
        },
        "agent_favorites": {
            "organization_id": org,
            "user_id": user,
            "agent_id": uuid.uuid4(),  # a real agent: pass `agent_id=`
            "created_at": NOW,
        },
        "analysis_documents": {
            "organization_id": org,
            "user_id": user,
            "analysis_id": uuid.uuid4(),  # a real analysis: pass `analysis_id=`
            "document_id": uuid.uuid4(),  # no foreign key: every reading is filtered again
            "knowledge_base_id": uuid.uuid4(),
            "position": 0,
            "planned_characters": 36_000,
            "total_characters": 36_000,
            "reading": "planned",
        },
        # Spec 013 (migration 0012). The month of the reservations is one of `person_spending`.
        "person_spending": {
            "organization_id": org,
            "user_id": user,
            "month": SPENDING_MONTH,
            "used_micros": 320_000,
        },
        "spending_reservations": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "month": SPENDING_MONTH,
            "amount_micros": 320_000,
            "spent_micros": None,
            "created_at": NOW,
            "expires_at": NOW + timedelta(minutes=10),
            "settled_at": None,
        },
        # Spec 018 (migration 0013). A run that waits for its person's answer, before Read.
        "workflows": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "owner_user_id": user,
            "name": "Comparer des contrats",
            "description": "",
            "default_model_id": None,
            "steps": Jsonb(WORKFLOW_STEPS),
            "shared_with_organization": False,  # these two: migration 0017
            "revision": uuid.uuid4(),
            "created_at": NOW,
            "updated_at": NOW,
        },
        "workflow_knowledge_bases": {
            "organization_id": org,
            "workflow_id": uuid.uuid4(),  # a real workflow: pass `workflow_id=`
            "knowledge_base_id": uuid.uuid4(),  # a real base: pass `knowledge_base_id=`
            "created_at": NOW,
        },
        "workflow_shares": {
            "organization_id": org,
            "workflow_id": uuid.uuid4(),  # a real workflow: pass `workflow_id=`
            "user_id": user,
            "created_at": NOW,
        },
        "workflow_runs": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "workflow_id": uuid.uuid4(),  # a real workflow: pass `workflow_id=`
            "deleted_workflow_id": None,
            "model_id": DEFAULT_MODEL_ID,
            "steps": Jsonb(WORKFLOW_STEPS),
            "answers": Jsonb(["nettoyage"]),
            "knowledge_base_ids": [uuid.uuid4()],  # no foreign key: read again at each step
            "status": "waiting",
            "ended_reason": None,
            "step_index": 1,
            "pending": Jsonb({"document_ids": [str(uuid.uuid4())]}),
            "citations": Jsonb([]),
            "max_cost_micros": 4_000_000,
            "spent_micros": 1_000_000,
            "reservation_id": uuid.uuid4(),  # no foreign key: the run is written before it
            "worked_seconds": 12,
            "blocks": [step["block"] for step in WORKFLOW_STEPS],
            "approvals": 0,
            "model_calls": 0,
            "input_tokens": None,
            "output_tokens": None,
            "limits": [],
            "lease_expires_at": None,
            "deadline": NOW + timedelta(hours=24),
            "created_at": NOW,
            "finished_at": None,
        },
        # Spec 022 (migration 0018). A sending in progress: no outcome yet.
        "result_exports": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "user_id": user,
            "run_id": uuid.uuid4(),  # a real run: pass `run_id=`
            "confirmation_id": uuid.uuid4(),
            "kind": "document",
            "outcome": None,
            "started_at": NOW,
            "finished_at": None,
        },
        "copilot_forbidden_sites": {
            "organization_id": org,
            "site": f"{uuid.uuid4().hex[:8]}.example.com",
        },
        "copilot_action_sites": {
            "organization_id": org,
            "site": f"{uuid.uuid4().hex[:8]}.example.com",
        },
        # Spec 052 (migration 0046). A real source: pass `source_id=`.
        "data_sources": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "name": "Boutique",
            "kind": "postgresql",
            "host": "db.example.com",
            "port": 5432,
            "database": "ventes",
            "username": "lecture",
            "password_ciphertext": b"sealed",
            "certificate": None,
            "level": "confidential",
            "audience": "chosen",
            "created_at": NOW,
            "updated_at": NOW,
        },
        "data_source_people": {
            "organization_id": org,
            "source_id": uuid.uuid4(),
            "user_id": user,
        },
        "data_source_tables": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "source_id": uuid.uuid4(),
            "schema_name": "public",
            "name": "ventes",
            "label": "Ventes",
            "columns": Jsonb([{"name": "montant", "kind": "number"}]),
        },
        # Spec 031 (migration 0027).
        "support_codes": {
            "organization_id": org,
            "code": uuid.uuid4().hex.upper()[:26],
            "created_at": NOW,
        },
        "support_requests": {
            "id": uuid.uuid4(),
            "organization_id": org,
            "operator_user_id": user,
            "operator_email": "omar@forge.test",
            "code_hash": "c" * 64,
            "reason": "Documents bloqués depuis lundi",
            "hours": 24,
            "status": "pending",
            "created_at": NOW,
            "expires_at": NOW + timedelta(days=7),
            "decided_at": None,
            "decided_by": None,
            "ended_at": None,
            "ended_by": None,
            "end_reason": None,
        },
        "checkpoint_writes": {
            "thread_id": thread,
            "checkpoint_ns": "",
            "checkpoint_id": str(uuid.uuid4()),
            "task_id": str(uuid.uuid4()),
            "task_path": "",
            "idx": 0,
            "channel": "messages",
            "type": "msgpack",
            "blob": b"\x00",
        },
    }
    return rows[table] | overrides


def personal_row(table: str, user: uuid.UUID, **overrides: Any) -> dict[str, Any]:
    """A valid row of personal table `table` (spec 006), belonging to `user`."""
    seed = uuid.uuid4()
    rows: dict[str, dict[str, Any]] = {
        "drive_connections": {
            "user_id": user,
            "connection_id": uuid.uuid4(),
            "google_sub": f"sub-{user}",
            "google_email": f"drive-{seed.hex[:8]}@example.com",
            "refresh_token_ciphertext": b"gAAAAA-not-a-real-token-" + seed.bytes,
            "status": "connected",
            "granted_at": NOW,
            "updated_at": NOW,
        },
        "drive_authorization_requests": {
            "token_hash": hashlib.sha256(seed.bytes).digest(),
            "user_id": user,
            "session_token_hash": hashlib.sha256(seed.bytes + b"session").digest(),
            "state": f"state-{seed.hex}",
            "nonce": f"nonce-{seed.hex}",
            "code_verifier": f"verifier-{seed.hex}",
            "created_at": NOW,
            "expires_at": NOW + timedelta(minutes=10),
        },
        # Spec 022 (migration 0018): the authorization to send, the columns of the connection.
        "drive_export_connections": {
            "user_id": user,
            "connection_id": uuid.uuid4(),
            "google_sub": f"sub-{user}",
            "google_email": f"export-{seed.hex[:8]}@example.com",
            "refresh_token_ciphertext": b"gAAAAA-not-a-real-token-" + seed.bytes,
            "status": "connected",
            "granted_at": NOW,
            "updated_at": NOW,
        },
        # Spec 023 (migration 0019): the authorization to read one's mail, the same columns.
        "gmail_connections": {
            "user_id": user,
            "connection_id": uuid.uuid4(),
            "google_sub": f"sub-{user}",
            "google_email": f"mail-{seed.hex[:8]}@example.com",
            "refresh_token_ciphertext": b"gAAAAA-not-a-real-token-" + seed.bytes,
            "status": "connected",
            "granted_at": NOW,
            "updated_at": NOW,
        },
        # Spec 041 (migration 0038): the authorization to send an email, the same columns.
        "gmail_send_connections": {
            "user_id": user,
            "connection_id": uuid.uuid4(),
            "google_sub": f"sub-{user}",
            "google_email": f"send-{seed.hex[:8]}@example.com",
            "refresh_token_ciphertext": b"gAAAAA-not-a-real-token-" + seed.bytes,
            "status": "connected",
            "granted_at": NOW,
            "updated_at": NOW,
        },
        # Spec 029 (migration 0036): the authorization to read one's calendar, the same columns.
        "calendar_connections": {
            "user_id": user,
            "connection_id": uuid.uuid4(),
            "google_sub": f"sub-{user}",
            "google_email": f"calendar-{seed.hex[:8]}@example.com",
            "refresh_token_ciphertext": b"gAAAAA-not-a-real-token-" + seed.bytes,
            "status": "connected",
            "granted_at": NOW,
            "updated_at": NOW,
        },
    }
    return rows[table] | overrides


def citation(**overrides: Any) -> dict[str, Any]:
    """A stored citation: references and address only (plan « Conversations et mémoire »)."""
    return {
        "n": 1,
        "chunk_id": str(uuid.uuid4()),
        "document_id": str(uuid.uuid4()),
        "knowledge_base_id": str(uuid.uuid4()),
        "address": {
            "location_kind": "page",
            "page_start": 1,
            "page_end": 1,
            "heading_path": ["Contrat"],
        },
    } | overrides


def drive_document_row(
    org: uuid.UUID, knowledge_base: uuid.UUID, item: uuid.UUID, **overrides: Any
) -> dict[str, Any]:
    """A pending Drive document (spec 006): no uploader, its Drive item instead (a real item of
    the organization: `item`), the provisional zero digest of a file not yet read."""
    row = document_row(org, uuid.uuid4())
    return (
        row
        | {
            "knowledge_base_id": knowledge_base,
            "uploaded_by": None,
            "drive_item_id": item,
            "sha256": "0" * 64,
        }
        | overrides
    )


def document_row(org: uuid.UUID, user: uuid.UUID) -> dict[str, Any]:
    """A pending document with a unique name and content (a real base: pass
    `knowledge_base_id=`)."""
    document = uuid.uuid4()
    name = f"Contrat {document.hex[:8]}.pdf"
    return {
        "id": document,
        "organization_id": org,
        "knowledge_base_id": uuid.uuid4(),
        "name": name,
        "name_key": name.lower(),
        "media_type": "pdf",
        "size_bytes": 1024,
        "sha256": hashlib.sha256(document.bytes).hexdigest(),
        "status": "pending",
        "error_reason": None,
        "page_count": None,
        "uploaded_by": user,
        "created_at": NOW,
        "updated_at": NOW,
        "indexed_at": None,
    }


@dataclass(frozen=True)
class TwoOrgs:
    """Acme (owner Alice) and Globex (owner Gina): one row of every organization table each, so
    one knowledge base per organization, whose only member is the organization's owner, and one
    pending document in that base with its ingestion job and one passage (written by the
    worker); one conversation of the owner, with one base, one RAG message and one row of each
    checkpoint table; spec 006: one Drive folder mounted on the base (held by the owner) and one
    item of its mirror (written by the worker); spec 007: one backfill state (as the migration
    writes it); spec 009: one configured agent of the owner, plugged into the base and shared by
    name with the owner (the only member: the isolation tests need a row, not a useful share);
    spec 012: one plan waiting for the owner's approval in the conversation, with one document;
    spec 013: the owner's spending of the month, with one reservation in progress; spec 018: one
    workflow of the owner, plugged into the base, and one of its runs, waiting for an answer with
    that reservation; spec 020: that workflow shared by name with its owner (as for the agent);
    spec 022: one sending of that run's result, in progress."""

    acme: uuid.UUID
    globex: uuid.UUID
    alice: uuid.UUID
    gina: uuid.UUID
    acme_invitation: uuid.UUID
    globex_invitation: uuid.UUID
    acme_kb: uuid.UUID
    globex_kb: uuid.UUID
    acme_document: uuid.UUID
    globex_document: uuid.UUID
    acme_chunk: uuid.UUID
    globex_chunk: uuid.UUID
    acme_conversation: uuid.UUID
    globex_conversation: uuid.UUID
    acme_mount: uuid.UUID
    globex_mount: uuid.UUID
    acme_item: uuid.UUID
    globex_item: uuid.UUID
    acme_agent: uuid.UUID
    globex_agent: uuid.UUID
    acme_analysis: uuid.UUID
    globex_analysis: uuid.UUID
    acme_workflow: uuid.UUID
    globex_workflow: uuid.UUID
    acme_run: uuid.UUID
    globex_run: uuid.UUID


# Organization tables written by forge_worker only (forge_app may not INSERT there), and the one
# filled by the migration only (spec 007).
WORKER_WRITTEN_TABLES = {"chunks", "document_previews", "drive_items"}
MIGRATION_FILLED_TABLES = {"search_backfill", "support_requests"}  # by the owner, below


@pytest.fixture
def two_orgs(clean_db: None) -> Iterator[TwoOrgs]:
    acme, globex = uuid.uuid4(), uuid.uuid4()
    invitations: dict[uuid.UUID, uuid.UUID] = {}
    bases: dict[uuid.UUID, uuid.UUID] = {}
    documents: dict[uuid.UUID, uuid.UUID] = {}
    chunks: dict[uuid.UUID, uuid.UUID] = {}
    conversations: dict[uuid.UUID, uuid.UUID] = {}
    mounts: dict[uuid.UUID, uuid.UUID] = {}
    items: dict[uuid.UUID, uuid.UUID] = {}
    agents: dict[uuid.UUID, uuid.UUID] = {}
    analyses: dict[uuid.UUID, uuid.UUID] = {}
    reservations: dict[uuid.UUID, uuid.UUID] = {}
    workflows: dict[uuid.UUID, uuid.UUID] = {}
    runs: dict[uuid.UUID, uuid.UUID] = {}
    missions: dict[uuid.UUID, uuid.UUID] = {}
    rules: dict[uuid.UUID, uuid.UUID] = {}
    sources: dict[uuid.UUID, uuid.UUID] = {}
    with connect_test_database("TEST_DATABASE_URL") as conn:
        alice = insert_user(conn, "Alice")
        gina = insert_user(conn, "Gina")
        conn.commit()
        for org, owner, name in ((acme, alice, "Acme"), (globex, gina, "Globex")):
            set_context(conn, org=org, user=owner)
            for table in ORG_TABLES:
                if table in WORKER_WRITTEN_TABLES | MIGRATION_FILLED_TABLES:
                    continue  # as forge_worker, or as the migration does (below)
                row = org_row(table, org, owner)
                if table == "organizations":
                    row["name"] = name
                if table == "invitations":
                    invitations[org] = row["id"]
                if table == "knowledge_bases":
                    bases[org] = row["id"]
                if table in ("knowledge_base_members", "documents", "drive_mounts"):
                    row["knowledge_base_id"] = bases[org]
                if table == "drive_mounts":
                    mounts[org] = row["id"]
                if table == "documents":
                    documents[org] = row["id"]
                if table == "ingestion_jobs":
                    row["document_id"] = documents[org]
                if table == "conversations":
                    conversations[org] = row["id"]
                if table in (
                    "conversation_knowledge_bases",
                    "conversation_messages",
                    "analyses",
                    "missions",
                ):
                    row["conversation_id"] = conversations[org]
                if table in (
                    "conversation_knowledge_bases",
                    "configured_agent_knowledge_bases",
                    "workflow_knowledge_bases",
                ):
                    row["knowledge_base_id"] = bases[org]
                if table == "configured_agents":
                    agents[org] = row["id"]
                if table == "agent_favorites":
                    row["agent_id"] = agents[org]
                if table == "analyses":
                    analyses[org] = row["id"]
                if table == "missions":
                    missions[org] = row["id"]
                if table == "email_batches":
                    row["mission_id"] = missions[org]
                if table == "email_rules":
                    rules[org] = row["id"]
                if table == "data_sources":
                    sources[org] = row["id"]
                if "source_id" in row:
                    row["source_id"] = sources[org]
                if table == "email_rule_contents":
                    row["rule_id"] = rules[org]
                if table == "analysis_documents":
                    row |= {
                        "analysis_id": analyses[org],
                        "document_id": documents[org],
                        "knowledge_base_id": bases[org],
                    }
                if table == "spending_reservations":
                    reservations[org] = row["id"]
                if table == "workflows":
                    workflows[org] = row["id"]
                if table == "result_exports":
                    row["run_id"] = runs[org]
                if table == "workflow_runs":
                    runs[org] = row["id"]
                    row |= {
                        "knowledge_base_ids": [bases[org]],
                        "reservation_id": reservations[org],
                    }
                if "workflow_id" in row:
                    row["workflow_id"] = workflows[org]
                if "agent_id" in row:
                    row["agent_id"] = agents[org]
                if table in CHECKPOINT_TABLES:
                    row["thread_id"] = thread_key(org, owner, conversations[org])
                insert(conn, table, row)
            conn.commit()  # ends the transaction: the context is gone
    with connect_test_database("TEST_DATABASE_WORKER_URL") as worker:
        for org, owner in ((acme, alice), (globex, gina)):
            set_context(worker, org=org)
            chunk = org_row(
                "chunks", org, owner, knowledge_base_id=bases[org], document_id=documents[org]
            )
            chunks[org] = chunk["id"]
            insert_chunk(worker, chunk)
            preview = org_row("document_previews", org, owner, document_id=documents[org])
            insert(worker, "document_previews", preview)
            item = org_row("drive_items", org, owner, mount_id=mounts[org])
            items[org] = item["id"]
            insert(worker, "drive_items", item)
            worker.commit()
    for org in (acme, globex):
        insert_backfill_state(org, remaining=3)
    insert_support_request(acme, alice)
    insert_support_request(globex, gina)
    yield TwoOrgs(
        acme,
        globex,
        alice,
        gina,
        invitations[acme],
        invitations[globex],
        bases[acme],
        bases[globex],
        documents[acme],
        documents[globex],
        chunks[acme],
        chunks[globex],
        conversations[acme],
        conversations[globex],
        mounts[acme],
        mounts[globex],
        items[acme],
        items[globex],
        agents[acme],
        agents[globex],
        analyses[acme],
        analyses[globex],
        workflows[acme],
        workflows[globex],
        runs[acme],
        runs[globex],
    )
