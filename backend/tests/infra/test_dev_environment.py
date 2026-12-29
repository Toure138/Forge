"""Infrastructure tests (spec 001, AC-56 / AC-57): the real scripts against a real container.

The tests that drive Docker are marked `infra`, one by one: opt-in with RUN_INFRA=1
(`tests/conftest.py` skips them otherwise; about a minute, not part of `check.ps1`, plan R8). The
static readings of `dev.ps1` (spec 004, T072) start nothing: they are not marked and run in the
normal suite.

They NEVER touch the developer's `forge` project: every docker and script call runs with
COMPOSE_PROJECT_NAME=forge-smoke and POSTGRES_PORT=5434, and the `forge-smoke` project (container
and volume) is removed before and after each test, even when the test fails. The `ollama` test (spec
003) only reads `docker compose config`: it starts nothing and downloads nothing.
"""

import json
import os
import socket
import subprocess
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from tests.conftest import BACKEND_DIR, REPO_ROOT, libpq_url
from tests.db.conftest import insert, organization_rules, set_context

SMOKE_PROJECT = "forge-smoke"
SMOKE_PORT = 5434
SMOKE_VOLUME = f"{SMOKE_PROJECT}_pgdata"
DEV_PROJECT = "forge"

DEV_SCRIPT = REPO_ROOT / "scripts" / "dev.ps1"
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check.ps1"
DB_RESET_SCRIPT = REPO_ROOT / "scripts" / "db-reset.ps1"

# Spec 004 (T003): roles and extension script, replayed by dev.ps1 and check.ps1. The smoke
# project gets a dummy worker password, never the developer's one.
KB_ROLES_SCRIPT = "/docker-entrypoint-initdb.d/20-knowledge-bases.sql"
SMOKE_WORKER_PASSWORD = "change-me-smoke-worker"

# Spec 005 (T001, ADR-0006 decision 6): the database of the evaluation campaigns, created by an
# idempotent script replayed by dev.ps1 and check.ps1 right after the roles script.
EVAL_DB_SCRIPT = "/docker-entrypoint-initdb.d/30-evaluations.sql"
EVAL_DATABASE = "forge_eval"

COMMAND_TIMEOUT_S = 300


class DevSettings(BaseSettings):
    """The developer's settings (environment, then repo-root `.env`), as the scripts see them."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str | None = None
    database_owner_url: str | None = None
    postgres_port: int = 5433


def on_smoke_port(url: str | None, var: str) -> str:
    """`url` (SQLAlchemy URL from the developer's settings) moved to the smoke port."""
    if not url:
        pytest.fail(f"{var} is not set: add it to the repo-root .env (see .env.example).")
    return make_url(url).set(port=SMOKE_PORT).render_as_string(hide_password=False)


@dataclass
class Result:
    returncode: int
    output: str  # stdout + stderr (never contains a password: no URL is printed)


@dataclass
class SmokeProject:
    """The `forge-smoke` compose project, driven exactly as a developer drives `forge`."""

    # Not in repr: pytest prints fixtures in tracebacks, and these carry passwords.
    env: dict[str, str] = field(repr=False)
    owner_url: str = field(repr=False)  # forge_owner on the smoke `forge` database (alembic)
    app_url: str = field(repr=False)  # forge_app on the smoke `forge` database (under RLS)

    def run(self, *command: str, cwd: Path = REPO_ROOT, stdin: str = "") -> Result:
        # Belt and braces: nothing in this module may run against the developer's project.
        assert self.env["COMPOSE_PROJECT_NAME"] == SMOKE_PROJECT
        assert self.env["POSTGRES_PORT"] == str(SMOKE_PORT)
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=COMMAND_TIMEOUT_S,
            check=False,
        )
        return Result(completed.returncode, completed.stdout + completed.stderr)

    def compose(self, *args: str) -> Result:
        return self.run("docker", "compose", *args)

    def powershell(self, script: Path, *args: str, stdin: str = "") -> Result:
        """Runs a repo script as `.\\scripts\\x.ps1` would, with `stdin` as the keyboard."""
        return self.run(
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            *args,
            stdin=stdin,
        )

    def remove(self) -> None:
        """`docker compose down --volumes` on forge-smoke ONLY (container and volume)."""
        result = self.compose("down", "--volumes", "--remove-orphans", "--timeout", "5")
        assert result.returncode == 0, result.output

    def container_id(self) -> str:
        result = self.compose("ps", "--all", "--quiet", "db")
        assert result.returncode == 0, result.output
        return result.output.strip()

    def volume_exists(self) -> bool:
        result = self.run("docker", "volume", "ls", "--quiet", "--filter", f"name=^{SMOKE_VOLUME}$")
        assert result.returncode == 0, result.output
        return result.output.strip() == SMOKE_VOLUME

    def alembic_current(self) -> str:
        """Output of `uv run alembic current` (from backend/, DATABASE_OWNER_URL = smoke)."""
        result = self.run("uv", "run", "alembic", "current", cwd=BACKEND_DIR)
        assert result.returncode == 0, result.output
        return result.output

    def owner(self) -> psycopg.Connection:
        return psycopg.connect(libpq_url(self.owner_url), connect_timeout=5)

    def create_organization(self, name: str) -> uuid.UUID:
        """An organization row, written as forge_app under its own context (like the API)."""
        org = uuid.uuid4()
        with psycopg.connect(libpq_url(self.app_url), connect_timeout=5) as conn:
            set_context(conn, org=org)
            row = {"id": org, "name": name, "created_at": datetime.now(UTC)}
            insert(conn, "organizations", row | organization_rules())
        return org

    def organization_exists(self, org: uuid.UUID) -> bool:
        with psycopg.connect(libpq_url(self.app_url), connect_timeout=5) as conn:
            set_context(conn, org=org)
            row = conn.execute("SELECT count(*) FROM organizations WHERE id = %s", (org,))
            count = row.fetchone()
        assert count is not None
        return bool(count[0])


