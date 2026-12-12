"""Postgres roles and databases (AC-45, AC-46): introspection against the real test database."""

import psycopg
import pytest
from sqlalchemy.engine import make_url

from tests.conftest import connect_test_database, database_url_from_env, libpq_url
from tests.db.conftest import ORG_TABLES

# OID of the bootstrap superuser created by initdb (the image's POSTGRES_USER).
BOOTSTRAP_SUPERUSER_OID = 10


# Every login or group role of the platform (specs 001 and 004).
FORGE_ROLES = {"forge_owner", "forge_app", "forge_self_reader", "forge_worker", "forge_dispatcher"}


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

# Global tables (constitution X whitelist): no organization, hence no RLS.
GLOBAL_TABLES = {"users", "sessions", "login_requests", "alembic_version"}

# Exactly the "Droits forge_app" table of the plan.
APP_PRIVILEGES = {
    "users": {"SELECT", "INSERT", "UPDATE"},
    "sessions": {"SELECT", "INSERT", "UPDATE"},
    "login_requests": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "organizations": {"SELECT", "INSERT", "UPDATE"},
    "memberships": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "invitations": {"SELECT", "INSERT", "UPDATE"},
    "conversations": {"SELECT", "INSERT"},
    "audit_events": {"SELECT", "INSERT"},
    # Spec 004, plan « RLS et droits » (migration 0004).
    "knowledge_bases": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "knowledge_base_members": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # The API enqueues a job with its document; it can neither read nor reserve one.
    "documents": {"SELECT", "INSERT", "DELETE"},
    "ingestion_jobs": {"INSERT"},
    # Passages are read by the search; deleting a document deletes them by CASCADE.
    "chunks": {"SELECT"},
    # Migration 0005: the memory of a RAG conversation is appended, never rewritten; the
    # checkpointer upserts and deletes its own rows.
    "conversation_knowledge_bases": {"SELECT", "INSERT"},
    "conversation_messages": {"SELECT", "INSERT"},
    "checkpoints": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "checkpoint_blobs": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "checkpoint_writes": {"SELECT", "INSERT", "UPDATE", "DELETE"},
}
# Spec 004: the worker and the dispatcher, table by table (plan « RLS et droits »). Nothing on
# the bases and their members.
WORKER_PRIVILEGES: dict[str, set[str]] = {
    "documents": {"SELECT", "UPDATE"},
    "ingestion_jobs": {"SELECT", "UPDATE", "DELETE"},
    "chunks": {"SELECT", "INSERT", "DELETE"},  # a document's passages, replaced all at once
    "audit_events": {"INSERT"},  # `document.rejected_dangerous`, entry without actor
}
# Reached only through app_claim_ingestion_job, which it owns.
DISPATCHER_PRIVILEGES: dict[str, set[str]] = {"ingestion_jobs": {"SELECT", "UPDATE"}}


def unprotected_tables(conn: psycopg.Connection) -> list[str]:
    """Problems that break the rule « global (whitelisted) or organization-protected »."""
    rows = conn.execute(
        """
        SELECT c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity,
               EXISTS (SELECT 1 FROM pg_attribute a
                       WHERE a.attrelid = c.oid AND a.attname = 'organization_id'
                         AND NOT a.attisdropped),
               EXISTS (SELECT 1 FROM pg_policy p
                       WHERE p.polrelid = c.oid AND 'forge_app'::regrole = ANY (p.polroles))
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
        ORDER BY c.relname
        """
    ).fetchall()
    problems = []
    for name, kind, rls, force, has_org, app_policy in rows:
        if kind in ("v", "m"):
            problems.append(f"{name}: views bypass the RLS of their tables")
            continue
        if name in GLOBAL_TABLES:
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

    assert unprotected_tables(pg_owner) == []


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
    }
    for role, privileges in expected.items():
        assert table_privileges(pg_app, role) == privileges, role
        # No column-level grant sneaking around the table-level ones.
        assert column_privileges(pg_app, role) == [], role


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


# --- Spec 004, T007: forge_dispatcher, owner of the claim function only --------------------


def test_dispatcher_only_touches_jobs(migrated_db: object, pg_owner: psycopg.Connection) -> None:
    """P16: forge_dispatcher reaches `ingestion_jobs` (SELECT, UPDATE, through a policy of its
    own) and nothing else; it owns the claim function and nothing else; it creates nothing."""
    assert table_privileges(pg_owner, "forge_dispatcher") == {
        "ingestion_jobs": {"SELECT", "UPDATE"}
    }
    assert column_privileges(pg_owner, "forge_dispatcher") == []
    policies = pg_owner.execute(
        """
        SELECT c.relname, p.polcmd, pg_get_expr(p.polqual, p.polrelid),
               pg_get_expr(p.polwithcheck, p.polrelid), cardinality(p.polroles)
        FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        WHERE 'forge_dispatcher'::regrole = ANY (p.polroles)
        """
    ).fetchall()
    assert policies == [("ingestion_jobs", "*", "true", "true", 1)]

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
    assert owned == [("function app_claim_ingestion_job",)]
    can_create = pg_owner.execute(
        "SELECT has_schema_privilege('forge_dispatcher', 'public', 'CREATE')"
    ).fetchone()
    assert can_create == (False,)  # granted for the hand-over only, then revoked

    # Under its identity (forge_owner may SET ROLE to it): the jobs, nothing else.
    for statement in (
        "SELECT id FROM documents",
        "SELECT id FROM knowledge_bases",
        "SELECT id FROM organizations",
        "SELECT id FROM users",
        "INSERT INTO ingestion_jobs (id) VALUES (gen_random_uuid())",
        "DELETE FROM ingestion_jobs",
        "INSERT INTO audit_events (organization_id) VALUES (gen_random_uuid())",
    ):
        with pg_owner.transaction(force_rollback=True):
            pg_owner.execute("SET LOCAL ROLE forge_dispatcher")
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match="permission denied"):
                pg_owner.execute(statement)
    pg_owner.rollback()
