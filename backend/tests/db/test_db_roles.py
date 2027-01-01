"""Postgres roles and databases (AC-45, AC-46): introspection against the real test database."""

import re
import uuid
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from sqlalchemy.engine import make_url

from tests.conftest import BACKEND_DIR, connect_test_database, database_url_from_env, libpq_url
from tests.db.conftest import (
    NOW,
    ORG_TABLES,
    PERSONAL_TABLES,
    SPENDING_MONTH,
    TwoOrgs,
    insert,
    insert_user,
    org_row,
    set_context,
)
from tests.evaluations.test_surface import (
    ROUTES_ADDED_BY_006,
    ROUTES_ADDED_BY_009,
    ROUTES_ADDED_BY_012,
    ROUTES_ADDED_BY_013,
    ROUTES_ADDED_BY_014,
    ROUTES_ADDED_BY_015,
    ROUTES_ADDED_BY_017,
    ROUTES_ADDED_BY_018,
    ROUTES_ADDED_BY_020,
    ROUTES_ADDED_BY_021,
    ROUTES_ADDED_BY_022,
    ROUTES_ADDED_BY_023,
    ROUTES_ADDED_BY_024,
    ROUTES_ADDED_BY_028,
    ROUTES_ADDED_BY_030,
    ROUTES_ADDED_BY_031,
    ROUTES_ADDED_BY_033,
    ROUTES_ADDED_BY_035,
    ROUTES_ADDED_BY_036,
    ROUTES_ADDED_BY_037,
    ROUTES_ADDED_BY_038,
    ROUTES_ADDED_BY_039,
    ROUTES_ADDED_BY_040,
    ROUTES_ADDED_BY_041,
    ROUTES_ADDED_BY_042,
    ROUTES_ADDED_BY_043,
    ROUTES_ADDED_BY_044,
    ROUTES_ADDED_BY_045,
    ROUTES_ADDED_BY_047,
    ROUTES_ADDED_BY_048,
    ROUTES_ADDED_BY_049,
    ROUTES_ADDED_BY_050,
    ROUTES_ADDED_BY_051,
    ROUTES_ADDED_BY_052,
    ROUTES_ADDED_BY_053,
    ROUTES_ADDED_BY_054,
    ROUTES_ADDED_BY_056,
    ROUTES_ADDED_BY_059,
    ROUTES_ADDED_BY_062,
    ROUTES_ADDED_BY_063,
    ROUTES_AT_END_OF_004,
    route_inventory,
)
from tests.route_requests import inventory_app

# OID of the bootstrap superuser created by initdb (the image's POSTGRES_USER).
BOOTSTRAP_SUPERUSER_OID = 10


# Every login or group role of the platform (specs 001, 004, 013 and 018).
FORGE_ROLES = {
    "forge_owner",
    "forge_app",
    "forge_self_reader",
    "forge_worker",
    "forge_dispatcher",
    "forge_spending",
    "forge_expiry",
    "forge_eraser",
    "forge_support",
}


def test_no_role_bypasses_rls(pg_app: psycopg.Connection) -> None:
    # Not vacuous: every platform role exists, so every one of them is checked below.
    existing = {
        row[0]
        for row in pg_app.execute(
            "SELECT rolname FROM pg_roles WHERE rolname = ANY (%s)", (sorted(FORGE_ROLES),)
        ).fetchall()
    }
    assert existing == FORGE_ROLES
    rows = pg_app.execute(
        """
        SELECT rolname FROM pg_roles
        WHERE (rolbypassrls OR rolsuper) AND oid <> %s
        ORDER BY rolname
        """,
        (BOOTSTRAP_SUPERUSER_OID,),
    ).fetchall()
    assert rows == []


def test_roles_and_databases_exist(pg_app: psycopg.Connection) -> None:
    roles = {
        row[0]: row[1:]
        for row in pg_app.execute(
            """
            SELECT rolname, rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole
            FROM pg_roles
            WHERE rolname IN ('forge_owner', 'forge_app', 'forge_self_reader')
            """
        ).fetchall()
    }
    # (login, superuser, bypassrls, createdb, createrole)
    assert roles["forge_owner"][:3] == (True, False, False)
    assert roles["forge_app"] == (True, False, False, False, False)
    assert roles["forge_self_reader"][:3] == (False, False, False)

    owners = dict(
        pg_app.execute(
            """
            SELECT d.datname, pg_get_userbyid(d.datdba) FROM pg_database d
            WHERE d.datname IN ('forge', 'forge_test')
            """
        ).fetchall()
    )
    assert owners == {"forge": "forge_owner", "forge_test": "forge_owner"}

    # forge_owner may SET ROLE forge_self_reader (to give it functions) without inheriting it.
    grant = pg_app.execute(
        """
        SELECT m.inherit_option, m.set_option, m.admin_option FROM pg_auth_members m
        WHERE m.roleid = 'forge_self_reader'::regrole AND m.member = 'forge_owner'::regrole
        """
    ).fetchall()
    assert grant == [(False, True, False)]


# --- Spec 004, T003: forge_worker, forge_dispatcher and the vector extension ---------------
# Created by infra/postgres/initdb/20-knowledge-bases.sql (replayed by dev.ps1 and check.ps1).


def test_worker_and_dispatcher_roles(pg_app: psycopg.Connection) -> None:
    roles = {
        row[0]: row[1:]
        for row in pg_app.execute(
            """
            SELECT rolname, rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole
            FROM pg_roles
            WHERE rolname IN ('forge_worker', 'forge_dispatcher')
            """
        ).fetchall()
    }
    # (login, superuser, bypassrls, createdb, createrole)
    assert roles == {
        "forge_worker": (True, False, False, False, False),
        "forge_dispatcher": (False, False, False, False, False),
    }

    # Neither role is a member of any role (no inherited ownership or attributes).
    memberships = pg_app.execute(
        """
        SELECT member::regrole::text, roleid::regrole::text FROM pg_auth_members
        WHERE member IN ('forge_worker'::regrole, 'forge_dispatcher'::regrole)
        """
    ).fetchall()
    assert memberships == []

    # forge_owner may SET ROLE forge_dispatcher (to hand it the claim function) without
    # inheriting its privileges; nobody else is a member of forge_dispatcher.
    grants = pg_app.execute(
        """
        SELECT m.member::regrole::text, m.inherit_option, m.set_option, m.admin_option
        FROM pg_auth_members m WHERE m.roleid = 'forge_dispatcher'::regrole
        """
    ).fetchall()
    assert grants == [("forge_owner", False, True, False)]

    for database in ("forge", "forge_test"):
        allowed = pg_app.execute(
            "SELECT has_database_privilege('forge_worker', %s, 'CONNECT')", (database,)
        ).fetchone()
        assert allowed == (True,), database


def test_worker_logs_in_with_the_env_password() -> None:
    """TEST_DATABASE_WORKER_URL (.env) opens a session as forge_worker on forge_test: the
    replayed script gave the role the password of FORGE_WORKER_PASSWORD."""
    with connect_test_database("TEST_DATABASE_WORKER_URL") as conn:
        row = conn.execute("SELECT current_user, current_database()").fetchone()
    assert row == ("forge_worker", "forge_test")


def test_vector_extension_in_forge_and_forge_test(pg_app: psycopg.Connection) -> None:
    """pgvector is not a trusted extension: the superuser script creates it in both databases,
    so that migration 0004 (as forge_owner) finds it."""
    # Same server, same forge_app role, `forge` instead of `forge_test`.
    forge_url = make_url(database_url_from_env("TEST_DATABASE_URL")).set(database="forge")
    with psycopg.connect(
        libpq_url(forge_url.render_as_string(hide_password=False)), connect_timeout=5
    ) as forge:
        connections = {"forge_test": pg_app, "forge": forge}
        for database, conn in connections.items():
            row = conn.execute(
                """
                SELECT e.extversion, n.nspname FROM pg_extension e
                JOIN pg_namespace n ON n.oid = e.extnamespace
                WHERE e.extname = 'vector'
                """
            ).fetchone()
            assert row is not None, f"extension vector missing in {database}"
            assert row[1] == "public", database
            # The type is usable by the roles of the platform.
            assert conn.execute("SELECT '[1,2,3]'::vector(3)::text").fetchone() == ("[1,2,3]",)


# --- Spec 005, T001: the database of the evaluation campaigns (RP7) -------------------------
# Created by infra/postgres/initdb/30-evaluations.sql (replayed by dev.ps1 and check.ps1, right
# after 20-…). Not migrated here: the evaluation command migrates it before each campaign.

EVALUATION_DATABASE = "forge_eval"


def test_evaluation_database_exists_with_vector_and_worker_access(
    pg_app: psycopg.Connection,
) -> None:
    """FR-12, ADR-0006 decision 6: `forge_eval` lives in the same Postgres container, belongs to
    forge_owner, has the vector extension, and the API and worker roles can open a session on it
    with the test URLs, the database name replaced (no new environment variable)."""
    owner = pg_app.execute(
        "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s",
        (EVALUATION_DATABASE,),
    ).fetchone()
    assert owner is not None, (
        f"database {EVALUATION_DATABASE} is missing: run .\\scripts\\check.ps1 (or dev.ps1), which "
        "replays infra/postgres/initdb/30-evaluations.sql"
    )
    assert owner == ("forge_owner",)
    for role in ("forge_app", "forge_worker"):
        allowed = pg_app.execute(
            "SELECT has_database_privilege(%s, %s, 'CONNECT')", (role, EVALUATION_DATABASE)
        ).fetchone()
        assert allowed == (True,), role

    # Real sessions, as a campaign opens them.
    sessions = {"TEST_DATABASE_URL": "forge_app", "TEST_DATABASE_WORKER_URL": "forge_worker"}
    for variable, role in sessions.items():
        url = make_url(database_url_from_env(variable)).set(database=EVALUATION_DATABASE)
        with psycopg.connect(
            libpq_url(url.render_as_string(hide_password=False)), connect_timeout=5
        ) as conn:
            identity = conn.execute("SELECT current_user, current_database()").fetchone()
            assert identity == (role, EVALUATION_DATABASE)
            row = conn.execute(
                """
                SELECT n.nspname FROM pg_extension e
                JOIN pg_namespace n ON n.oid = e.extnamespace
                WHERE e.extname = 'vector'
                """
            ).fetchone()
            assert row == ("public",), f"extension vector missing in {EVALUATION_DATABASE}"
            assert conn.execute("SELECT '[1,2,3]'::vector(3)::text").fetchone() == ("[1,2,3]",)


# --- T004: RLS and minimal grants of forge_app (migration 0002) ----------------------------

# Global tables (constitution X whitelist): no organization, hence no RLS. `platform_spending`
# (spec 013, ADR-0015): a month and an amount, which no login role can read.
GLOBAL_TABLES = {
    "users",
    "sessions",
    "login_requests",
    "alembic_version",
    "platform_spending",
    "copilot_links",  # spec 042: looked up by its token, like a session
    # Spec 030: the proof of an erasure, of no organization any more; RLS forced all the same.
    "erased_organizations",
    # Spec 054: the public copy of the official MCP registry, written by the worker alone.
    "registry_servers",
    "registry_state",
}