def developer_project_state() -> str:
    """Containers and volumes of the developer's `forge` project (read-only docker calls)."""
    label = f"label=com.docker.compose.project={DEV_PROJECT}"
    containers = subprocess.run(
        ["docker", "ps", "--all", "--filter", label, "--format", "{{.ID}} {{.State}}"],
        capture_output=True,
        text=True,
        check=True,
        timeout=COMMAND_TIMEOUT_S,
    ).stdout
    volumes = subprocess.run(
        ["docker", "volume", "ls", "--filter", label, "--format", "{{.Name}}"],
        capture_output=True,
        text=True,
        check=True,
        timeout=COMMAND_TIMEOUT_S,
    ).stdout
    return containers + volumes


def port_is_free(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) != 0


@pytest.fixture
def smoke() -> Iterator[SmokeProject]:
    """A clean `forge-smoke` project (no container, no volume), removed again at the end."""
    settings = DevSettings()
    assert settings.postgres_port != SMOKE_PORT, "the smoke port must differ from the dev port"
    env = os.environ | {
        "COMPOSE_PROJECT_NAME": SMOKE_PROJECT,
        "POSTGRES_PORT": str(SMOKE_PORT),
        # Read by migrations/env.py (environment first): alembic migrates the smoke database.
        "DATABASE_OWNER_URL": on_smoke_port(settings.database_owner_url, "DATABASE_OWNER_URL"),
        # Spec 004: passed to the `db` container by compose.yaml (environment beats .env).
        "FORGE_WORKER_PASSWORD": SMOKE_WORKER_PASSWORD,
    }
    project = SmokeProject(
        env=env,
        owner_url=env["DATABASE_OWNER_URL"],
        app_url=on_smoke_port(settings.database_url, "DATABASE_URL"),
    )
    developer_before = developer_project_state()
    project.remove()  # leftovers of an interrupted run
    if not port_is_free(SMOKE_PORT):
        pytest.fail(f"Port {SMOKE_PORT} is already in use: free it to run the infra tests.")
    try:
        yield project
    finally:
        project.remove()
        assert not project.volume_exists(), f"{SMOKE_VOLUME} was not removed"
        assert developer_project_state() == developer_before, "the forge project changed"


def script_parameters(script: Path) -> set[str]:
    """Parameters declared by a PowerShell script's `param` block (parsed, never run)."""
    command = (
        "$ast = [System.Management.Automation.Language.Parser]::ParseFile("
        f"'{script}', [ref]$null, [ref]$null); "
        "if ($ast.ParamBlock) { $ast.ParamBlock.Parameters.Name.VariablePath.UserPath }"
    )
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_S,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return set(completed.stdout.split())


