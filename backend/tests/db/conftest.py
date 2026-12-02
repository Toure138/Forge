"""Fixtures and helpers for SQL-level tests (synchronous psycopg, no event loop).

Under FORCE ROW LEVEL SECURITY, `forge_owner` has no policy on the organization tables: it can
neither read nor insert there (only TRUNCATE). Test data is therefore written as `forge_app`,
inside a transaction whose context is set with `set_config(..., true)`, exactly like the API.
"""

import hashlib
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from tests.conftest import connect_test_database

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)

# The platform default model of the tests (`LLM_MODEL` of `settings_for_tests()`): the initial
# rules of an organization and the model of a conversation (spec 003, FR-9). From migration 0003
# on, both must be written explicitly.
DEFAULT_MODEL_ID = "anthropic:claude-opus-5-5"

# Spec 004 (migration 0004): the models whose data stay on the platform are the local ones, and
# their ids carry this prefix (`tests/llm/test_catalog.py::test_migration_confidential_rule_…`).
LOCAL_MODEL_PREFIX = "ollama:"


def organization_rules(
    allowed: tuple[str, ...] = (DEFAULT_MODEL_ID,),
    default: str | None = None,
    confidential: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """The model-rule columns of an `organizations` row (default: the first allowed model).

    `confidential_model_ids` (spec 004, FR-53): by default, the rule of migration 0004 and of the
    creation of an organization, i.e. the allowed models whose data stay on the platform."""
    if confidential is None:
        confidential = tuple(m for m in allowed if m.startswith(LOCAL_MODEL_PREFIX))
    return {
        "allowed_model_ids": list(allowed),
        "default_model_id": default or allowed[0],
        "confidential_model_ids": list(confidential),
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
    # forge_app may only INSERT a job (with its document): the generic tests of `forge_app`
    # (`test_isolation.py`, which read the tables) skip it; `test_new_tables_leak` covers it.
    "ingestion_jobs": "organization_id",
}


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


def org_row(table: str, org: uuid.UUID, user: uuid.UUID, **overrides: Any) -> dict[str, Any]:
    """A valid row of organization table `table`, belonging to `org` (and `user`)."""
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
    }
    return rows[table] | overrides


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
    pending document in that base with its ingestion job."""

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


@pytest.fixture
def two_orgs(clean_db: None) -> Iterator[TwoOrgs]:
    acme, globex = uuid.uuid4(), uuid.uuid4()
    invitations: dict[uuid.UUID, uuid.UUID] = {}
    bases: dict[uuid.UUID, uuid.UUID] = {}
    documents: dict[uuid.UUID, uuid.UUID] = {}
    with connect_test_database("TEST_DATABASE_URL") as conn:
        alice = insert_user(conn, "Alice")
        gina = insert_user(conn, "Gina")
        conn.commit()
        for org, owner, name in ((acme, alice, "Acme"), (globex, gina, "Globex")):
            set_context(conn, org=org, user=owner)
            for table in ORG_TABLES:
                row = org_row(table, org, owner)
                if table == "organizations":
                    row["name"] = name
                if table == "invitations":
                    invitations[org] = row["id"]
                if table == "knowledge_bases":
                    bases[org] = row["id"]
                if table in ("knowledge_base_members", "documents"):
                    row["knowledge_base_id"] = bases[org]
                if table == "documents":
                    documents[org] = row["id"]
                if table == "ingestion_jobs":
                    row["document_id"] = documents[org]
                insert(conn, table, row)
            conn.commit()  # ends the transaction: the context is gone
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
    )