# Exactly the "Droits forge_app" table of the plan.
APP_PRIVILEGES = {
    "users": {"SELECT", "INSERT", "UPDATE"},
    "sessions": {"SELECT", "INSERT", "UPDATE"},
    "login_requests": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "organizations": {"SELECT", "INSERT"},  # UPDATE: columns below (spec 030)
    "memberships": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "invitations": {"SELECT", "INSERT", "UPDATE"},
    "conversations": {"SELECT", "INSERT", "DELETE"},
    "audit_events": {"SELECT", "INSERT"},
    # Spec 004, plan « RLS et droits » (migration 0004).
    "knowledge_bases": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "knowledge_base_members": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # The API enqueues a job with its document; it can neither read nor reserve one.
    "documents": {"SELECT", "INSERT", "DELETE"},
    "ingestion_jobs": {"INSERT"},
    # Passages are read by the search; deleting a document deletes them by CASCADE. Those of a file
    # read at once are written by the API (spec 047): the columns below, without a vector.
    "chunks": {"SELECT"},
    # Spec 028 (migration 0023): served by the API, made by the worker, deleted by CASCADE.
    "document_previews": {"SELECT"},
    # Migration 0005: the memory of a RAG conversation is appended, never rewritten; the
    # checkpointer upserts and deletes its own rows.
    "conversation_knowledge_bases": {"SELECT", "INSERT"},
    "conversation_messages": {"SELECT", "INSERT"},
    "checkpoints": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "checkpoint_blobs": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "checkpoint_writes": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # Spec 006 (migration 0006): mount, unmount, take over; the mirror is the worker's.
    "drive_mounts": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "drive_items": {"SELECT"},
    # Personal tables: a person's own connection, and her authorization in progress (created,
    # then consumed).
    "drive_connections": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "drive_authorization_requests": {"SELECT", "INSERT", "DELETE"},
    # A reader's cached live checks (organization AND user).
    "drive_access_checks": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # Spec 009 (migration 0010): a configured agent (UPDATE: columns below), its bases and its
    # shares (plugged or shared, then removed; never changed).
    "configured_agents": {"SELECT", "INSERT", "DELETE"},
    "configured_agent_knowledge_bases": {"SELECT", "INSERT", "DELETE"},
    "configured_agent_shares": {"SELECT", "INSERT", "DELETE"},
    # Spec 015 (migration 0024): a version is never changed; a draft is (UPDATE: columns below).
    "configured_agent_versions": {"SELECT", "INSERT", "DELETE"},
    "configured_agent_drafts": {"SELECT", "INSERT", "DELETE"},
    # Spec 012 (migration 0011): a plan is written once, then moves from status to status
    # (UPDATE: columns below); no DELETE.
    "analyses": {"SELECT", "INSERT"},
    "analysis_documents": {"SELECT", "INSERT"},
    "missions": {"SELECT", "INSERT"},  # spec 033 (migration 0028): the same
    # Spec 013 (migration 0012): counted, then settled (UPDATE: columns below); no DELETE.
    # `platform_spending` is absent on purpose (ADR-0015).
    "person_spending": {"SELECT", "INSERT"},
    "spending_reservations": {"SELECT", "INSERT"},
    # Spec 018 (migration 0013): a workflow (UPDATE: columns below), its bases, and its runs,
    # which leave with it only.
    "workflows": {"SELECT", "INSERT", "DELETE"},
    "workflow_knowledge_bases": {"SELECT", "INSERT", "DELETE"},
    # Spec 020 (migration 0017): shared, then taken back; never changed.
    "workflow_shares": {"SELECT", "INSERT", "DELETE"},
    "workflow_runs": {"SELECT", "INSERT"},
    # Spec 022 (migration 0018): a person's authorization to send, like her Drive connection; a
    # sending is recorded, then gets its outcome (UPDATE: columns below), never deleted.
    "drive_export_connections": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "result_exports": {"SELECT", "INSERT"},
    # Spec 023 (migration 0019): a person's authorization to read her mail, likewise.
    "gmail_connections": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "calendar_connections": {"SELECT", "INSERT", "UPDATE", "DELETE"},  # spec 029 (migration 0036)
    # Spec 041 (migration 0038): a person's authorization to send an email, likewise; a batch (its
    # state: columns below), which goes with its Mission; the lines that count what left.
    "gmail_send_connections": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "email_batches": {"SELECT", "INSERT"},
    "email_sendings": {"SELECT", "INSERT", "DELETE"},
    # Spec 045 (migration 0040): a rule moves on (columns below) and goes with its method.
    "email_rules": {"SELECT", "INSERT"},
    "email_rule_contents": {"SELECT", "INSERT", "DELETE"},
    "regular_tasks": {"SELECT", "INSERT", "DELETE"},  # spec 063 (UPDATE: columns below)
    "agent_guides": {"SELECT", "INSERT", "DELETE"},  # spec 049 (UPDATE: columns below)
    "agent_favorites": {"SELECT", "INSERT", "DELETE"},  # spec 050
    "tool_servers": {"SELECT", "INSERT", "DELETE"},
    # Spec 056 (migration 0049; UPDATE: columns below).
    "tool_server_logins": {"SELECT", "INSERT"},
    "tool_server_connections": {"SELECT", "INSERT", "DELETE"},
    "tool_server_authorizations": {"SELECT", "INSERT", "DELETE"},
    "registry_servers": {"SELECT"},  # spec 054
    "registry_state": {"SELECT"},
    # Spec 052 (migration 0046; UPDATE: columns below).
    "data_sources": {"SELECT", "INSERT", "DELETE"},
    "data_source_people": {"SELECT", "INSERT", "DELETE"},
    "data_source_tables": {"SELECT", "INSERT", "DELETE"},
    "tool_server_tools": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "tool_confirmations": {"SELECT", "INSERT"},
    # Spec 042 (migration 0025): a link is claimed, used, then cut (UPDATE: columns below).
    "copilot_links": {"SELECT", "INSERT", "DELETE"},
    "copilot_forbidden_sites": {"SELECT", "INSERT", "DELETE"},
    "copilot_action_sites": {"SELECT", "INSERT", "DELETE"},  # spec 043 (migration 0039)
    # Spec 031 (migration 0027): a request is written by `app_request_support` only.
    "support_codes": {"SELECT", "INSERT"},
    "support_requests": {"SELECT"},
}
# Spec 030 (migration 0026): what the API changes of an organization. Not
# `deletion_started_at`: only the erasure writes it.
ORGANIZATION_WRITES = (
    "name",
    "allowed_model_ids",
    "default_model_id",
    "confidential_model_ids",
    "organization_limit_micros",
    "member_limit_micros",
    "guest_limit_micros",
    "result_export_enabled",
    "mail_access",
    "calendar_access",  # spec 029 (migration 0036)
    "mail_sending",  # spec 041 (migration 0038)
    "copilot_access",
    "copilot_acts",  # spec 043 (migration 0039)
    "result_files_enabled",  # spec 036 (migration 0031)
    "web_enabled",  # spec 037 (migration 0032)
    "web_only_listed",
    "web_sites",
    "public_data",  # spec 051 (migration 0045)
    "fast_model_id",  # spec 038 (migration 0033)
    "balanced_model_id",
    "strong_model_id",
    "mail_rules",  # spec 045 (migration 0040)
    "mail_sending_domain",  # spec 041 (migration 0038)
    "mail_batch_limit",
    "mail_person_limit",
    "mail_organization_limit",
    "deletion_requested_by",
    "deletion_requested_at",
    "deletion_due_at",
)
# Spec 030 (ADR-0025): the owner of the functions that erase an organization. The keys of what
# goes, and nothing written there.
ERASER_KEYS = {
    "conversations": "id",
    "workflow_runs": "id",
    "workflows": "id",
    "configured_agents": "id",
    "documents": "id",
    "drive_access_checks": "file_id",
    "knowledge_bases": "id",
    "tool_servers": "id",
    "copilot_forbidden_sites": "site",
    "spending_reservations": "id",
    "person_spending": "user_id",
    "invitations": "id",
    "memberships": "user_id",
    "audit_events": "id",
    "support_requests": "id",
    "support_codes": "code",
}
ERASER_PRIVILEGES = {table: {"DELETE"} for table in (*ERASER_KEYS, "organizations")} | {
    "erased_organizations": {"SELECT", "INSERT", "DELETE"}
}
# Spec 031 (ADR-0028): what the API decides of a request, never its reason nor its duration.
SUPPORT_WRITES = {
    "support_codes": ("code", "created_at"),
    "support_requests": (
        "status",
        "expires_at",
        "decided_at",
        "decided_by",
        "ended_at",
        "ended_by",
        "end_reason",
    ),
}
# Spec 031 (FR-9, FR-10): the columns of the sheet. Adding one here is a decision of the spec.
SUPPORT_PRIVILEGES = {"support_requests": {"SELECT", "INSERT"}}
SUPPORT_READS = {
    "organizations": ("id", "name", "created_at", *ORGANIZATION_WRITES[1:15], "deletion_due_at"),
    "memberships": ("organization_id", "user_id", "role"),
    "knowledge_bases": ("organization_id", "id", "created_at"),
    "documents": ("organization_id", "knowledge_base_id", "status", "error_reason"),
    "drive_mounts": (
        "organization_id",
        "id",
        "created_at",
        "state",
        "last_success_at",
        "suspension_reason",
    ),
    "person_spending": ("organization_id", "month", "used_micros"),
    "audit_events": (
        "organization_id",
        "id",
        "occurred_at",
        "action",
        "target_id",
        "outcome",
        "details",
    ),
    "support_codes": ("organization_id", "code"),
}
SUPPORT_AUDIT = (
    "organization_id",
    "occurred_at",
    "actor_user_id",
    "action",
    "target_type",
    "target_id",
    "outcome",
    "details",
)
DELETION_DATES = {
    ("organizations", column, "SELECT") for column in ("id", "deletion_due_at")
}  # the worker and the dispatcher: does this organization go on?
# Spec 009 (FR-3): the only columns of an agent the API may change. Its `kind`, its id, its
# organization and its creation date are fixed in the database.
AGENT_WRITES = (
    "owner_user_id",
    "name",
    "description",
    "instructions",
    "default_model_id",
    "shared_with_organization",
    "version",  # spec 015
    "suggested_questions",
    "updated_at",
)
# Spec 015 (migration 0024): the whole content of a draft, never its agent.
DRAFT_WRITES = (
    "revision",
    "name",
    "description",
    "instructions",
    "default_model_id",
    "knowledge_base_ids",
    "suggested_questions",
    "updated_at",
)
# Spec 012 (FR-5): the progress of an analysis, never its request, its maximum nor its documents.
ANALYSIS_WRITES = {
    "analyses": (
        *("status", "limits", "lease_expires_at", "finished_at", "message_id"),
        "truncated",  # spec 036 (migration 0031)
    ),
    "analysis_documents": ("reading",),
    # Spec 033: where its tasks are, never what was asked nor the plan.
    "missions": (
        "status",
        "task_states",
        "readings",
        "limits",
        "label",
        "outside",  # spec 044 (migration 0037)
        "ending",  # spec 034 (migration 0029)
        "findings",
        "revisions",
        "calculations",  # spec 035 (migration 0030)
        "web",  # spec 037 (migration 0032)
        "sending",
        "models",  # spec 038 (migration 0033)
        "executed",  # spec 039 (migration 0034)
        "unseen",  # spec 059 (migration 0050)
        "lease_expires_at",
        "finished_at",
        "message_id",
    ),
}
# Spec 041: where a batch is, never its Mission, its person nor its expiry.
EMAIL_WRITES = {
    "email_batches": (
        *("status", "reason", "version", "content", "states", "copy_to_me", "current"),
        *("claimed_at", "stop_requested", "confirmed_at", "active_at", "ended_at"),
    ),
    # Spec 045: neither its limits, its method, its end nor its person.
    "email_rules": (
        *("status", "reason", "ended_at", "last_counts", "sent_total", "last_sent_at"),
    ),
}
# Spec 049: what is answered and proposed, never whose it is, its level nor its end.
GUIDE_WRITES = {"agent_guides": ("revision", "confidential", "turns", "draft", "agent_id")}
# Spec 063: when it is done and where its results go, never what was agreed to.
REGULAR_WRITES = {
    "regular_tasks": (
        *("conversation_id", "cadence", "weekday", "month_day", "at_minute", "timezone"),
        *("status", "reason", "next_at", "last_at", "claimed_until"),
    )
}
# Spec 013: the counter of a person, and the end of a reservation, never its amount nor its month.
SPENDING_WRITES = {
    "person_spending": ("used_micros",),
    "spending_reservations": ("spent_micros", "settled_at"),
}
# Spec 018: what a person changes of a workflow; the progress of a run, never what was launched
# (steps, blocks, model, bases, maximum), nor whose it is.
WORKFLOW_WRITES = {
    "workflows": (
        "name",
        "description",
        "default_model_id",
        "steps",
        "updated_at",
        # Spec 020 (migration 0017): given to someone else, shared, its steps numbered again.
        "owner_user_id",
        "shared_with_organization",
        "revision",
        "method",  # spec 039 (migration 0034)
    ),
    "workflow_runs": (
        "status",
        "ended_reason",
        "step_index",
        "pending",
        "answers",
        "citations",
        "spent_micros",
        "reservation_id",
        "worked_seconds",
        "approvals",
        "model_calls",
        "input_tokens",
        "output_tokens",
        "limits",
        "lease_expires_at",
        "deadline",
        "finished_at",
        # Spec 023 (migration 0019): how many emails were found, then kept at the approval.
        "emails_found",
        "emails_kept",
    ),
}
# Spec 022: the outcome of a sending, never its run, its person, its confirmation nor its kind.
RESULT_EXPORT_WRITES = {"result_exports": ("outcome", "finished_at")}
TOOL_SERVER_WRITES = {
    "tool_servers": (
        *("name", "url", "host", "level", "secret_ciphertext", "updated_at"),
        # Spec 054 (migration 0048).
        *("disabled", "tested_at", "test_outcome", "resource_count", "prompt_count"),
        *("registry_name", "registry_version"),
    ),
    # Spec 056: the tokens of a connection, never whose it is.
    "tool_server_connections": (
        *("connection_id", "tokens_ciphertext", "status", "lease_until"),
        *("granted_at", "updated_at"),
    ),
    "registry_state": ("requested_at",),
    "tool_confirmations": ("status", "decided_at"),
    # Spec 052: everything of a database but its organization; of a table, what is shown of it.
    "data_sources": (
        "name",
        "kind",
        "host",
        "port",
        "database",
        "username",
        "password_ciphertext",
        "certificate",
        "level",
        "audience",
        "updated_at",
    ),
    "data_source_tables": ("label", "columns"),
    # Spec 053 (migration 0047): when the source of a taken file was read again, unchanged.
    "documents": ("origin", "updated_at"),
}
# Spec 018 (ADR-0016): the owner of the functions that end the runs nobody will answer. It gives a
# reservation back and erases a waiting text without reading it: neither `pending`, nor `answers`,
# nor `steps` are among its reads. DELETE (spec 020, migration 0016): the runs of a deleted
# workflow, once their end is written.
EXPIRY_PRIVILEGES = {
    "spending_reservations": {"SELECT"},
    "person_spending": {"SELECT"},
    "workflow_runs": {"DELETE"},
    "conversations": {"DELETE"},
    "documents": {"DELETE"},  # spec 047: a file read at once, past its end
    "email_sendings": {"DELETE"},  # spec 041: after seven days
    "email_rule_contents": {"DELETE"},  # spec 045: once the rule is over
    "agent_guides": {"DELETE"},  # spec 049
}
# Spec 041 (migration 0038): what ends a batch, never its content, which it erases all the same.
EXPIRY_EMAIL_READS = (
    *("id", "organization_id", "user_id", "status", "states", "set_aside"),
    *("expires_at", "active_at"),
)
EXPIRY_RUN_READS = (
    "id",
    "organization_id",
    "user_id",
    "workflow_id",
    "model_id",
    "status",
    "deadline",
    "reservation_id",
    "spent_micros",
    "blocks",
    "approvals",
    "model_calls",
    "input_tokens",
    "output_tokens",
    "limits",
    # Spec 020 (migration 0016): the runs cut by a crash, and those of a deleted workflow.
    "lease_expires_at",
    "finished_at",
    "ended_reason",
    "deleted_workflow_id",
    # Spec 023 (migration 0019): the source and the numbers of emails, for the journal.
    "source",
    "emails_found",
    "emails_kept",
)
EXPIRY_WRITES = {
    "regular_tasks": ("claimed_until",),  # spec 063
    "workflow_runs": (
        "workflow_id",
        "deleted_workflow_id",
        "status",
        "ended_reason",
        "pending",
        "answers",
        "deadline",
        "lease_expires_at",
        "finished_at",
    ),
    "spending_reservations": ("spent_micros", "settled_at"),
    "person_spending": ("used_micros",),
    "email_batches": (
        *("status", "reason", "content", "states", "current", "claimed_at", "ended_at"),
    ),
    "email_rules": ("status", "reason", "ended_at"),
}
# Owner of `app_count_platform_spending`, and nothing else than the total of the platform.
SPENDING_PRIVILEGES = {"platform_spending": {"SELECT", "INSERT", "UPDATE"}}
# Spec 004: the worker and the dispatcher, table by table (plan « RLS et droits »). Nothing on
# the bases; on the members, the role of the holders of Drive mounts only (columns below).
WORKER_PRIVILEGES: dict[str, set[str]] = {
    # Spec 006: + INSERT and DELETE (the document of a Drive file), + INSERT (its content job).
    "documents": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "ingestion_jobs": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "chunks": {"SELECT", "INSERT", "DELETE"},  # a document's passages, replaced all at once
    "document_previews": {"SELECT", "INSERT", "DELETE"},  # replaced all at once too (spec 028)
    "audit_events": {"INSERT"},  # `document.rejected_dangerous`, entry without actor
    # Spec 006: schedule, lease, state and holder of a mount, its purge (never a creation); the
    # mirror of its folder.
    "drive_mounts": {"SELECT", "UPDATE", "DELETE"},
    "drive_items": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # The connections of the holders of its organization's mounts (UPDATE: columns below).
    "drive_connections": {"SELECT"},
    # Spec 007 (migration 0008): the backfill state of its organization (UPDATE: columns below).
    "search_backfill": {"SELECT"},
    # Spec 054: the copy of the registry; what is withdrawn is marked, never deleted.
    "registry_servers": {"SELECT", "INSERT", "UPDATE"},
    "registry_state": {"SELECT", "UPDATE"},
}
# Reached only through app_claim_ingestion_job and app_claim_drive_mount, which it owns. On
# `drive_mounts`: column grants only (below), what the claim reads and the lease it takes.
# Spec 007: the backfill state of every organization, read only (`app_search_backfill_status`).
DISPATCHER_PRIVILEGES: dict[str, set[str]] = {
    "ingestion_jobs": {"SELECT", "UPDATE"},
    "search_backfill": {"SELECT"},
}
DISPATCHER_MOUNT_READS = (
    "id",
    "organization_id",
    "purge_at",
    "next_sync_at",
    "sync_requested_at",
    "delayed_until",
    "sync_lease_token",
    "sync_lease_expires_at",
)
DISPATCHER_MOUNT_WRITES = ("sync_lease_token", "sync_lease_expires_at")
# Column-level grants (spec 006), beyond the table-level ones: the worker marks a holder's
# connection « to renew » and changes nothing else of it; it reads the role of the holders, and
# nothing else of the members (migration 0007).
HOLDER_ROLE_READS = {
    "memberships": ("organization_id", "user_id", "role"),
    "knowledge_base_members": ("organization_id", "knowledge_base_id", "user_id", "role"),
}
# Spec 047 (migration 0041): neither a base nor a vector.
IMMEDIATE_PASSAGE_WRITES = (
    *("id", "organization_id", "conversation_id", "user_id", "document_id", "ordinal", "text"),
    *("heading_path", "page_start", "page_end", "location_kind", "token_count", "created_at"),
    "search_vector",
)
COLUMN_PRIVILEGES: dict[str, set[tuple[str, str, str]]] = {
    "forge_app": {("configured_agents", column, "UPDATE") for column in AGENT_WRITES}
    | {
        (table, column, "UPDATE")
        for table, columns in (
            ANALYSIS_WRITES
            | SPENDING_WRITES
            | WORKFLOW_WRITES
            | RESULT_EXPORT_WRITES
            | TOOL_SERVER_WRITES
            | SUPPORT_WRITES
            | EMAIL_WRITES
            | GUIDE_WRITES
            | REGULAR_WRITES
            | {
                "organizations": ORGANIZATION_WRITES,
                "configured_agent_drafts": DRAFT_WRITES,
                "conversations": (
                    *("title", "title_key", "last_message_at", "unasked_until"),
                    "confidential",  # spec 040: never back to false, a trigger refuses it
                ),
                "conversation_knowledge_bases": ("active",),
                "conversation_messages": ("discarded",),
                "copilot_links": ("token_hash", "claimed_at", "last_used_at", "revoked_at"),
            }
        ).items()
        for column in columns
    }
    | {("chunks", column, "INSERT") for column in IMMEDIATE_PASSAGE_WRITES}
    | {("registry_state", "requested_at", "INSERT")},  # spec 054: to ask for an update
    "forge_spending": set(),
    "forge_expiry": {("workflow_runs", column, "SELECT") for column in EXPIRY_RUN_READS}
    | {(table, column, "UPDATE") for table, columns in EXPIRY_WRITES.items() for column in columns}
    | {
        ("conversations", col, "SELECT")
        for col in (
            "id",
            "organization_id",
            "user_id",
            "last_message_at",
            "unasked_until",
            "trial_agent_id",  # spec 015: a trial ends after 24 hours
        )
    }
    | {
        ("documents", col, "SELECT")
        for col in (
            *("organization_id", "conversation_id", "size_bytes", "preview_bytes"),
            *("id", "expires_at"),  # spec 047
        )
    }
    | {("memberships", col, "SELECT") for col in ("organization_id", "user_id")}
    | {("email_batches", col, "SELECT") for col in EXPIRY_EMAIL_READS}
    | {("email_sendings", col, "SELECT") for col in ("sent_at", "recipient")}
    | {
        ("email_rules", col, "SELECT")
        for col in ("id", "organization_id", "user_id", "status", "ends_at")
    }
    | {("email_rule_contents", "rule_id", "SELECT"), ("agent_guides", "expires_at", "SELECT")}
    | {  # spec 063: which one is due, never what it asks
        ("regular_tasks", col, "SELECT")
        for col in ("id", "organization_id", "user_id", "status", "next_at", "claimed_until")
    },
    "forge_eraser": {
        (table, column, "SELECT")
        for table, key in ERASER_KEYS.items()
        for column in ("organization_id", key)
    }
    | {("organizations", column, "SELECT") for column in ("id", *ORGANIZATION_WRITES[-3:])}
    | {("organizations", "deletion_started_at", right) for right in ("SELECT", "UPDATE")},
    "forge_support": {
        (table, column, "SELECT") for table, columns in SUPPORT_READS.items() for column in columns
    }
    | {("audit_events", column, "INSERT") for column in SUPPORT_AUDIT}
    | {("support_requests", column, "UPDATE") for column in ("status", "ended_at", "end_reason")},
    "forge_worker": DELETION_DATES
    | {
        ("drive_connections", "status", "UPDATE"),
        ("drive_connections", "updated_at", "UPDATE"),
        # Spec 007 (migration 0008): the search terms of a passage, written by the backfill and
        # by a Drive renaming.
        ("chunks", "search_vector", "UPDATE"),
        # Spec 011: a context refresh replaces just the vector and preserves the passage.
        ("chunks", "embedding", "UPDATE"),
        # The count of the passages left and the end of the backfill of its organization.
        ("search_backfill", "remaining", "UPDATE"),
        ("search_backfill", "completed_at", "UPDATE"),
    }
    | {
        (table, column, "SELECT")
        for table, columns in HOLDER_ROLE_READS.items()
        for column in columns
    },
    "forge_dispatcher": {("drive_mounts", column, "SELECT") for column in DISPATCHER_MOUNT_READS}
    | {("drive_mounts", column, "UPDATE") for column in DISPATCHER_MOUNT_WRITES}
    | DELETION_DATES,
}