def alembic_head() -> str:
    head = ScriptDirectory.from_config(AlembicConfig(str(BACKEND_DIR / "alembic.ini")))
    revision = head.get_current_head()
    assert revision is not None
    return revision


def assert_migrated_to_head(smoke: SmokeProject) -> None:
    head = alembic_head()
    assert f"{head} (head)" in smoke.alembic_current()
    with smoke.owner() as conn:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    assert row == (head,)


def start_database_like_dev_ps1(smoke: SmokeProject) -> None:
    """`dev.ps1 -DbOnly`: dev.ps1's prerequisites, database and migrations steps, no windows."""
    # Guard: without -DbOnly, dev.ps1 would open the backend and frontend windows.
    assert "DbOnly" in script_parameters(DEV_SCRIPT), "dev.ps1 has no -DbOnly switch"
    result = smoke.powershell(DEV_SCRIPT, "-DbOnly")
    assert result.returncode == 0, result.output


def compose_config(*args: str) -> str:
    """`docker compose <args> config …` on the forge-smoke project (read-only: nothing starts).

    Dummy passwords are given so that the output never carries the developer's real ones."""
    env = os.environ | {
        "COMPOSE_PROJECT_NAME": SMOKE_PROJECT,
        "POSTGRES_PORT": str(SMOKE_PORT),
        "POSTGRES_PASSWORD": "dummy",
        "FORGE_OWNER_PASSWORD": "dummy",
        "FORGE_APP_PASSWORD": "dummy",
        "FORGE_WORKER_PASSWORD": "dummy",
    }
    completed = subprocess.run(
        ["docker", "compose", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=COMMAND_TIMEOUT_S,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return completed.stdout


@pytest.mark.infra
def test_ollama_service_is_opt_in_and_loopback_only() -> None:
    """Spec 003 FR-2 (local model hosted by the platform), plan « Modèle local et environnement »:
    the `ollama` service only exists under the `local-llm` profile (so `docker compose up -d
    --wait db` never starts it), publishes its port on 127.0.0.1 only, and keeps the models in a
    named volume."""
    assert "ollama" not in compose_config("config", "--services").split()
    assert "ollama" in compose_config("--profile", "local-llm", "config", "--services").split()

    config = json.loads(
        compose_config("--profile", "local-llm", "config", "--format", "json", "ollama")
    )
    service = config["services"]["ollama"]
    assert service["profiles"] == ["local-llm"]
    ports = service["ports"]
    assert ports, "the ollama service publishes no port"
    assert all(port["host_ip"] == "127.0.0.1" for port in ports), ports
    assert [port["target"] for port in ports] == [11434]
    volumes = [v for v in service["volumes"] if v["target"] == "/root/.ollama"]
    assert [(v["type"], v["source"]) for v in volumes] == [("volume", "ollama")]
    assert "ollama" in config["volumes"]


@pytest.mark.infra
def test_db_up_creates_and_migrates_database(smoke: SmokeProject) -> None:
    """AC-56 (database part, R8): on a machine without the database, the launch command creates
    it and brings its structure up to date."""
    assert not smoke.volume_exists()

    start_database_like_dev_ps1(smoke)

    assert smoke.volume_exists()
    assert smoke.container_id()
    assert_migrated_to_head(smoke)
    with smoke.owner() as conn:
        roles = conn.execute(
            "SELECT rolname FROM pg_roles WHERE rolname LIKE 'forge\\_%' ORDER BY rolname"
        ).fetchall()
        databases = conn.execute(
            "SELECT datname FROM pg_database WHERE datname LIKE 'forge%' ORDER BY datname"
        ).fetchall()
    assert [r[0] for r in roles] == [
        "forge_app",
        "forge_dispatcher",
        "forge_eraser",
        "forge_expiry",
        "forge_owner",
        "forge_self_reader",
        "forge_spending",
        "forge_worker",
    ]
    assert [d[0] for d in databases] == ["forge", EVAL_DATABASE, "forge_test"]


@pytest.mark.infra
def test_data_persists_across_restart_and_reset_wipes_it(smoke: SmokeProject) -> None:
    """AC-57: an organization survives stopping and relaunching the environment; the reset
    command (`db-reset.ps1`) removes it and leaves a migrated database."""
    assert "Force" in script_parameters(DB_RESET_SCRIPT), "db-reset.ps1 has no -Force switch"
    start_database_like_dev_ps1(smoke)
    org = smoke.create_organization("Persisted Org")
    first_container = smoke.container_id()

    # The environment is stopped (container removed, volume kept) then launched again.
    stopped = smoke.compose("down")
    assert stopped.returncode == 0, stopped.output
    assert not smoke.container_id()
    assert smoke.volume_exists()
    start_database_like_dev_ps1(smoke)
    assert smoke.container_id() not in ("", first_container)
    assert smoke.organization_exists(org)

    # Without -Force, the script names what it will destroy and stops unless confirmed.
    refused = smoke.powershell(DB_RESET_SCRIPT, stdin="no\n")
    assert refused.returncode != 0, refused.output
    assert SMOKE_PROJECT in refused.output
    assert SMOKE_VOLUME in refused.output
    assert smoke.container_id()
    assert smoke.organization_exists(org)

    reset = smoke.powershell(DB_RESET_SCRIPT, "-Force")
    assert reset.returncode == 0, reset.output
    assert SMOKE_VOLUME in reset.output
    assert not smoke.organization_exists(org)
    assert_migrated_to_head(smoke)


# --- Spec 004, T003: forge_worker, forge_dispatcher and the vector extension ---------------


@pytest.mark.infra
def test_db_service_passes_worker_password(tmp_path: Path) -> None:
    """compose.yaml hands FORGE_WORKER_PASSWORD to the `db` container (read by the roles script
    through psql's \\getenv), and refuses to start without it, naming the variable (RP17)."""
    config = json.loads(compose_config("config", "--format", "json", "db"))
    assert config["services"]["db"]["environment"]["FORGE_WORKER_PASSWORD"] == "dummy"

    # Without the variable (an empty env file instead of .env, nothing in the environment).
    empty_env_file = tmp_path / "empty.env"
    empty_env_file.write_text("", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "FORGE_WORKER_PASSWORD"} | {
        "COMPOSE_PROJECT_NAME": SMOKE_PROJECT,
        "POSTGRES_PORT": str(SMOKE_PORT),
        "POSTGRES_PASSWORD": "dummy",
        "FORGE_OWNER_PASSWORD": "dummy",
        "FORGE_APP_PASSWORD": "dummy",
    }
    completed = subprocess.run(
        ["docker", "compose", "--env-file", str(empty_env_file), "config", "db"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=COMMAND_TIMEOUT_S,
        check=False,
    )
    assert completed.returncode != 0
    assert "FORGE_WORKER_PASSWORD must be set in .env" in completed.stderr


def superuser_sql(smoke: SmokeProject, database: str, statement: str) -> str:
    """Runs `statement` as the container's superuser (psql over the socket), returns stdout."""
    result = smoke.compose(
        "exec", "-T", "db", "psql", "-U", "postgres", "-d", database,
        "-v", "ON_ERROR_STOP=1", "-tA", "-c", statement,
    )  # fmt: skip
    assert result.returncode == 0, result.output
    return result.output.strip()


def replay_roles_script(smoke: SmokeProject) -> Result:
    """Exactly the replay of dev.ps1 and check.ps1."""
    return smoke.compose(
        "exec", "-T", "db", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1",
        "-f", KB_ROLES_SCRIPT,
    )  # fmt: skip


def worker_session(database: str, password: str) -> tuple[str, str]:
    """(current_user, current_database()) of a forge_worker session on the smoke server."""
    with psycopg.connect(
        host="127.0.0.1",
        port=SMOKE_PORT,
        dbname=database,
        user="forge_worker",
        password=password,
        connect_timeout=5,
    ) as conn:
        row = conn.execute("SELECT current_user, current_database()").fetchone()
    assert row is not None
    return row[0], row[1]


def assert_knowledge_base_roles(smoke: SmokeProject, password: str) -> None:
    roles = superuser_sql(
        smoke,
        "postgres",
        """
        SELECT string_agg(format('%s:%s%s%s%s%s', rolname, rolcanlogin::int, rolsuper::int,
                                 rolbypassrls::int, rolcreatedb::int, rolcreaterole::int),
                          ' ' ORDER BY rolname)
        FROM pg_roles
        WHERE rolname IN ('forge_worker', 'forge_dispatcher', 'forge_spending', 'forge_expiry',
                          'forge_eraser')
        """,
    )
    # (login, superuser, bypassrls, createdb, createrole)
    assert roles == (
        "forge_dispatcher:00000 forge_eraser:00000 forge_expiry:00000 forge_spending:00000 "
        "forge_worker:10000"
    )
    for role in ("forge_dispatcher", "forge_spending", "forge_expiry", "forge_eraser"):
        grant = superuser_sql(
            smoke,
            "postgres",
            f"""
            SELECT string_agg(format('%s:%s%s%s', member::regrole, inherit_option::int,
                                     set_option::int, admin_option::int), ' ')
            FROM pg_auth_members WHERE roleid = '{role}'::regrole
            """,
        )
        assert grant == "forge_owner:010", role
    for database in ("forge", "forge_test"):
        assert (
            superuser_sql(
                smoke, database, "SELECT count(*) FROM pg_extension WHERE extname = 'vector'"
            )
            == "1"
        )
        assert worker_session(database, password) == ("forge_worker", database)


@pytest.mark.infra
def test_knowledge_base_roles_script_is_idempotent(smoke: SmokeProject) -> None:
    """P16, RP17: the roles script creates forge_worker, forge_dispatcher and the vector
    extension on a fresh volume (image entrypoint), on a volume that predates spec 004 (replayed
    by dev.ps1), and can be replayed again without error; a new FORGE_WORKER_PASSWORD reaches
    the role once the container is recreated, the data being kept."""
    # Fresh volume: the image's entrypoint runs 10-… then 20-… (no migration yet).
    up = smoke.compose("up", "-d", "--wait", "db")
    assert up.returncode == 0, up.output
    assert_knowledge_base_roles(smoke, SMOKE_WORKER_PASSWORD)

    # A volume created before spec 004: no worker roles, no extension (nothing depends on them
    # before the migrations run), and no evaluation database either (spec 005).
    superuser_sql(smoke, "postgres", f"DROP DATABASE {EVAL_DATABASE}")
    for database in ("forge", "forge_test"):
        superuser_sql(smoke, database, "DROP EXTENSION vector")
    superuser_sql(
        smoke,
        "postgres",
        "REVOKE CONNECT ON DATABASE forge, forge_test FROM forge_worker; "
        "DROP ROLE forge_worker, forge_dispatcher, forge_spending, forge_expiry, forge_eraser",
    )

    # dev.ps1 replays the script, then migrates.
    start_database_like_dev_ps1(smoke)
    assert_knowledge_base_roles(smoke, SMOKE_WORKER_PASSWORD)
    assert_migrated_to_head(smoke)
    org = smoke.create_organization("Kept Org")

    # Replayed once more, exactly as check.ps1 does: no error, same state.
    again = replay_roles_script(smoke)
    assert again.returncode == 0, again.output
    assert "ERROR" not in again.output
    assert_knowledge_base_roles(smoke, SMOKE_WORKER_PASSWORD)

    # New password in the environment: dev.ps1 recreates the container (volume kept) and the
    # replay updates the role's password.
    container = smoke.container_id()
    new_password = "change-me-smoke-worker-2"
    smoke.env["FORGE_WORKER_PASSWORD"] = new_password
    start_database_like_dev_ps1(smoke)
    assert smoke.container_id() not in ("", container)
    assert_knowledge_base_roles(smoke, new_password)
    with pytest.raises(psycopg.OperationalError, match="password authentication failed"):
        worker_session("forge", SMOKE_WORKER_PASSWORD)
    assert smoke.organization_exists(org)


@pytest.mark.infra
def test_dev_script_names_a_missing_worker_password(smoke: SmokeProject) -> None:
    """RP17: without FORGE_WORKER_PASSWORD, dev.ps1 stops with a message that names it."""
    smoke.env["FORGE_WORKER_PASSWORD"] = ""
    result = smoke.powershell(DEV_SCRIPT, "-DbOnly")
    assert result.returncode != 0, result.output
    assert "FORGE_WORKER_PASSWORD" in result.output
    assert not smoke.container_id()


# --- Spec 005, T001: the evaluation database forge_eval -------------------------------------


def replay_evaluation_database_script(smoke: SmokeProject) -> Result:
    """Exactly the replay of dev.ps1 and check.ps1."""
    return smoke.compose(
        "exec", "-T", "db", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1",
        "-f", EVAL_DB_SCRIPT,
    )  # fmt: skip


def app_session(smoke: SmokeProject, database: str) -> tuple[str, str]:
    """(current_user, current_database()) of a forge_app session on the smoke server."""
    url = make_url(smoke.app_url).set(database=database).render_as_string(hide_password=False)
    with psycopg.connect(libpq_url(url), connect_timeout=5) as conn:
        row = conn.execute("SELECT current_user, current_database()").fetchone()
    assert row is not None
    return row[0], row[1]


def assert_evaluation_database(smoke: SmokeProject, worker_password: str) -> None:
    owner = superuser_sql(
        smoke,
        "postgres",
        f"SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '{EVAL_DATABASE}'",
    )
    assert owner == "forge_owner", f"{EVAL_DATABASE} missing or owned by {owner!r}"
    extension = superuser_sql(
        smoke,
        EVAL_DATABASE,
        """
        SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
        WHERE e.extname = 'vector'
        """,
    )
    assert extension == "public"
    # Created, never migrated by the script: the evaluation command migrates it (T034).
    tables = superuser_sql(
        smoke, EVAL_DATABASE, "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"
    )
    assert tables == "0"
    assert worker_session(EVAL_DATABASE, worker_password) == ("forge_worker", EVAL_DATABASE)
    assert app_session(smoke, EVAL_DATABASE) == ("forge_app", EVAL_DATABASE)


@pytest.mark.infra
def test_evaluation_database_script_is_idempotent(smoke: SmokeProject) -> None:
    """FR-12, ADR-0006 decision 6: the script creates forge_eval (owner forge_owner, vector
    extension, forge_worker and forge_app can connect) on a fresh volume (image entrypoint), on a
    volume that predates spec 005 (replayed by dev.ps1), and can be replayed again without error;
    the developer's data is kept."""
    # Fresh volume: the image's entrypoint runs 10-…, 20-… then 30-… (no migration yet).
    up = smoke.compose("up", "-d", "--wait", "db")
    assert up.returncode == 0, up.output
    assert_evaluation_database(smoke, SMOKE_WORKER_PASSWORD)

    # A volume created before spec 005: no evaluation database.
    superuser_sql(smoke, "postgres", f"DROP DATABASE {EVAL_DATABASE}")

    # dev.ps1 replays the script (after the roles script), then migrates `forge` only.
    start_database_like_dev_ps1(smoke)
    assert_evaluation_database(smoke, SMOKE_WORKER_PASSWORD)
    assert_migrated_to_head(smoke)
    org = smoke.create_organization("Kept Org")

    # Replayed twice more, exactly as check.ps1 does: no error, same state, data kept.
    for _ in range(2):
        again = replay_evaluation_database_script(smoke)
        assert again.returncode == 0, again.output
        assert "ERROR" not in again.output
        assert_evaluation_database(smoke, SMOKE_WORKER_PASSWORD)
    assert smoke.organization_exists(org)


# --- Spec 004, T072: the embedding service and the worker windows (static reading of dev.ps1) ----
#
# The windows opened by `Start-Process` cannot be driven by a test (plan R17): these tests read the
# script, start nothing, and run in the normal suite. The manual check is T081's.

WORKER_COMMAND = "uv run python -m app.ingestion.worker"
EMBEDDING_SERVICE_COMMAND = "uv run python -m app.ingestion.embedding_service"
MODELS_CHECK_COMMAND = "uv run python -m app.ingestion.local_models check"
MODELS_DOWNLOAD_COMMAND = "uv run python -m app.ingestion.local_models download"
RERANK_COMMAND = "uv run python -m app.ingestion.rerank_service"
ROLES_REPLAY = f"docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 -f {KB_ROLES_SCRIPT}"
EVAL_REPLAY = f"docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 -f {EVAL_DB_SCRIPT}"


def script_code(script: Path) -> list[str]:
    """A script, line by line, comment lines blanked (an index is still a line number)."""
    lines = script.read_text(encoding="utf-8").splitlines()
    return ["" if line.lstrip().startswith("#") else line.rstrip() for line in lines]


def dev_script_code() -> list[str]:
    return script_code(DEV_SCRIPT)


def windows(code: list[str]) -> list[tuple[int, str]]:
    """(index, line) of every window the script opens (`Start-Process`), in order."""
    return [(index, line) for index, line in enumerate(code) if "Start-Process" in line]


def backend_window(code: list[str], command: str) -> int:
    """Index of the one window that runs `command` in backend/."""
    found = [i for i, line in windows(code) if f"cd '$root\\backend'; {command}\"" in line]
    assert len(found) == 1, f"one window must run `{command}` in backend/: {found}"
    return found[0]


def lines_with(code: list[str], text: str) -> list[int]:
    return [index for index, line in enumerate(code) if text in line]


def db_only_exit(code: list[str]) -> int:
    """Index of the `exit 0` that ends a -DbOnly run (its `if` block is at the top level)."""
    start = code.index("if ($DbOnly) {")
    end = code.index("}", start)
    exits = [i for i in range(start, end) if code[i].strip() == "exit 0"]
    assert exits, "the -DbOnly block does not end the script"
    return exits[0]


def test_dev_script_starts_the_worker() -> None:
    """AC-88, FR-75: the single command opens a worker window, after replaying the roles script
    (P16) and migrating; it says clearly when the local models are missing, and the API and the
    interface start anyway (their windows, like the others, are opened unconditionally)."""
    code = dev_script_code()
    worker = backend_window(code, WORKER_COMMAND)

    replay = code.index(ROLES_REPLAY)
    migrate = code.index("uv run alembic upgrade head")
    assert replay < migrate < db_only_exit(code) < worker

    # Missing models: the check runs and, when it fails, a message gives the download command.
    [check] = lines_with(code, MODELS_CHECK_COMMAND)
    warnings = [i for i in lines_with(code, MODELS_DOWNLOAD_COMMAND) if "Write-Host" in code[i]]
    assert warnings, "no message gives the download command"
    assert db_only_exit(code) < check < warnings[0]
    assert any("-ne 0" in line for line in code[check : warnings[0]]), "message not conditional"

    # Four windows. The API launch is inside the environment wrapper, which also runs without
    # reranking. The other three launches stay at the top level.
    opened = windows(code)
    assert len(opened) == 4, opened
    [api] = [index for index, line in opened if "$backend" in line and "\\backend'" in line]
    assert code[api - 1] == "Invoke-WithDevReranker {"
    assert all(line == line.lstrip() for index, line in opened if index != api)
    assert any("\\frontend'; pnpm dev" in line for _, line in opened)


def test_dev_script_starts_the_embedding_service() -> None:
    """Amended after T001 (P20): the embedding service has its own window, opened before the
    worker's (the worker waits for it; it loads bge-m3 once)."""
    code = dev_script_code()
    assert backend_window(code, EMBEDDING_SERVICE_COMMAND) < backend_window(code, WORKER_COMMAND)


def test_dev_script_db_only_does_not_start_worker() -> None:
    """`-DbOnly` (db-reset.ps1, the infra tests) stops after the database, the roles script and
    the migrations: no window, no worker, no embedding service, no model check."""
    assert "DbOnly" in script_parameters(DEV_SCRIPT)
    code = dev_script_code()
    stop = db_only_exit(code)
    assert code.index(ROLES_REPLAY) < stop
    for command in (WORKER_COMMAND, EMBEDDING_SERVICE_COMMAND, MODELS_CHECK_COMMAND, "pnpm dev"):
        assert all(index > stop for index in lines_with(code, command)), command
    assert all(index > stop for index, _ in windows(code))


def test_dev_reranker_is_opt_in_and_runs_in_the_current_terminal() -> None:
    assert {"Rerank", "RerankTimeoutSeconds"} <= script_parameters(DEV_SCRIPT)
    code = dev_script_code()
    check, start = lines_with(code, RERANK_COMMAND)
    assert "--check" in code[check]
    assert "--check" not in code[start]
    assert db_only_exit(code) < check < windows(code)[0][0] < start
    for index in (check, start):
        guard = max(i for i, line in enumerate(code[:index]) if line == "if ($Rerank) {")
        assert "}" not in code[guard + 1 : index]
    assert all(RERANK_COMMAND not in line for _, line in windows(code))


def test_dev_and_check_scripts_replay_the_evaluation_database_script() -> None:
    """Spec 005, T001 (FR-12, ADR-0006 decision 6, RP7): dev.ps1 and check.ps1 replay
    30-evaluations.sql with ON_ERROR_STOP=1, right after the roles script (no other command in
    between), before the migrations (dev.ps1, inside -DbOnly) or before pytest (check.ps1), and
    say clearly when it fails."""
    next_step = {DEV_SCRIPT: "uv run alembic upgrade head", CHECK_SCRIPT: "uv run pytest"}
    for script, step in next_step.items():
        code = script_code(script)
        replays = lines_with(code, EVAL_DB_SCRIPT)
        assert len(replays) == 1, f"{script.name} must replay {EVAL_DB_SCRIPT} once: {replays}"
        [replay] = replays
        assert code[replay].strip() == EVAL_REPLAY, code[replay]

        [roles] = lines_with(code, ROLES_REPLAY)
        assert roles < replay, f"{script.name}: the evaluation script runs before the roles one"
        commands = ("docker ", "psql ", "uv run", "pnpm ")
        between = [line for line in code[roles + 1 : replay] if any(c in line for c in commands)]
        assert between == [], f"{script.name}: not right after the roles script: {between}"
        assert replay < lines_with(code, step)[0], f"{script.name}: replayed after `{step}`"

        # A failure names the script, under a condition on the exit code.
        messages = [
            i
            for i in lines_with(code, "30-evaluations.sql")
            if i > replay and ("Write-Host" in code[i] or "Stop-Dev" in code[i])
        ]
        assert messages, f"{script.name}: no message when the evaluation script fails"
        assert any("-ne 0" in line for line in code[replay : messages[0]]), "not conditional"

    assert lines_with(dev_script_code(), EVAL_REPLAY)[0] < db_only_exit(dev_script_code())


# --- Spec 006, T001 (AC-73, FR-71): Drive is optional, no script needs its configuration ---

DRIVE_VARIABLE_PREFIXES = ("DRIVE_", "LIVE_DRIVE_")


def drive_variables(code: list[str]) -> list[tuple[int, str]]:
    """(index, line) of every code line that names a Drive setting (comments are blanked)."""
    return [
        (index, line)
        for index, line in enumerate(code)
        if any(prefix in line.upper() for prefix in DRIVE_VARIABLE_PREFIXES)
    ]


def test_dev_needs_no_drive_variable() -> None:
    """AC-73: without any Drive configuration, `dev.ps1` and `check.ps1` start everything (Drive
    is then « not available »): neither script reads, requires nor checks a Drive variable. The
    guard is first seen red on a synthetic script line."""
    assert drive_variables(["$env:DRIVE_TOKEN_ENCRYPTION_KEY = ''"]) != []
    assert drive_variables(["if (-not $env:LIVE_DRIVE_ACCOUNT_A) { exit 1 }"]) != []
    for script in (DEV_SCRIPT, CHECK_SCRIPT):
        assert drive_variables(script_code(script)) == [], script.name


STATIC_TESTS = frozenset(
    {
        "test_dev_needs_no_drive_variable",
        "test_dev_script_starts_the_worker",
        "test_dev_script_starts_the_embedding_service",
        "test_dev_reranker_is_opt_in_and_runs_in_the_current_terminal",
        "test_dev_script_db_only_does_not_start_worker",
        "test_dev_and_check_scripts_replay_the_evaluation_database_script",
        "test_only_static_readings_are_unmarked",
    }
)


def test_only_static_readings_are_unmarked() -> None:
    """The `infra` marker is set test by test (not on the module, since T072): every other test of
    this module drives Docker or the scripts and must carry it, or it would run in the normal
    suite and in `check.ps1`."""
    tests = {name: item for name, item in globals().items() if name.startswith("test_")}
    assert tests.keys() >= STATIC_TESTS
    unmarked = [
        name
        for name, item in tests.items()
        if name not in STATIC_TESTS
        and not any(mark.name == "infra" for mark in getattr(item, "pytestmark", []))
    ]
    assert unmarked == []
    assert not any(
        mark.name == "infra"
        for name in STATIC_TESTS
        for mark in getattr(tests[name], "pytestmark", [])
    )
