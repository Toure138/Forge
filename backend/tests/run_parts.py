"""The whole backend suite in three parts at the same time, one database each (`check.ps1`).

    uv run python -m tests.run_parts    (from backend/; Docker running, roles script applied)

Two `pytest` never share a database, since every test empties it. The part whose tests name
`forge_test` runs there; each of the others gets a database of its own, created here and dropped at
the end. Three parts, not more: beyond, a computer with 16 GiB runs out of memory. Every test runs,
exactly as `uv run pytest` runs it (`tests/test_run_parts.py`: each test file is in one part).

Exit code: 0 if every part passed. The output of a part that failed is shown in full.
"""

import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Final

from sqlalchemy import make_url

from tests.conftest import BACKEND_DIR, REPO_ROOT, database_url_from_env

TESTS: Final = BACKEND_DIR / "tests"
URLS: Final = ("TEST_DATABASE_URL", "TEST_DATABASE_OWNER_URL", "TEST_DATABASE_WORKER_URL")
# The databases created here: never another name, since one found at the start is dropped.
TEMPORARY: Final = "forge_tmp_check_"

# The tests that check the name of their database, or run commands that require `forge_test`.
ON_FORGE_TEST: Final = ("db", "evaluations", "test_drive_live_scenario.py")
API: Final = ("api",)


class PartsError(Exception):
    """The parts cannot start; the text says what to do."""


def parts(tests: Path = TESTS) -> dict[str, list[str]]:
    """{part: its paths under `tests`}: whatever is not named above goes to « rest », so that a new
    file or directory is never forgotten."""
    named = {*ON_FORGE_TEST, *API}
    rest = [
        path.name
        for path in sorted(tests.iterdir())
        if path.name not in named
        and (
            (path.is_dir() and any(path.rglob("test_*.py")))
            or (path.is_file() and path.match("test_*.py"))
        )
    ]
    return {"forge_test": list(ON_FORGE_TEST), "api": list(API), "rest": rest}


def _psql(database: str, statement: str) -> str:
    """Run `statement` as the superuser of the Docker database, like the scripts of `infra/`."""
    command = ["docker", "compose", "exec", "-T", "db", "psql", "-U", "postgres", "-d", database]
    done = subprocess.run(
        [*command, "-v", "ON_ERROR_STOP=1", "-qAtc", statement],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if done.returncode != 0:
        raise PartsError(f"The Docker database refused: {done.stderr.strip()}")
    return done.stdout.strip()


def _create(database: str) -> None:
    """An empty `database`, like `forge_test`. One left by a run cut short is dropped, unless
    another run is using it."""
    if _psql("postgres", f"SELECT 1 FROM pg_database WHERE datname = '{database}'"):
        used = f"SELECT count(*) FROM pg_stat_activity WHERE datname = '{database}'"
        if _psql("postgres", used) != "0":
            raise PartsError("The checks are already running elsewhere: wait for them to end.")
        _drop(database)
    _psql("postgres", f"CREATE DATABASE {database} OWNER forge_owner")
    _psql("postgres", f"GRANT CONNECT ON DATABASE {database} TO forge_worker")
    _psql(database, "CREATE EXTENSION IF NOT EXISTS vector")


def _drop(database: str) -> None:
    _psql("postgres", f"DROP DATABASE IF EXISTS {database} WITH (FORCE)")


def _environment(database: str | None) -> dict[str, str]:
    """The environment of a part: its `TEST_*` URLs name `database` (None: `forge_test`)."""
    if database is None:
        return dict(os.environ)
    urls = {
        name: make_url(database_url_from_env(name))
        .set(database=database)
        .render_as_string(hide_password=False)
        for name in URLS
    }
    return os.environ | urls


def _run(paths: list[str], database: str | None, log: Path) -> tuple[int, float]:
    """Run `pytest` on `paths`; its exit code and its duration. Its output goes to `log`."""
    started = time.monotonic()
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--durations=5"]
    with log.open("wb") as output:
        code = subprocess.call(
            [*command, *(f"tests/{path}" for path in paths)],
            cwd=BACKEND_DIR,
            env=_environment(database),
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    return code, time.monotonic() - started


def main() -> int:
    failed: list[str] = []
    created: list[str] = []
    databases: dict[str, str | None] = {}
    with tempfile.TemporaryDirectory(prefix="forge-check-", ignore_cleanup_errors=True) as folder:
        try:
            for name in parts():
                databases[name] = None if name == "forge_test" else TEMPORARY + name
                if (database := databases[name]) is not None:
                    _create(database)
                    created.append(database)
            print(f"{len(databases)} parts at the same time, about 15 minutes...", flush=True)
            with ThreadPoolExecutor(len(databases)) as pool:
                running = {}
                for name, paths in parts().items():
                    log = Path(folder) / f"{name}.txt"
                    running[pool.submit(_run, paths, databases[name], log)] = (name, log)
                for done in as_completed(running):
                    name, log = running[done]
                    code, seconds = done.result()
                    text = log.read_text(encoding="utf-8", errors="replace").strip()
                    if code != 0:
                        failed.append(name)
                        print(text, flush=True)
                    last = text.splitlines()[-1].strip("= ") if text else "no output"
                    state = "passed" if code == 0 else "FAILED"
                    print(f"[{name}] {state} in {seconds / 60:.0f} min: {last}", flush=True)
        except PartsError as error:
            print(error, file=sys.stderr)
            return 1
        finally:
            for database in created:
                _drop(database)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # cp1252 consoles
    sys.exit(main())