# Spec 006 (ADR-0007, decision 4): the only policy of forge_app on a personal table.
PERSONAL_POLICY = "(user_id = app_current_user())"


def unprotected_tables(
    conn: psycopg.Connection, personal: Iterable[str] = PERSONAL_TABLES
) -> list[str]:
    """Problems that break the rule « global (whitelisted), personal (closed list) or
    organization-protected »."""
    rows = conn.execute(
        """
        SELECT c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity,
               EXISTS (SELECT 1 FROM pg_attribute a
                       WHERE a.attrelid = c.oid AND a.attname = 'organization_id'
                         AND NOT a.attisdropped),
               EXISTS (SELECT 1 FROM pg_policy p
                       WHERE p.polrelid = c.oid AND 'forge_app'::regrole = ANY (p.polroles)),
               ARRAY(SELECT p.polcmd::text
                            || ' ' || coalesce(pg_get_expr(p.polqual, p.polrelid), '')
                            || ' / ' || coalesce(pg_get_expr(p.polwithcheck, p.polrelid), '')
                     FROM pg_policy p
                     WHERE p.polrelid = c.oid
                       AND ('forge_app'::regrole = ANY (p.polroles) OR 0 = ANY (p.polroles)))
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
        ORDER BY c.relname
        """
    ).fetchall()
    personal = set(personal)
    expected_personal = f"* {PERSONAL_POLICY} / {PERSONAL_POLICY}"
    problems = []
    for name, kind, rls, force, has_org, app_policy, app_policies in rows:
        if kind in ("v", "m"):
            problems.append(f"{name}: views bypass the RLS of their tables")
            continue
        if name in GLOBAL_TABLES:
            continue
        if name in personal:
            if not (rls and force):
                problems.append(f"{name}: row level security not enabled AND forced")
            if not app_policies:
                problems.append(f"{name}: no personal policy TO forge_app")
            if any(policy != expected_personal for policy in app_policies):
                problems.append(f"{name}: a policy TO forge_app is not {PERSONAL_POLICY}")
            if has_org:
                problems.append(f"{name}: a personal table has no organization_id")
            continue
        if not (has_org or name == "organizations"):
            problems.append(f"{name}: no organization_id column")
        if not (rls and force):
            problems.append(f"{name}: row level security not enabled AND forced")
        if not app_policy:
            problems.append(f"{name}: no policy TO forge_app")
    return problems


