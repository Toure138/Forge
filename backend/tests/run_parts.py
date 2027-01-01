"""The whole backend suite in three parts at the same time, one database each (`check.ps1`).

    uv run python -m tests.run_parts    (from backend/; Docker running, roles script applied)
    uv run python -m tests.run_parts --phase api/test_x.py services    (`check.ps1 -Phase`)

`--phase` runs `SECURITY`, always, and the files or directories named (under `tests/`): the end of
a phase. The whole suite runs before a merge into `main`.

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
# Run once the parts are over: they measure how long the work takes on a computer that does nothing
# else, and three parts at the same time double it.
ALONE: Final = (
    "calculation/test_process.py::test_fifty_thousand_rows_and_a_join_take_less_than_ten_seconds",
    "agents/test_mission_parallel.py::test_eight_documents_take_half_the_time",
    "agents/test_citations.py::test_hostile_answer_is_linear",
    "agents/test_numbers.py::test_hostile_passage_is_linear",
    "agents/test_tables.py::test_hostile_tables_are_linear",
    "agents/test_tables.py::test_wide_table_with_short_rows_is_linear",
    "agents/test_zones.py::test_hostile_text_is_linear",
    "agents/test_choice_reader.py::test_a_slow_answer_is_given_up",
    "api/test_search.py::test_embedding_model_unavailable_is_503",
    "evaluations/test_execution.py::test_rerank_service_child_is_offline_and_stops",
    "ingestion/test_embedding_service.py::test_stopped_service_is_unavailable_within_timeout",
    "ingestion/test_reader_process.py::test_api_responsive_while_worker_reads",
    "ingestion/test_rerank_service.py::test_timeout_stops_at_the_running_micro_batch_and_the_service_recovers",
    "result_files/test_check.py::test_a_long_file_is_made_in_a_few_seconds",
    "services/test_answer_blocks.py::test_hostile_answer_is_linear",
)
# Run at the end of every phase, whatever changed: who may do what, isolation between organizations
# and bases, rights read again, nothing of a document in a log, a document is never an instruction.
SECURITY: Final = (
    "db",
    "auth/test_csrf.py",
    "auth/test_sessions.py",
    "test_authz.py",
    "test_export_content.py",
    "test_seal.py",
    "test_security_log.py",
    "test_single_model_path.py",
    "web",
    "api/test_web_setting.py",
    "api/test_mission_sending.py",
    "api/test_mission_services.py",
    "api/test_mission_services_injection.py",
    "api/test_mission_services_logs.py",
    "api/test_email_batches.py",  # spec 041
    "api/test_email_sending.py",
    "api/test_email_logs.py",
    "api/test_mission_sources.py",
    "api/test_mission_exports.py",
    "api/test_method_services.py",
    "api/test_web_logs.py",
    "api/test_forge_bases.py",
    "api/test_immediate_attachments.py",  # spec 047
    "api/test_attachment_calculations.py",  # spec 048
    "api/test_base_calculation_rights.py",  # spec 061
    "api/test_about_agent.py",  # spec 061
    "api/test_tool_discovery.py",  # spec 062
    "api/test_photo_readings.py",
    "api/test_agent_favorites.py",  # spec 050
    "public_data",  # spec 051
    "data_sources",  # spec 052
    "api/test_data_sources.py",
    "api/test_drive_attachments.py",
    "api/test_registry.py",
    "registry/test_reading.py",
    "registry/test_sync.py",
    "api/test_public_data.py",
    "api/test_applications.py",
    "api/test_agent_guides.py",  # spec 049
    "api/test_keep_attachment.py",
    "ingestion/test_light_reader.py",
    "api/test_forge_actions.py",
    "api/test_forge_injection.py",
    "api/test_forge_logs.py",
    "api/test_copilot_forge.py",
    "agents/test_actions.py",
    "agents/test_analyst_prompt.py",
    "agents/test_assistant_external_tools.py",
    "agents/test_external_injection.py",
    "agents/test_blocks_alone.py",
    "agents/test_capabilities.py",
    "agents/test_mission_graph.py",
    "agents/test_mission_prompts.py",
    "agents/test_mission_reuse.py",
    "agents/test_mission_revision.py",
    "agents/test_mission_sending.py",
    "agents/test_mission_exits.py",
    "agents/test_mission_personal.py",
    "agents/test_mission_tools.py",
    "agents/test_outside.py",
    "agents/test_mission_web.py",
    "agents/test_blocks_prompts.py",
    "agents/test_proposal_prompt.py",
    "agents/test_rag_prompt.py",
    "agents/test_page_injection.py",
    "missions/test_witness.py",
    "agents/test_workflow_prompts.py",
    "agents/test_workflow_search.py",
    "ingestion/test_drive_suspension.py",
    "api/test_gallery.py",
    "api/test_preview_deletion.py",
    "api/test_preview_leaks.py",
    "api/test_preview_logs.py",
    "api/test_preview_model.py",
    "api/test_preview_rights.py",
    "api/test_preview_serving.py",
    "api/test_source_preview.py",
    "ingestion/test_preview_child.py",
    "ingestion/test_previews_maker.py",
    "llm/test_metered.py",
    "services/test_answer_blocks.py",
    "services/test_document_access.py",
    "services/test_tool_server_network.py",
    "test_tool_results.py",
    "test_tool_server_secret.py",
    "api/test_tool_server_admin.py",
    "api/test_tool_server_rights.py",
    "services/test_answer_access.py",
    "api/test_conversation_reading.py",
    "api/test_tool_server_addresses.py",
    "api/test_tool_server_secrets.py",
    "api/test_tool_server_logs.py",
    # Spec 056.
    "services/test_tool_server_oauth.py",
    "api/test_tool_server_people.py",
    "services/test_drive_access.py",
    "services/test_drive_log.py",
    "services/test_drive_tokens.py",
    "services/test_mail_connections.py",
    "services/test_gmail_query.py",
    "test_mail_text.py",
    "test_mail_refs.py",
    "agents/test_mail_access.py",
    "agents/test_mail_injection.py",
    "api/test_result_export_mail.py",
    "api/test_mail_rights.py",
    "api/test_mail_google_calls.py",
    "api/test_mail_logs.py",
    "api/test_calendar_connection.py",
    "outgoing/test_rule.py",  # spec 045
    "api/test_email_rules.py",
    "api/test_email_rule_sending.py",
    "api/test_email_rule_rights.py",
    "api/test_mail_sending_connection.py",  # spec 041
    "api/test_mail_sending_setting.py",
    "services/test_gmail_send.py",
    "outgoing/test_batch.py",
    "agents/test_mission_emails.py",
    "api/test_calendar_logs.py",
    "api/test_calendar_rights.py",
    "api/test_calendar_runs.py",
    "agents/test_calendar_access.py",
    "agents/test_calendar_injection.py",
    "services/test_model_gateway.py",
    "services/test_person_runs.py",
    "services/test_spending.py",
    "services/test_workflow_concurrency.py",
    "api/test_agents_access.py",
    "api/test_agent_drafts.py",
    "api/test_agent_trial.py",
    "api/test_attachment_checks.py",
    "api/test_attachment_upload.py",
    "api/test_attachment_deletion.py",
    "api/test_attachment_rights.py",
    "api/test_attachment_leaks.py",
    "api/test_attachment_injection.py",
    "api/test_attachment_logs.py",
    "api/test_attachment_citations.py",
    "api/test_rag_attachments.py",
    "ingestion/test_attachment_ingestion.py",
    "ingestion/test_unasked_expiry.py",
    "services/test_search_attachments.py",
    "api/test_analyst_logs.py",
    "api/test_analyst_rights.py",
    "agents/test_mission_calculate.py",
    "api/test_calculation_logs.py",
    "api/test_result_file_logs.py",
    "api/test_result_file_rights.py",
    "api/test_calculation_rights.py",
    "api/test_choice_logs.py",
    "api/test_method_logs.py",
    "api/test_method_rights.py",
    "api/test_choices.py",
    "api/test_mission_crew.py",
    "api/test_usage.py",
    "api/test_mission_logs.py",
    "api/test_mission_rights.py",
    "api/test_mission_away.py",
    "api/test_activity.py",
    "api/test_regular_tasks.py",
    "api/test_regular_runs.py",
    "api/test_answer_blocks.py",
    "api/test_configured_agent_access.py",
    "api/test_configured_agent_guests.py",
    "api/test_configured_agent_logs.py",
    "api/test_cross_org_ids.py",
    "api/test_drive_audit.py",
    "api/test_drive_connection.py",
    "api/test_drive_documents.py",
    "api/test_drive_export_connection.py",
    "api/test_mail_connection.py",
    "api/test_mail_setting.py",
    "agents/test_hands.py",
    "api/test_copilot_actions.py",
    "api/test_copilot_actions_leaks.py",
    "api/test_copilot_ask.py",
    "api/test_copilot_leaks.py",
    "api/test_copilot_links.py",
    "api/test_copilot_rights.py",
    "api/test_copilot_routes.py",
    "api/test_copilot_setting.py",
    "services/test_copilot_links.py",
    # Spec 030: an organization about to be deleted answers nothing.
    "api/test_suspended_routes.py",
    "api/test_suspended_runs.py",
    "ingestion/test_suspended_worker.py",
    "ingestion/test_organization_erasure.py",
    "api/test_organization_deletion.py",
    "api/test_organization_deletion_logs.py",
    # Spec 035: a table is an untrusted file, and the one that Forge gives must hold nothing active.
    "calculation/test_sheet_reader.py",
    "calculation/test_workbook.py",
    # Spec 031: what an operator of the platform may ask, read, and nothing else.
    "api/test_support_access.py",
    "api/test_support_sheet.py",
    "api/test_support_logs.py",
    "ingestion/test_support_end.py",
    "fakes/test_fake_gmail.py",
    "api/test_drive_intersection.py",
    "api/test_drive_logs.py",
    "api/test_drive_privacy.py",
    "api/test_hybrid_drive.py",
    "api/test_hybrid_security.py",
    "api/test_kb_permission_matrix.py",
    "api/test_model_secrets.py",
    "api/test_model_usage_log.py",
    "api/test_permission_matrix.py",
    "api/test_rag_confidentiality.py",
    "api/test_require_kb.py",
    "api/test_require_somewhere.py",
    "api/test_result_export_google_calls.py",
    "api/test_result_export_logs.py",
    "api/test_result_export_rights.py",
    "api/test_result_export_setting.py",
    "api/test_route_protection.py",
    "api/test_shown_sources.py",
    "api/test_spending_analyses.py",
    "api/test_spending_limits.py",
    "api/test_spending_logs.py",
    "api/test_spending_refusals.py",
    "api/test_spending_rights.py",
    "api/test_spending_view.py",
    "api/test_stopped_answers.py",
    "api/test_stopped_runs.py",
    "api/test_workflow_administration.py",
    "api/test_workflow_approval.py",
    "api/test_workflow_crashes.py",
    "api/test_workflow_departures.py",
    "api/test_workflow_examples.py",
    "api/test_workflow_expiry.py",
    "api/test_workflow_injection.py",
    "api/test_workflow_logs.py",
    "api/test_workflow_proposal_cost.py",
    "api/test_workflow_proposal_injection.py",
    "api/test_workflow_proposal_logs.py",
    "api/test_workflow_proposal_rights.py",
    "api/test_workflow_rewriting.py",
    "api/test_workflow_rights.py",
    "api/test_workflow_sharing.py",
    "api/test_workflow_withdrawal.py",
    "api/test_workflows.py",
)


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


def whole(tests: Path = TESTS) -> dict[str, list[str]]:
    """The parts of the whole suite, about as long as each other. Alone, the API tests take
    110 minutes, « rest » 39 and « forge_test » 29 (2026-12-30): of ten API files, two go to the
    second and three to the third."""
    chosen = parts(tests)
    api = sorted(
        file.relative_to(tests).as_posix()
        for path in chosen["api"]
        for file in (tests / path).rglob("test_*.py")
    )
    chosen["forge_test"] += [file for i, file in enumerate(api) if i % 10 in (0, 3, 7)]
    chosen["rest"] += [file for i, file in enumerate(api) if i % 10 in (2, 5)]
    chosen["api"] = [file for i, file in enumerate(api) if i % 10 in (1, 4, 6, 8, 9)]
    return chosen


def of_phase(named: list[str], tests: Path = TESTS) -> dict[str, list[str]]:
    """The parts of the end of a phase: the files of `SECURITY` and of `named`, each once, in the
    part where the whole suite runs it, except half of the API tests. A name that gives no test is
    refused, never ignored."""
    files: set[Path] = set()
    for name in (*SECURITY, *named):
        path = tests / name
        found = (
            set(path.rglob("test_*.py")) if path.is_dir() else {path} & {*tests.rglob(path.name)}
        )
        if not found:
            raise PartsError(f"No test under tests/{name}")
        files |= found
    chosen: dict[str, list[str]] = {}
    for part, paths in parts(tests).items():
        inside = {tests / path for path in paths}
        chosen[part] = [
            file.relative_to(tests).as_posix()
            for file in sorted(files)
            if inside & {file, *file.parents}
        ]
    # The API tests are most of a phase: the two other parts, short here, each take a quarter.
    api = chosen["api"]
    chosen["forge_test"] += api[::4]
    chosen["rest"] += api[2::4]
    chosen["api"] = api[1::2]
    return {part: paths for part, paths in chosen.items() if paths}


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


def alone(chosen: dict[str, list[str]], tests: Path = TESTS) -> list[str]:
    """The tests of `ALONE` whose file is in one of the parts of `chosen`."""
    ran = {tests / path for paths in chosen.values() for path in paths}
    files = {name: tests / name.partition("::")[0] for name in ALONE}
    return [name for name, file in files.items() if ran & {file, *file.parents}]


def _run(
    paths: list[str], database: str | None, log: Path, *, without: tuple[str, ...] = ()
) -> tuple[int, float]:
    """Run `pytest` on `paths`; its exit code and its duration. Its output goes to `log`."""
    started = time.monotonic()
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--durations=5"]
    with log.open("wb") as output:
        code = subprocess.call(
            [
                *command,
                *(f"tests/{path}" for path in paths),
                *(f"--deselect=tests/{name}" for name in without),
            ],
            cwd=BACKEND_DIR,
            env=_environment(database),
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    return code, time.monotonic() - started


def _told(name: str, log: Path, code: int, seconds: float) -> bool:
    """Whether the part passed; says it, with its whole output if not."""
    text = log.read_text(encoding="utf-8", errors="replace").strip()
    if code != 0:
        print(text, flush=True)
    last = text.splitlines()[-1].strip("= ") if text else "no output"
    state = "passed" if code == 0 else "FAILED"
    print(f"[{name}] {state} in {seconds / 60:.0f} min: {last}", flush=True)
    return code == 0


def main(arguments: list[str]) -> int:
    failed: list[str] = []
    created: list[str] = []
    databases: dict[str, str | None] = {}
    with tempfile.TemporaryDirectory(prefix="forge-check-", ignore_cleanup_errors=True) as folder:
        try:
            chosen = of_phase(arguments[1:]) if arguments[:1] == ["--phase"] else whole()
            for name in chosen:
                databases[name] = None if name == "forge_test" else TEMPORARY + name
                if (database := databases[name]) is not None:
                    _create(database)
                    created.append(database)
            print(f"{len(databases)} parts at the same time...", flush=True)
            with ThreadPoolExecutor(len(databases)) as pool:
                running = {}
                for name, paths in chosen.items():
                    log = Path(folder) / f"{name}.txt"
                    task = pool.submit(_run, paths, databases[name], log, without=ALONE)
                    running[task] = (name, log)
                for done in as_completed(running):
                    name, log = running[done]
                    if not _told(name, log, *done.result()):
                        failed.append(name)
            if timed := alone(chosen):
                log = Path(folder) / "alone.txt"
                if not _told("alone", log, *_run(timed, None, log)):
                    failed.append("alone")
        except PartsError as error:
            print(error, file=sys.stderr)
            return 1
        finally:
            for database in created:
                _drop(database)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # cp1252 consoles
    sys.exit(main(sys.argv[1:]))