def test_app_role_cannot_bypass_rls(migrated_db: object, pg_app: psycopg.Connection) -> None:
    attrs = pg_app.execute(
        "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    assert pg_app.info.user == "forge_app"
    assert attrs == (False, False)
    owned = pg_app.execute(
        """
        SELECT 'class ' || relname FROM pg_class WHERE relowner = 'forge_app'::regrole
        UNION ALL SELECT 'function ' || proname FROM pg_proc WHERE proowner = 'forge_app'::regrole
        UNION ALL SELECT 'schema ' || nspname FROM pg_namespace
                  WHERE nspowner = 'forge_app'::regrole
        UNION ALL SELECT 'type ' || typname FROM pg_type WHERE typowner = 'forge_app'::regrole
        UNION ALL SELECT 'database ' || datname FROM pg_database
                  WHERE datdba = 'forge_app'::regrole
        """
    ).fetchall()
    assert owned == []
    # No role membership either (it could carry another role's ownership or attributes).
    memberships = pg_app.execute(
        "SELECT roleid::regrole::text FROM pg_auth_members WHERE member = 'forge_app'::regrole"
    ).fetchall()
    assert memberships == []


def test_every_table_is_global_or_org_protected(
    migrated_db: object, pg_owner: psycopg.Connection
) -> None:
    # The guard first proves it catches an unprotected table (synthetic, rolled back).
    with pg_owner.transaction(force_rollback=True):
        pg_owner.execute("CREATE TABLE guard_probe (id uuid, organization_id uuid)")
        pg_owner.execute("CREATE TABLE guard_probe_no_org (id uuid)")
        pg_owner.execute("CREATE VIEW guard_probe_view AS SELECT 1 AS one")
        flagged = unprotected_tables(pg_owner)
    assert "guard_probe: row level security not enabled AND forced" in flagged
    assert "guard_probe: no policy TO forge_app" in flagged
    assert "guard_probe_no_org: no organization_id column" in flagged
    assert "guard_probe_view: views bypass the RLS of their tables" in flagged

    # Spec 006: a personal table (closed list) needs RLS forced and the policy of forge_app on
    # the current user, and that policy only (permissive policies add up).
    with pg_owner.transaction(force_rollback=True):
        probes = {"guard_personal_none", "guard_personal_wide", "guard_personal_ok"}
        for probe in sorted(probes):
            pg_owner.execute(f"CREATE TABLE {probe} (user_id uuid)")
            pg_owner.execute(f"ALTER TABLE {probe} ENABLE ROW LEVEL SECURITY")
            pg_owner.execute(f"ALTER TABLE {probe} FORCE ROW LEVEL SECURITY")
        for probe in ("guard_personal_wide", "guard_personal_ok"):
            pg_owner.execute(
                f"CREATE POLICY own ON {probe} TO forge_app "
                "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
            )
        pg_owner.execute(
            "CREATE POLICY wide ON guard_personal_wide FOR SELECT TO forge_app USING (true)"
        )
        flagged = unprotected_tables(pg_owner, personal=set(PERSONAL_TABLES) | probes)
    assert "guard_personal_none: no personal policy TO forge_app" in flagged
    assert f"guard_personal_wide: a policy TO forge_app is not {PERSONAL_POLICY}" in flagged
    assert not [problem for problem in flagged if problem.startswith("guard_personal_ok")]

    assert unprotected_tables(pg_owner) == []
    # Not vacuous: every personal table exists and is checked as such.
    existing = pg_owner.execute(
        "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
        "AND relname = ANY (%s)",
        (list(PERSONAL_TABLES),),
    ).fetchall()
    assert sorted(row[0] for row in existing) == sorted(PERSONAL_TABLES)


def table_privileges(conn: psycopg.Connection, role: str) -> dict[str, set[str]]:
    """Table-level privileges of `role` in `public`. Read from the catalog (`aclexplode`):
    `information_schema` only shows the grants of the current user's roles."""
    rows = conn.execute(
        """
        SELECT c.relname, a.privilege_type
        FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
        WHERE c.relnamespace = 'public'::regnamespace AND a.grantee = %s::regrole
        """,
        (role,),
    ).fetchall()
    granted: dict[str, set[str]] = {}
    for table, privilege in rows:
        granted.setdefault(table, set()).add(privilege)
    return granted


def column_privileges(conn: psycopg.Connection, role: str) -> list[tuple[object, ...]]:
    """Column-level grants of `role` beyond its table-level ones."""
    return conn.execute(
        """
        SELECT c.relname, a.attname, x.privilege_type
        FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
        CROSS JOIN LATERAL aclexplode(a.attacl) x
        WHERE c.relnamespace = 'public'::regnamespace AND x.grantee = %s::regrole
          AND NOT has_table_privilege(%s, c.oid, x.privilege_type)
        """,
        (role, role),
    ).fetchall()


def test_app_table_privileges_are_exactly_the_plan(
    migrated_db: object, pg_app: psycopg.Connection
) -> None:
    expected = {
        "forge_app": APP_PRIVILEGES,
        "forge_worker": WORKER_PRIVILEGES,
        "forge_dispatcher": DISPATCHER_PRIVILEGES,
        "forge_spending": SPENDING_PRIVILEGES,
        "forge_expiry": EXPIRY_PRIVILEGES,
        "forge_eraser": ERASER_PRIVILEGES,
        "forge_support": SUPPORT_PRIVILEGES,
    }
    for role, privileges in expected.items():
        assert table_privileges(pg_app, role) == privileges, role
        # No column-level grant sneaking around the table-level ones, but the plan's.
        assert set(column_privileges(pg_app, role)) == COLUMN_PRIVILEGES[role], role


def test_worker_policies_on_members_are_read_only(
    migrated_db: object, pg_owner: psycopg.Connection
) -> None:
    """Migration 0007: the worker's only policies on the members are FOR SELECT, for it alone."""
    policies = pg_owner.execute(
        """
        SELECT c.relname, p.polname, p.polcmd, cardinality(p.polroles)
        FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        WHERE 'forge_worker'::regrole = ANY (p.polroles) AND c.relname = ANY (%s)
        ORDER BY c.relname
        """,
        (list(HOLDER_ROLE_READS),),
    ).fetchall()
    assert policies == [
        ("knowledge_base_members", "worker_holder_roles", "r", 1),
        ("memberships", "worker_holder_roles", "r", 1),
    ]


def test_audit_table_is_append_only_for_app(
    migrated_db: object, pg_app: psycopg.Connection
) -> None:
    privileges = {
        privilege: pg_app.execute(
            "SELECT has_table_privilege('audit_events', %s)", (privilege,)
        ).fetchone()[0]  # type: ignore[index]
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "TRIGGER")
    }
    assert privileges == {
        "SELECT": True,
        "INSERT": True,
        "UPDATE": False,
        "DELETE": False,
        "TRUNCATE": False,
        "TRIGGER": False,
    }
    for statement in (
        "UPDATE audit_events SET outcome = 'success'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
            pg_app.execute(statement)
        pg_app.rollback()


def test_test_database_is_postgres_with_forced_rls(
    migrated_db: object, pg_app: psycopg.Connection
) -> None:
    database, version = pg_app.execute(
        "SELECT current_database(), current_setting('server_version_num')::int"
    ).fetchone()  # type: ignore[misc]
    assert database == "forge_test"
    assert version >= 180000
    forced = dict(
        pg_app.execute(
            """
            SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class
            WHERE relnamespace = 'public'::regnamespace
              AND relname = ANY (%s)
            """,
            (sorted(ORG_TABLES),),
        ).fetchall()
    )
    assert forced == dict.fromkeys(ORG_TABLES, True)


# --- T005: SECURITY DEFINER whitelist (forge_self_reader) ---------------------------------

FROZEN_SEARCH_PATH = ["search_path=pg_catalog, public"]  # no hijack by a homonym
SELF_READER_FUNCTION = (
    "forge_self_reader",  # owner: NOLOGIN, no BYPASSRLS, its own read-only policies
    FROZEN_SEARCH_PATH,
    "s",  # STABLE
    False,  # EXECUTE revoked from PUBLIC
    True,  # EXECUTE granted to forge_app
    False,  # not to forge_worker
)
# The whitelist (each one justified in its spec's plan).
SECURITY_DEFINER_WHITELIST = {
    "app_organization_attachment_bytes": (
        "forge_expiry",
        FROZEN_SEARCH_PATH,
        "s",
        False,
        True,
        False,
    ),
    "app_expire_conversations": ("forge_expiry", FROZEN_SEARCH_PATH, "v", False, False, True),
    # Spec 047: by the worker, and by the API before it adds a file.
    "app_expire_attachments": ("forge_expiry", FROZEN_SEARCH_PATH, "v", False, True, True),
    # Spec 063 (ADR-0048): the regular task that is due, across organizations, by its identifiers.
    "app_claim_regular_task": ("forge_expiry", FROZEN_SEARCH_PATH, "v", False, True, False),
    # Spec 049: likewise, before a new start.
    "app_expire_agent_guides": ("forge_expiry", FROZEN_SEARCH_PATH, "v", False, True, True),
    "app_delete_member_conversations": (
        "forge_expiry",
        FROZEN_SEARCH_PATH,
        "v",
        False,
        True,
        False,
    ),
    # Spec 030 (ADR-0025): the erasure of an organization whose date is reached. The function
    # chooses it; the worker alone calls.
    **{
        name: ("forge_eraser", FROZEN_SEARCH_PATH, "v", False, False, True)
        for name in ("app_erase_organization", "app_finish_erasure", "app_purge_erasures")
    },
    # Spec 031 (ADR-0028): the support access. Its owner reads the columns of the sheet, of the
    # organizations that accepted the current person.
    **{
        name: ("forge_support", FROZEN_SEARCH_PATH, volatility, False, True, False)
        for name, volatility in (
            ("app_request_support", "v"),
            ("app_my_support_requests", "s"),
            ("app_read_support_sheet", "v"),
        )
    },
    "app_end_support_accesses": ("forge_support", FROZEN_SEARCH_PATH, "v", False, False, True),
    "app_my_memberships": SELF_READER_FUNCTION,
    "app_my_pending_invitations": SELF_READER_FUNCTION,
    "app_my_invitation": SELF_READER_FUNCTION,
    # Spec 004 (plan P1, P16): the worker's job reservation, across organizations.
    "app_claim_ingestion_job": (
        "forge_dispatcher",  # owner: NOLOGIN, no BYPASSRLS, a policy on ingestion_jobs only
        FROZEN_SEARCH_PATH,
        "v",  # VOLATILE: it updates the job
        False,  # EXECUTE revoked from PUBLIC
        False,  # the API cannot reserve a job
        True,  # the worker only
    ),
    # Spec 006 (plan P5): the worker's reservation of a mount to synchronize or purge, across
    # organizations, without seeing their data (identifiers and purpose only).
    "app_claim_drive_mount": (
        "forge_dispatcher",
        FROZEN_SEARCH_PATH,
        "v",  # VOLATILE: it takes the lease
        False,  # EXECUTE revoked from PUBLIC
        False,  # the API cannot reserve a mount
        True,  # the worker only
    ),
    # Spec 007 (plan P9): the organizations whose passages still lack search terms, across
    # organizations, without seeing their data (identifiers and counters only), read only.
    "app_search_backfill_status": (
        "forge_dispatcher",
        FROZEN_SEARCH_PATH,
        "s",  # STABLE: it reads the state, changes nothing
        False,  # EXECUTE revoked from PUBLIC
        False,  # no organization view shows it (FR-20)
        True,  # the worker only
    ),
    # Spec 013 (ADR-0015): the total of the platform, which the API may move under a cap but
    # never read: the function answers true or false. The only one that writes for the API.
    "app_count_platform_spending": (
        "forge_spending",  # owner: NOLOGIN, no BYPASSRLS, rights on `platform_spending` only
        FROZEN_SEARCH_PATH,
        "v",  # VOLATILE: it moves the total
        False,  # EXECUTE revoked from PUBLIC
        True,  # the API only (and forge_expiry, spec 018)
        False,  # the worker spends nothing
    ),
    # Spec 018 (ADR-0016): the end of a waiting run past its time, across organizations, without
    # seeing its texts (identifiers, counters and cost only).
    "app_expire_workflow_run": (
        "forge_expiry",  # owner: NOLOGIN, no BYPASSRLS, reads neither text nor answer
        FROZEN_SEARCH_PATH,
        "v",  # VOLATILE: it ends the run
        False,  # EXECUTE revoked from PUBLIC
        False,  # the API ends the runs of its person only
        True,  # the worker only
    ),
    # Spec 018 (FR-8, ADR-0016): the end of the runs of a person who leaves the active
    # organization, whom the administrator removes without seeing her rows.
    "app_end_member_workflow_runs": (
        "forge_expiry",
        FROZEN_SEARCH_PATH,
        "v",
        False,  # EXECUTE revoked from PUBLIC
        True,  # the API only, in the active organization only
        False,
    ),
    # Spec 041 (ADR-0034): the end of the emails that nobody confirmed, or follows any more.
    "app_expire_email_batch": ("forge_expiry", FROZEN_SEARCH_PATH, "v", False, False, True),
    # Spec 045 (ADR-0035): the end of a rule at its date.
    "app_expire_email_rule": ("forge_expiry", FROZEN_SEARCH_PATH, "v", False, False, True),
    # Spec 020 (FR-12, ADR-0016 amended): the end of the runs of a workflow whose people lose it,
    # or that is deleted, and which the person who acts must not see.
    "app_end_workflow_runs": (
        "forge_expiry",
        FROZEN_SEARCH_PATH,
        "v",
        False,  # EXECUTE revoked from PUBLIC
        True,  # the API only, in the active organization only
        False,
    ),
}


def security_definer_functions(conn: psycopg.Connection) -> dict[str, tuple[object, ...]]:
    """Every SECURITY DEFINER function outside the system schemas, with its safety settings."""
    rows = conn.execute(
        """
        SELECT p.proname, pg_get_userbyid(p.proowner), p.proconfig, p.provolatile,
               has_function_privilege('public', p.oid, 'EXECUTE'),
               has_function_privilege('forge_app', p.oid, 'EXECUTE'),
               has_function_privilege('forge_worker', p.oid, 'EXECUTE')
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema')
        """
    ).fetchall()
    return {row[0]: row[1:] for row in rows}


def test_security_definer_functions_are_whitelisted(
    migrated_db: object, pg_owner: psycopg.Connection
) -> None:
    # The guard first proves it sees a synthetic SECURITY DEFINER function (rolled back).
    with pg_owner.transaction(force_rollback=True):
        pg_owner.execute(
            "CREATE FUNCTION guard_probe() RETURNS int LANGUAGE sql SECURITY DEFINER AS 'SELECT 1'"
        )
        assert "guard_probe" in security_definer_functions(pg_owner)

    assert security_definer_functions(pg_owner) == SECURITY_DEFINER_WHITELIST


def test_self_reader_is_read_only(migrated_db: object, pg_owner: psycopg.Connection) -> None:
    """forge_self_reader can read what its policies allow, write nothing, create nothing."""
    writes = pg_owner.execute(
        """
        SELECT c.relname, w.privilege FROM pg_class c
        CROSS JOIN (VALUES ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE')) AS w(privilege)
        WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
          AND has_table_privilege('forge_self_reader', c.oid, w.privilege)
        """
    ).fetchall()
    assert writes == []
    can_create = pg_owner.execute(
        "SELECT has_schema_privilege('forge_self_reader', 'public', 'CREATE')"
    ).fetchone()
    assert can_create == (False,)
    policies = pg_owner.execute(
        """
        SELECT c.relname, p.polcmd FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        WHERE 'forge_self_reader'::regrole = ANY (p.polroles)
        """
    ).fetchall()
    assert sorted(policies) == [("invitations", "r"), ("memberships", "r"), ("organizations", "r")]


# --- Spec 004, T007 and spec 006, T008: forge_dispatcher, owner of the claim functions only ---


def test_dispatcher_only_touches_jobs_mount_leases_and_backfill_state(
    migrated_db: object, pg_owner: psycopg.Connection
) -> None:
    """P16 of 004, P5 of 006, P9 of 007: forge_dispatcher reaches `ingestion_jobs` (SELECT,
    UPDATE), in `drive_mounts` only the columns the claim reads and the lease it takes, and reads
    `search_backfill` (identifiers and counters), through policies of its own, and nothing else
    (never a passage); it owns the two claim functions and the backfill status, and nothing
    else; it creates nothing."""
    assert table_privileges(pg_owner, "forge_dispatcher") == DISPATCHER_PRIVILEGES
    assert (
        set(column_privileges(pg_owner, "forge_dispatcher"))
        == COLUMN_PRIVILEGES["forge_dispatcher"]
    )
    policies = pg_owner.execute(
        """
        SELECT c.relname, p.polcmd, pg_get_expr(p.polqual, p.polrelid),
               pg_get_expr(p.polwithcheck, p.polrelid), cardinality(p.polroles)
        FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        WHERE 'forge_dispatcher'::regrole = ANY (p.polroles)
        ORDER BY c.relname
        """
    ).fetchall()
    assert policies == [
        ("drive_mounts", "*", "true", "true", 1),
        ("ingestion_jobs", "*", "true", "true", 1),
        # Spec 030: the organizations that are about to go, by their date.
        ("organizations", "r", "(deletion_due_at IS NOT NULL)", None, 1),
        ("search_backfill", "r", "true", None, 1),  # read only
    ]

    owned = pg_owner.execute(
        """
        SELECT 'class ' || relname FROM pg_class WHERE relowner = 'forge_dispatcher'::regrole
        UNION ALL SELECT 'function ' || proname FROM pg_proc
                  WHERE proowner = 'forge_dispatcher'::regrole
        UNION ALL SELECT 'schema ' || nspname FROM pg_namespace
                  WHERE nspowner = 'forge_dispatcher'::regrole
        UNION ALL SELECT 'type ' || typname FROM pg_type
                  WHERE typowner = 'forge_dispatcher'::regrole
        """
    ).fetchall()
    assert sorted(owned) == [
        ("function app_claim_drive_mount",),
        ("function app_claim_ingestion_job",),
        ("function app_search_backfill_status",),
    ]
    can_create = pg_owner.execute(
        "SELECT has_schema_privilege('forge_dispatcher', 'public', 'CREATE')"
    ).fetchone()
    assert can_create == (False,)  # granted for the hand-over only, then revoked

    # Under its identity (forge_owner may SET ROLE to it): the jobs and the mounts' leases,
    # nothing else.
    for statement in (
        "SELECT name FROM documents",
        "SELECT id FROM knowledge_bases",
        "SELECT name FROM organizations",
        "SELECT id FROM users",
        "INSERT INTO ingestion_jobs (id) VALUES (gen_random_uuid())",
        "DELETE FROM ingestion_jobs",
        "INSERT INTO audit_events (organization_id) VALUES (gen_random_uuid())",
        # Spec 006.
        "SELECT folder_name FROM drive_mounts",
        "SELECT holder_user_id FROM drive_mounts",
        "SELECT * FROM drive_mounts",
        "UPDATE drive_mounts SET state = 'suspended'",
        "UPDATE drive_mounts SET next_sync_at = next_sync_at",
        "DELETE FROM drive_mounts",
        "INSERT INTO drive_mounts (id) VALUES (gen_random_uuid())",
        "SELECT id FROM drive_items",
        "SELECT user_id FROM drive_connections",
        "SELECT user_id FROM drive_authorization_requests",
        "SELECT file_id FROM drive_access_checks",
        # Spec 007: the state is read only; the passages and their terms are out of reach.
        "UPDATE search_backfill SET remaining = 0",
        "DELETE FROM search_backfill",
        "INSERT INTO search_backfill (organization_id, remaining) VALUES (gen_random_uuid(), 0)",
        "SELECT search_vector FROM chunks",
        "SELECT id FROM chunks",
    ):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_dispatcher")
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
                pg_owner.execute(statement)
    pg_owner.rollback()


# --- Spec 007, T010: the backfill state is the operator's, never an organization view's ------


def test_backfill_state_is_hidden_from_the_api(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """AC-19, FR-20 (plan P9): forge_app can neither read `search_backfill` (even in the context
    of its organization) nor execute `app_search_backfill_status`; no route reads it (the route
    inventory of the platform is unchanged, and no module of the API names them). The worker,
    without any context, gets the state of every organization: identifiers and counters only."""
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    for statement in (
        "SELECT organization_id, remaining FROM search_backfill",
        "SELECT * FROM app_search_backfill_status()",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
            pg_app.execute(statement)
        pg_app.rollback()
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    pg_app.rollback()

    routes = route_inventory(inventory_app())
    assert routes == (
        ROUTES_AT_END_OF_004
        | ROUTES_ADDED_BY_006
        | ROUTES_ADDED_BY_009
        | ROUTES_ADDED_BY_012
        | ROUTES_ADDED_BY_013
        | ROUTES_ADDED_BY_018
        | ROUTES_ADDED_BY_020
        | ROUTES_ADDED_BY_021
        | ROUTES_ADDED_BY_022
        | ROUTES_ADDED_BY_023
        | ROUTES_ADDED_BY_024
        | ROUTES_ADDED_BY_014
        | ROUTES_ADDED_BY_017
        | ROUTES_ADDED_BY_028
        | ROUTES_ADDED_BY_015
        | ROUTES_ADDED_BY_042
        | ROUTES_ADDED_BY_030
        | ROUTES_ADDED_BY_031
        | ROUTES_ADDED_BY_033
        | ROUTES_ADDED_BY_035
        | ROUTES_ADDED_BY_036
        | ROUTES_ADDED_BY_037
        | ROUTES_ADDED_BY_038
        | ROUTES_ADDED_BY_039
        | ROUTES_ADDED_BY_040
        | ROUTES_ADDED_BY_041
        | ROUTES_ADDED_BY_043
        | ROUTES_ADDED_BY_044
        | ROUTES_ADDED_BY_045
        | ROUTES_ADDED_BY_047
        | ROUTES_ADDED_BY_048
        | ROUTES_ADDED_BY_049
        | ROUTES_ADDED_BY_050
        | ROUTES_ADDED_BY_051
        | ROUTES_ADDED_BY_052
        | ROUTES_ADDED_BY_053
        | ROUTES_ADDED_BY_054
        | ROUTES_ADDED_BY_056
        | ROUTES_ADDED_BY_059
        | ROUTES_ADDED_BY_062
        | ROUTES_ADDED_BY_063
    )
    api_sources = [
        path
        for folder in ("api", "services", "schemas", "core", "auth", "agents")
        for path in (BACKEND_DIR / "app" / folder).rglob("*.py")
    ]
    assert api_sources
    for path in api_sources:
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(search_backfill|app_search_backfill_status)\b", source), path

    state = pg_worker.execute(
        "SELECT organization_id, remaining, completed_at FROM app_search_backfill_status()"
    ).fetchall()
    pg_worker.rollback()
    assert sorted(state) == sorted([(two_orgs.acme, 3, None), (two_orgs.globex, 3, None)])


# --- Spec 013, T001: the total of the platform, out of the API's reach (ADR-0015) --------------


def test_platform_spending_is_hidden_from_the_api(
    two_orgs: TwoOrgs, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """FR-20, ADR-0015: `forge_app` neither reads nor writes `platform_spending`; the function
    moves the total under the cap and answers a boolean, never an amount; no other role executes
    it, but forge_expiry (spec 018), which gives amounts back without reading the table either;
    its owner cannot log in, inherits nothing and reaches this table only."""
    count = "SELECT app_count_platform_spending(%s, %s, %s)"
    month = SPENDING_MONTH

    def counted(delta: int, cap: int | None) -> object:
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        row = pg_app.execute(count, (month, delta, cap)).fetchone()
        pg_app.commit()
        assert row is not None and len(row) == 1
        return row[0]

    # The first amount of a month, up to the cap exactly, one micro-dollar above, a refund (no
    # cap), then the room it gives back.
    assert counted(600, 1000) is True
    assert counted(400, 1000) is True
    assert counted(1, 1000) is False
    assert counted(-300, None) is True
    assert counted(301, 1000) is False
    assert counted(300, 1000) is True
    # `forge_owner` owns the table (it has no RLS): the only way to read the amount here.
    total = pg_owner.execute("SELECT month, used_micros FROM platform_spending").fetchall()
    assert total == [(month, 1000)]
    pg_owner.rollback()
    returned = pg_app.execute(
        "SELECT pg_get_function_result('app_count_platform_spending(date, bigint, bigint)'"
        "::regprocedure)"
    ).fetchone()
    assert returned == ("boolean",)
    pg_app.rollback()

    for statement in (
        "SELECT used_micros FROM platform_spending",
        "SELECT month FROM platform_spending",
        "SELECT count(*) FROM platform_spending",
        "INSERT INTO platform_spending (month, used_micros) VALUES ('2026-12-01', 0)",
        "UPDATE platform_spending SET used_micros = 0",
        "DELETE FROM platform_spending",
        "TRUNCATE platform_spending",
    ):
        set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
            pg_app.execute(statement)
        pg_app.rollback()

    # Every other role of the platform, on the table and on the function.
    others = sorted(FORGE_ROLES - {"forge_app", "forge_owner", "forge_spending"})
    for role in others:
        reached = pg_owner.execute(
            "SELECT has_table_privilege(%(r)s, 'platform_spending',"
            " 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE'), has_function_privilege(%(r)s,"
            " 'app_count_platform_spending(date, bigint, bigint)', 'EXECUTE')",
            {"r": role},
        ).fetchone()
        assert reached == (False, role == "forge_expiry"), role

    # Its owner: no login, a member of nothing, handed over by `forge_owner` without inheritance;
    # the rights of one table, one function, no creation.
    attributes = pg_owner.execute(
        "SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole,"
        " has_schema_privilege(oid, 'public', 'CREATE') FROM pg_roles"
        " WHERE rolname = 'forge_spending'"
    ).fetchall()
    assert attributes == [(False, False, False, False, False, False)]
    members = pg_owner.execute(
        "SELECT roleid::regrole::text, member::regrole::text, inherit_option, set_option,"
        " admin_option FROM pg_auth_members"
        " WHERE 'forge_spending'::regrole IN (roleid, member)"
    ).fetchall()
    assert members == [("forge_spending", "forge_owner", False, True, False)]
    assert table_privileges(pg_owner, "forge_spending") == SPENDING_PRIVILEGES
    owned = pg_owner.execute(
        "SELECT proname FROM pg_proc WHERE proowner = 'forge_spending'::regrole"
        " UNION ALL SELECT relname FROM pg_class WHERE relowner = 'forge_spending'::regrole"
    ).fetchall()
    assert owned == [("app_count_platform_spending",)]


# --- Spec 018, T001: the runs that nobody will answer any more (ADR-0016) -----------------------

EXPIRE = "SELECT * FROM app_expire_workflow_run(%s, %s)"  # migration 0014
END_MEMBER = "SELECT * FROM app_end_member_workflow_runs(%s, %s)"
END_WORKFLOW = "SELECT * FROM app_end_workflow_runs(%s, %s, %s, %s)"  # migration 0016
MARGIN = timedelta(minutes=10)  # what the worker leaves to a slow server, after the lease
DEADLINE = NOW + timedelta(hours=24)  # of the sample run
NEXT_MONTH = date(2026, 12, 1)
# What the journal needs (FR-35, R1): identifiers, a model, counters, closed lists and a cost.
ENDED_RUN_COLUMNS = {
    "run_id",
    "workflow_id",
    "model_id",
    "blocks",
    "approvals",
    "model_calls",
    "input_tokens",
    "output_tokens",
    "limits",
    "spent_micros",
    # Spec 023 (migration 0019, plan P12): the source, and the emails found and kept.
    "source",
    "emails_found",
    "emails_kept",
}


def add_run(
    conn: psycopg.Connection,
    org: uuid.UUID,
    user: uuid.UUID,
    *,
    amount: int = 3_000_000,
    month: date = SPENDING_MONTH,
    workflow: uuid.UUID | None = None,
    **values: Any,
) -> uuid.UUID:
    """A run of `user` in `org`, of `workflow` or else of a new one of theirs, waiting unless told
    otherwise, whose rest (`amount`) is set aside in `month`: counted for the person and for the
    platform."""
    set_context(conn, org=org, user=user)
    if workflow is None:
        new = org_row("workflows", org, user)
        insert(conn, "workflows", new)
        workflow = new["id"]
    reservation = org_row(
        "spending_reservations", org, user, month=month, amount_micros=amount, expires_at=DEADLINE
    )
    conn.execute("SELECT app_count_platform_spending(%s, %s, NULL)", (month, amount))
    conn.execute(
        "INSERT INTO person_spending (organization_id, user_id, month, used_micros)"
        " VALUES (%s, %s, %s, %s) ON CONFLICT (organization_id, user_id, month)"
        " DO UPDATE SET used_micros = person_spending.used_micros + EXCLUDED.used_micros",
        (org, user, month, amount),
    )
    insert(conn, "spending_reservations", reservation)
    run = org_row(
        "workflow_runs",
        org,
        user,
        workflow_id=workflow,
        reservation_id=reservation["id"],
        **values,
    )
    insert(conn, "workflow_runs", run)
    conn.commit()
    run_id: uuid.UUID = run["id"]
    return run_id


AT_WORK = {
    "status": "running",
    "pending": None,
    "deadline": None,
    "lease_expires_at": NOW + timedelta(minutes=6),
}
# Stopped while at work, its end still to be written: it keeps the lease of its last call.
STOPPED = AT_WORK | {"status": "stopped", "answers": None}


def rows_as_dicts(
    conn: psycopg.Connection, statement: str, values: tuple[Any, ...]
) -> list[dict[str, Any]]:
    cursor = conn.execute(statement, values)
    assert cursor.description is not None
    names = [column.name for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def run_state(
    conn: psycopg.Connection, org: uuid.UUID, user: uuid.UUID, run: uuid.UUID
) -> tuple[Any, ...]:
    """(status, reason, anything left of its texts, lease, deadline, finished_at)"""
    set_context(conn, org=org, user=user)
    row = conn.execute(
        "SELECT status, ended_reason, pending IS NOT NULL OR answers IS NOT NULL,"
        " lease_expires_at, deadline, finished_at FROM workflow_runs WHERE id = %s",
        (run,),
    ).fetchone()
    conn.rollback()
    assert row is not None
    return tuple(row)


def used_by(conn: psycopg.Connection, org: uuid.UUID, user: uuid.UUID) -> dict[date, int]:
    set_context(conn, org=org, user=user)
    rows = conn.execute(
        "SELECT month, used_micros FROM person_spending WHERE user_id = %s", (user,)
    ).fetchall()
    conn.rollback()
    return dict(rows)


def used_on_platform(conn: psycopg.Connection) -> dict[date, int]:
    rows = conn.execute("SELECT month, used_micros FROM platform_spending").fetchall()
    conn.rollback()
    return dict(rows)


def test_expiry_role_reads_no_text(
    two_orgs: TwoOrgs,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    """ADR-0016, FR-33, FR-34: forge_expiry erases the waiting text and the answers without being
    able to read them, nor the steps; the worker does not read the table at all; each function is
    executed by its role only, and tells identifiers, counters and a cost."""
    # Its attributes: no login, no RLS bypass, a member of nothing; handed over by forge_owner.
    attributes = pg_owner.execute(
        "SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole,"
        " has_schema_privilege(oid, 'public', 'CREATE') FROM pg_roles"
        " WHERE rolname = 'forge_expiry'"
    ).fetchall()
    assert attributes == [(False, False, False, False, False, False)]
    members = pg_owner.execute(
        "SELECT roleid::regrole::text, member::regrole::text, inherit_option, set_option,"
        " admin_option FROM pg_auth_members WHERE 'forge_expiry'::regrole IN (roleid, member)"
    ).fetchall()
    assert members == [("forge_expiry", "forge_owner", False, True, False)]
    owned = pg_owner.execute(
        "SELECT proname FROM pg_proc WHERE proowner = 'forge_expiry'::regrole"
        " UNION ALL SELECT relname FROM pg_class WHERE relowner = 'forge_expiry'::regrole"
        " ORDER BY 1"
    ).fetchall()
    assert owned == [
        ("app_claim_regular_task",),
        ("app_delete_member_conversations",),
        ("app_end_member_workflow_runs",),
        ("app_end_workflow_runs",),
        ("app_expire_agent_guides",),
        ("app_expire_attachments",),
        ("app_expire_conversations",),
        ("app_expire_email_batch",),
        ("app_expire_email_rule",),
        ("app_expire_workflow_run",),
        ("app_organization_attachment_bytes",),
    ]
    policies = pg_owner.execute(
        "SELECT c.relname, cardinality(p.polroles) FROM pg_policy p"
        " JOIN pg_class c ON c.oid = p.polrelid"
        " WHERE 'forge_expiry'::regrole = ANY (p.polroles) ORDER BY 1"
    ).fetchall()
    assert policies == [
        ("agent_guides", 1),
        ("agent_guides", 1),
        ("conversations", 1),
        ("conversations", 1),
        ("documents", 1),
        ("documents", 1),
        ("documents", 1),
        ("email_batches", 1),
        ("email_rule_contents", 1),
        ("email_rules", 1),
        ("email_sendings", 1),
        ("memberships", 1),
        ("person_spending", 1),
        ("regular_tasks", 1),
        ("spending_reservations", 1),
        ("workflow_runs", 1),
    ]

    # Under its identity: every text is out of reach, and so is everything it has no use for.
    for statement in (
        "SELECT pending FROM workflow_runs",
        "SELECT answers FROM workflow_runs",
        "SELECT steps FROM workflow_runs",
        "SELECT citations FROM workflow_runs",
        "SELECT * FROM workflow_runs",
        "UPDATE workflow_runs SET ended_reason = pending::text",
        "UPDATE workflow_runs SET answers = NULL RETURNING answers",
        "UPDATE workflow_runs SET spent_micros = 0",
        "UPDATE workflow_runs SET user_id = user_id",
        "SELECT created_at FROM workflow_runs",
        "DELETE FROM workflow_runs RETURNING answers",
        "SELECT id FROM workflows",
        "SELECT workflow_id FROM workflow_knowledge_bases",
        "SELECT user_id FROM workflow_shares",
        "SELECT role FROM memberships",
        "SELECT name FROM documents",
        "SELECT used_micros FROM platform_spending",
        "UPDATE spending_reservations SET amount_micros = 0",
        "DELETE FROM spending_reservations",
        "INSERT INTO audit_events (organization_id) VALUES (gen_random_uuid())",
    ):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_expiry")
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
                pg_owner.execute(statement)
    pg_owner.rollback()

    # The worker, even in the context of the organization and of the person.
    for table in ("workflow_runs", "workflows", "workflow_knowledge_bases", "workflow_shares"):
        set_context(pg_worker, org=two_orgs.acme, user=two_orgs.alice)
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(f"SELECT organization_id FROM {table}")
        pg_worker.rollback()

    # Each function by its role only.
    executed_by = {
        signature: {
            role
            for role in FORGE_ROLES - {"forge_expiry"}  # its owner
            if pg_owner.execute(
                "SELECT has_function_privilege(%s, %s, 'EXECUTE')", (role, signature)
            ).fetchone()
            == (True,)
        }
        for signature in (
            "app_expire_workflow_run(timestamptz, integer)",
            "app_end_member_workflow_runs(uuid, timestamptz)",
            "app_end_workflow_runs(uuid, uuid[], boolean, timestamptz)",
        )
    }
    assert executed_by == {
        "app_expire_workflow_run(timestamptz, integer)": {"forge_worker"},
        "app_end_member_workflow_runs(uuid, timestamptz)": {"forge_app"},
        "app_end_workflow_runs(uuid, uuid[], boolean, timestamptz)": {"forge_app"},
    }
    set_context(pg_app, org=two_orgs.acme, user=two_orgs.alice)
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
        pg_app.execute(EXPIRE, (DEADLINE, 0))
    pg_app.rollback()
    everyone: tuple[Any, ...] = (two_orgs.acme_workflow, [], False, NOW)
    for statement, values in ((END_MEMBER, (two_orgs.alice, NOW)), (END_WORKFLOW, everyone)):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
            pg_worker.execute(statement, values)
        pg_worker.rollback()

    # What they tell. The platform counts the two sample reservations first.
    pg_app.execute("SELECT app_count_platform_spending(%s, 640000, NULL)", (SPENDING_MONTH,))
    pg_app.commit()
    now = DEADLINE + timedelta(minutes=1)
    columns = {}
    for conn, statement, values in (
        (pg_worker, EXPIRE, (now, 0)),
        (pg_app, END_MEMBER, (two_orgs.alice, now)),
        (pg_app, END_WORKFLOW, everyone),
    ):
        set_context(conn, org=two_orgs.acme, user=two_orgs.alice)
        [columns[statement]] = [set(row) for row in rows_as_dicts(conn, statement, values)]
        conn.rollback()
    assert columns == {
        EXPIRE: ENDED_RUN_COLUMNS | {"organization_id", "user_id", "status", "ended_reason"},
        END_MEMBER: ENDED_RUN_COLUMNS | {"previous_status"},
        END_WORKFLOW: ENDED_RUN_COLUMNS | {"user_id"},
    }


def test_end_member_runs_stays_in_the_active_organization(
    two_orgs: TwoOrgs, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """FR-8, AC-4: Eve leaves Acme, whose administrator sees none of her rows. Her run at work is
    stopped and keeps its reservation, which its own stream gives back; those that wait end, their
    text erased and their rest given back to the month it came from. Nothing of Alice's moves, nor
    of Eve's in Globex."""
    acme, globex, alice = two_orgs.acme, two_orgs.globex, two_orgs.alice
    eve = insert_user(pg_app, "Eve")
    pg_app.commit()
    for org in (acme, globex):
        set_context(pg_app, org=org, user=eve)
        insert(pg_app, "memberships", org_row("memberships", org, eve, role="member"))
        pg_app.commit()
    november = add_run(pg_app, acme, eve, amount=3_000_000, approvals=1, limits=["volume"])
    december = add_run(pg_app, acme, eve, amount=500_000, month=NEXT_MONTH)
    at_work = add_run(pg_app, acme, eve, amount=2_000_000, **AT_WORK)
    elsewhere = add_run(pg_app, globex, eve, amount=700_000)
    alices = add_run(pg_app, acme, alice, amount=900_000)
    assert used_on_platform(pg_owner) == {SPENDING_MONTH: 6_600_000, NEXT_MONTH: 500_000}

    now = NOW + timedelta(hours=1)
    set_context(pg_app, org=acme, user=alice)
    assert pg_app.execute("SELECT DISTINCT user_id FROM workflow_runs").fetchall() == [(alice,)]
    ended = {row["run_id"]: row for row in rows_as_dicts(pg_app, END_MEMBER, (eve, now))}
    pg_app.commit()

    assert {run: row["previous_status"] for run, row in ended.items()} == {
        november: "waiting",
        december: "waiting",
        at_work: "running",
    }
    told = ended[november]
    assert (told["approvals"], told["limits"], told["spent_micros"]) == (1, ["volume"], 1_000_000)
    assert told["blocks"] == ["search", "approve", "read", "write"]
    for run in (november, december):
        assert run_state(pg_app, acme, eve, run) == (
            "stopped",
            "member_left",
            False,
            None,
            None,
            now,
        )
    # Its stream still has to tell what it used: no `finished_at` until then, and the lease stays,
    # for the worker if the stream is dead (spec 020, FR-21).
    stopped = ("stopped", "member_left", False, AT_WORK["lease_expires_at"], None, None)
    assert run_state(pg_app, acme, eve, at_work) == stopped
    assert used_by(pg_app, acme, eve) == {SPENDING_MONTH: 2_000_000, NEXT_MONTH: 0}

    for org, person, run in ((globex, eve, elsewhere), (acme, alice, alices)):
        assert run_state(pg_app, org, person, run)[0] == "waiting"
    assert used_by(pg_app, globex, eve) == {SPENDING_MONTH: 700_000}
    assert used_on_platform(pg_owner) == {SPENDING_MONTH: 3_600_000, NEXT_MONTH: 0}

    # A second time, or without any active organization: nothing left to end.
    set_context(pg_app, org=acme, user=alice)
    assert pg_app.execute(END_MEMBER, (eve, now)).fetchall() == []
    pg_app.rollback()
    assert pg_app.execute(END_MEMBER, (eve, now)).fetchall() == []
    pg_app.commit()
    assert run_state(pg_app, globex, eve, elsewhere)[0] == "waiting"
    assert used_on_platform(pg_owner) == {SPENDING_MONTH: 3_600_000, NEXT_MONTH: 0}


def test_expire_run_ends_one_and_gives_back_once(
    clean_db: None,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    """FR-18, FR-19, AC-12: called by the worker without any context, one waiting run per call,
    the oldest time limit first, from its time on and not before; a run that somebody holds (an
    approval under way) is skipped; its rest returns once to the month it came from."""
    acme, globex = uuid.uuid4(), uuid.uuid4()
    alice, gina = insert_user(pg_app, "Alice"), insert_user(pg_app, "Gina")
    pg_app.commit()
    for org, owner in ((acme, alice), (globex, gina)):
        set_context(pg_app, org=org, user=owner)
        insert(pg_app, "organizations", org_row("organizations", org, owner))
        insert(pg_app, "memberships", org_row("memberships", org, owner))
        pg_app.commit()
    first = add_run(pg_app, acme, alice, amount=3_000_000)
    second = add_run(pg_app, globex, gina, amount=500_000, deadline=DEADLINE + timedelta(minutes=1))
    # Already settled, by whatever ended it: nothing is given back a second time.
    settled = add_run(
        pg_app, globex, gina, amount=200_000, deadline=DEADLINE + timedelta(minutes=2)
    )
    # Its stream is alive: `test_expire_run_ends_cut_runs` for the others.
    alive = AT_WORK | {"lease_expires_at": DEADLINE + timedelta(hours=1, minutes=1)}
    at_work = add_run(pg_app, acme, alice, amount=1_000_000, **alive)
    set_context(pg_app, org=globex, user=gina)
    pg_app.execute(
        "UPDATE spending_reservations SET spent_micros = 200000, settled_at = %s"
        " WHERE id = (SELECT reservation_id FROM workflow_runs WHERE id = %s)",
        (NOW, settled),
    )
    pg_app.commit()
    assert used_on_platform(pg_owner) == {SPENDING_MONTH: 4_700_000}

    def expire(now: datetime) -> list[uuid.UUID]:
        rows = rows_as_dicts(pg_worker, EXPIRE, (now, 0))
        pg_worker.commit()
        return [row["run_id"] for row in rows]

    assert expire(DEADLINE - timedelta(minutes=1)) == []
    late = DEADLINE + timedelta(hours=1)

    # Alice's transaction holds the oldest one: the worker takes the next, without waiting.
    set_context(pg_app, org=acme, user=alice)
    pg_app.execute("SELECT id FROM workflow_runs WHERE id = %s FOR UPDATE", (first,))
    pg_worker.execute("SET statement_timeout = '5s'")
    pg_worker.commit()
    assert expire(late) == [second]
    pg_app.rollback()
    expired = ("expired", None, False, None, None, late)
    assert run_state(pg_app, globex, gina, second) == expired
    assert run_state(pg_app, acme, alice, first)[0] == "waiting"
    assert used_by(pg_app, globex, gina) == {SPENDING_MONTH: 200_000}
    assert used_on_platform(pg_owner) == {SPENDING_MONTH: 4_200_000}

    assert expire(late) == [first]
    assert run_state(pg_app, acme, alice, first) == expired
    assert used_by(pg_app, acme, alice) == {SPENDING_MONTH: 1_000_000}  # the run at work

    assert expire(late) == [settled]
    assert run_state(pg_app, globex, gina, settled) == expired
    assert used_by(pg_app, globex, gina) == {SPENDING_MONTH: 200_000}

    assert expire(late) == []  # each one once, and never a run at work
    assert run_state(pg_app, acme, alice, at_work)[0] == "running"
    assert used_on_platform(pg_owner) == {SPENDING_MONTH: 1_200_000}


def test_expire_run_passes_over_the_first_ones(
    two_orgs: TwoOrgs,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    """T018 (migration 0014): `p_skip` passes over the oldest overdue runs, those that just failed:
    they stay as they are, their rest set aside, and free again after the transaction. A run that
    somebody holds is not counted among them. Null, or below 0: none is passed over."""
    acme, alice = two_orgs.acme, two_orgs.alice
    runs = [
        add_run(pg_app, acme, alice, amount=100_000, deadline=DEADLINE - timedelta(hours=10 - n))
        for n in range(6)
    ]
    now = DEADLINE - timedelta(hours=1)  # the sample run is not overdue

    def expire(skip: int | None) -> list[uuid.UUID]:
        rows = rows_as_dicts(pg_worker, EXPIRE, (now, skip))
        return [row["run_id"] for row in rows]

    before = run_state(pg_app, acme, alice, runs[0])
    assert expire(2) == [runs[2]]
    # Passed over, but held until this transaction ends: another worker would take none of them.
    set_context(pg_app, org=acme, user=alice)
    held = "SELECT id FROM workflow_runs WHERE id = ANY (%s) FOR UPDATE SKIP LOCKED"
    assert pg_app.execute(held, (runs[:4],)).fetchall() == [(runs[3],)]
    pg_app.rollback()
    pg_worker.commit()
    assert [run_state(pg_app, acme, alice, run) for run in runs[:2]] == [
        (*before[:4], d, None)
        for d in (DEADLINE - timedelta(hours=10), DEADLINE - timedelta(hours=9))
    ]

    # The oldest is being approved: the first free one is passed over, the next one ends.
    set_context(pg_app, org=acme, user=alice)
    pg_app.execute("SELECT id FROM workflow_runs WHERE id = %s FOR UPDATE", (runs[0],))
    assert expire(1) == [runs[3]]
    pg_worker.commit()
    pg_app.rollback()

    for skip, expected in ((None, [runs[0]]), (-1, [runs[1]]), (2, []), (1, [runs[5]])):
        assert expire(skip) == expected, skip
        pg_worker.commit()
    assert expire(0) == [runs[4]]
    pg_worker.commit()
    assert used_on_platform(pg_owner) == {SPENDING_MONTH: 0}


# --- Spec 020, T001: the runs cut by a crash of the server, and those of a workflow lost ---------


def erased(conn: psycopg.Connection, org: uuid.UUID, user: uuid.UUID, run: uuid.UUID) -> bool:
    set_context(conn, org=org, user=user)
    found = conn.execute("SELECT id FROM workflow_runs WHERE id = %s", (run,)).fetchall()
    conn.rollback()
    return found == []


def test_expire_run_ends_cut_runs(
    two_orgs: TwoOrgs,
    pg_owner: psycopg.Connection,
    pg_app: psycopg.Connection,
    pg_worker: psycopg.Connection,
) -> None:
    """Spec 020, FR-21, AC-20: a run at work, or stopped at work, whose stream is dead, ends ten
    minutes after its lease and not before: « interrupted », or still « stopped » with its reason.
    What it set aside stays counted, and its cost says so. A run whose stream is alive is left
    alone. The rows of a deleted workflow go once their end is written, and only then."""
    acme, globex = two_orgs.acme, two_orgs.globex
    alice, gina = two_orgs.alice, two_orgs.gina
    lease = NOW + timedelta(minutes=6)
    later = lease + timedelta(minutes=1)
    cut = add_run(pg_app, acme, alice, amount=2_000_000, spent_micros=500_000, **AT_WORK)
    stopped = add_run(
        pg_app,
        globex,
        gina,
        amount=300_000,
        spent_micros=0,
        **STOPPED | {"lease_expires_at": later, "ended_reason": "member_left"},
    )
    # Of a deleted workflow: one whose end is still to be written, one that is over.
    gone = {"workflow_id": None, "deleted_workflow_id": uuid.uuid4()}
    detached, over = (
        add_run(pg_app, acme, alice, amount=100_000, spent_micros=0) for _ in range(2)
    )
    for run, lease_of_it, finished in (
        (detached, later + timedelta(minutes=1), None),
        (over, None, NOW),
    ):
        pg_owner.execute("SET LOCAL ROLE forge_expiry")  # forge_app moves no run to another one
        pg_owner.execute(
            "UPDATE workflow_runs SET status = 'stopped', ended_reason = 'access_lost',"
            " pending = NULL, answers = NULL, deadline = NULL, lease_expires_at = %s,"
            " finished_at = %s, workflow_id = NULL, deleted_workflow_id = %s WHERE id = %s",
            (lease_of_it, finished, gone["deleted_workflow_id"], run),
        )
        pg_owner.commit()
    alive = add_run(
        pg_app, globex, gina, amount=100_000, **AT_WORK | {"lease_expires_at": NOW + MARGIN * 3}
    )
    counted = used_on_platform(pg_owner)

    def expire(now: datetime) -> dict[str, Any] | None:
        rows = rows_as_dicts(pg_worker, EXPIRE, (now, 0))
        pg_worker.commit()
        return rows[0] if rows else None

    assert expire(lease + MARGIN - timedelta(seconds=1)) is None
    assert run_state(pg_app, acme, alice, cut) == ("running", None, True, lease, None, None)
    # Nothing was left to end: the row that is over went, the other one still has to be logged.
    assert erased(pg_app, acme, alice, over) and not erased(pg_app, acme, alice, detached)

    now = later + MARGIN + timedelta(minutes=2)
    told = [expire(now) for _ in range(3)]
    keys = ("organization_id", "run_id", "status", "ended_reason", "spent_micros")
    assert [None if row is None else tuple(row[key] for key in keys) for row in told] == [
        (acme, cut, "interrupted", None, 2_500_000),
        (globex, stopped, "stopped", "member_left", 300_000),
        (acme, detached, "stopped", "access_lost", 100_000),
    ]
    assert told[2] is not None and told[2]["workflow_id"] == gone["deleted_workflow_id"]
    assert run_state(pg_app, acme, alice, cut) == ("interrupted", None, False, None, None, now)
    ended = ("stopped", "member_left", False, None, None, now)
    assert run_state(pg_app, globex, gina, stopped) == ended
    assert not erased(pg_app, acme, alice, detached)

    assert expire(now) is None  # each one once
    assert erased(pg_app, acme, alice, detached)
    assert run_state(pg_app, acme, alice, cut)[0] == "interrupted"  # its workflow is still there
    assert run_state(pg_app, globex, gina, alive)[0] == "running"
    assert used_on_platform(pg_owner) == counted


def test_end_workflow_runs_tells_no_text(
    two_orgs: TwoOrgs, pg_owner: psycopg.Connection, pg_app: psycopg.Connection
) -> None:
    """Spec 020, FR-12, ADR-0016 amended: the runs of a workflow end, but for the people kept and
    in the active organization only. One that waits is over: its text erased, its rest given back
    once to its month. The one at work is stopped, keeps its lease and its reservation, and is not
    told. With the deletion, those whose end is still to be written leave the workflow, which goes
    without them; the others go with it."""
    acme, globex, alice, gina = two_orgs.acme, two_orgs.globex, two_orgs.alice, two_orgs.gina
    lease = AT_WORK["lease_expires_at"]
    mine = org_row("workflows", acme, alice)
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "workflows", mine)
    pg_app.commit()
    workflow: uuid.UUID = mine["id"]
    november, december, stopped, at_work = (
        add_run(pg_app, acme, alice, workflow=workflow, **values)
        for values in (
            {"amount": 3_000_000, "approvals": 1, "limits": ["volume"]},
            {"amount": 500_000, "month": NEXT_MONTH},
            {"amount": 40_000, "ended_reason": "member_left", **STOPPED},
            {"amount": 2_000_000, **AT_WORK},
        )
    )
    other = add_run(pg_app, acme, alice, amount=70_000)
    now = NOW + timedelta(hours=1)

    def end(org: uuid.UUID, user: uuid.UUID, kept: Any, deleted: bool) -> list[dict[str, Any]]:
        set_context(pg_app, org=org, user=user)
        rows = rows_as_dicts(pg_app, END_WORKFLOW, (workflow, kept, deleted, now))
        pg_app.commit()
        return rows

    # Another organization, none, or someone who keeps the access: nothing moves.
    before = used_on_platform(pg_owner)
    assert end(globex, gina, [], True) == []
    assert pg_app.execute(END_WORKFLOW, (workflow, [], True, now)).fetchall() == []
    pg_app.commit()
    assert end(acme, alice, [gina, alice], False) == []
    assert run_state(pg_app, acme, alice, at_work) == ("running", None, True, lease, None, None)
    assert used_on_platform(pg_owner) == before

    told = {row["run_id"]: row for row in end(acme, alice, [gina], False)}
    assert set(told) == {november, december}  # nothing of the one at work
    assert (told[november]["user_id"], told[november]["workflow_id"]) == (alice, workflow)
    assert (told[november]["approvals"], told[november]["limits"]) == (1, ["volume"])
    assert told[november]["spent_micros"] == 1_000_000
    for run in (november, december):
        ended = ("stopped", "access_lost", False, None, None, now)
        assert run_state(pg_app, acme, alice, run) == ended
    lost = ("stopped", "access_lost", False, lease, None, None)
    assert run_state(pg_app, acme, alice, at_work) == lost
    assert run_state(pg_app, acme, alice, stopped)[1] == "member_left"
    assert used_on_platform(pg_owner) == {
        SPENDING_MONTH: before[SPENDING_MONTH] - 3_000_000,
        NEXT_MONTH: 0,
    }

    # Deleted: nobody is kept, whoever is named. A second time gives nothing back.
    after = used_on_platform(pg_owner)
    assert end(acme, alice, [alice], True) == []
    set_context(pg_app, org=acme, user=alice)
    assert pg_app.execute("DELETE FROM workflows WHERE id = %s", (workflow,)).rowcount == 1
    pg_app.commit()
    assert used_on_platform(pg_owner) == after
    assert [erased(pg_app, acme, alice, run) for run in (november, december)] == [True, True]
    set_context(pg_app, org=acme, user=alice)
    left = pg_app.execute(
        "SELECT id, workflow_id, deleted_workflow_id FROM workflow_runs WHERE id = ANY (%s)",
        ([stopped, at_work],),
    ).fetchall()
    pg_app.rollback()
    assert sorted(left) == sorted((run, None, workflow) for run in (stopped, at_work))
    assert run_state(pg_app, acme, alice, other)[0] == "waiting"


# --- Spec 023, T001: the end functions tell the source and the emails (migration 0019) ----------

MAIL_RUN: dict[str, Any] = {
    "source": "mail",
    "knowledge_base_ids": [],
    "emails_found": 7,
    "emails_kept": None,
}


def test_end_functions_tell_the_source_and_the_emails(
    two_orgs: TwoOrgs, pg_app: psycopg.Connection, pg_worker: psycopg.Connection
) -> None:
    """Plan P12: each of the three functions tells the source of a run, and how many emails it
    found and kept: numbers, never an email. A run on bases tells `bases` and no number."""
    acme, alice = two_orgs.acme, two_orgs.alice
    pg_app.execute("SELECT app_count_platform_spending(%s, 640000, NULL)", (SPENDING_MONTH,))
    pg_app.commit()
    told = ("source", "emails_found", "emails_kept")

    def tell(conn: psycopg.Connection, statement: str, values: tuple[Any, ...]) -> set[Any]:
        set_context(conn, org=acme, user=alice)
        rows = rows_as_dicts(conn, statement, values)
        conn.commit()
        return {tuple(row[column] for column in told) for row in rows}

    expired = add_run(pg_app, acme, alice, **MAIL_RUN | {"deadline": DEADLINE + MARGIN})
    now = DEADLINE + 2 * MARGIN
    # The two sample runs of the 018 come first, then the one on the mail.
    ended = [tell(pg_worker, EXPIRE, (now, 0)) for _ in range(3)]
    assert ended == [{("bases", None, None)}, {("bases", None, None)}, {("mail", 7, None)}]
    assert run_state(pg_app, acme, alice, expired)[0] == "expired"

    add_run(pg_app, acme, alice, **MAIL_RUN | {"emails_kept": 5})
    assert tell(pg_app, END_MEMBER, (alice, now)) == {("mail", 7, 5)}

    workflow = org_row("workflows", acme, alice)
    set_context(pg_app, org=acme, user=alice)
    insert(pg_app, "workflows", workflow)
    pg_app.commit()
    add_run(pg_app, acme, alice, workflow=workflow["id"], **MAIL_RUN | {"emails_found": 0})
    everyone: tuple[Any, ...] = (workflow["id"], [], False, now)
    assert tell(pg_app, END_WORKFLOW, everyone) == {("mail", 0, None)}
