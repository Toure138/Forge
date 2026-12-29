-- Roles and extension of spec 004 (knowledge bases, plan P16, ADR-0005), and the roles of
-- spec 013 (spending limits, ADR-0015), spec 018 (first workflows, ADR-0016) and spec 030
-- (deletion of an organization, ADR-0025) and spec 031 (support access, ADR-0028).
-- Run as superuser:
--   * by the Postgres image entrypoint, once, when the data volume is empty (after 10-...);
--   * and replayed by scripts/dev.ps1 and scripts/check.ps1 on every run, for volumes created
--     before spec 004 (or 013, 018, 030, 031):
--       docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 \
--         -f /docker-entrypoint-initdb.d/20-knowledge-bases.sql
-- Hence IDEMPOTENT: every statement can run again on a database where it already ran.
-- The password comes from the container environment (psql >= 15 \getenv): no secret here.
-- Tables, RLS, policies, functions and grants on tables are NOT created here: migration 0004
-- does it as forge_owner.

\set ON_ERROR_STOP on
\set QUIET on

\getenv worker_password FORGE_WORKER_PASSWORD

\if :{?worker_password}
\else
  \warn 'FORGE_WORKER_PASSWORD is not set in the db container: add it to .env, then recreate the container (docker compose up -d --wait db).'
  SELECT 1 / 0 AS forge_worker_password_missing;
\endif
SELECT :'worker_password' = '' AS worker_password_empty \gset
\if :worker_password_empty
  \warn 'FORGE_WORKER_PASSWORD is empty: set it in .env, then recreate the container (docker compose up -d --wait db).'
  SELECT 1 / 0 AS forge_worker_password_empty;
\endif

SET client_min_messages = warning;

-- The ingestion worker's login role: owns nothing, subject to RLS, table-by-table grants
-- (migration 0004). Created if absent; otherwise its attributes are reasserted and its password
-- follows FORGE_WORKER_PASSWORD.
SELECT format(
  'CREATE ROLE forge_worker LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD %L',
  :'worker_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'forge_worker') \gexec
ALTER ROLE forge_worker LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE
  PASSWORD :'worker_password';

-- Owns the single cross-organization function (app_claim_ingestion_job, migration 0004).
-- Cannot log in, does not bypass RLS: its own policy covers ingestion_jobs only.
SELECT 'CREATE ROLE forge_dispatcher NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'forge_dispatcher') \gexec
ALTER ROLE forge_dispatcher NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;

-- Lets migrations (forge_owner) hand that function over to forge_dispatcher
-- (ALTER FUNCTION ... OWNER TO), without forge_owner inheriting its privileges.
GRANT forge_dispatcher TO forge_owner WITH INHERIT FALSE, SET TRUE;

-- Owns the single function that moves the platform's monthly total
-- (app_count_platform_spending, migration 0012, spec 013). Cannot log in, does not bypass RLS,
-- has rights on platform_spending only. Must exist before migration 0012 runs.
SELECT 'CREATE ROLE forge_spending NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'forge_spending') \gexec
ALTER ROLE forge_spending NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT forge_spending TO forge_owner WITH INHERIT FALSE, SET TRUE;

-- Owns the two functions that end the workflow runs nobody will answer any more
-- (app_expire_workflow_run, app_end_member_workflow_runs, migration 0013, spec 018). Cannot log
-- in, does not bypass RLS, erases the waiting texts without being able to read them. Must exist
-- before migration 0013 runs.
SELECT 'CREATE ROLE forge_expiry NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'forge_expiry') \gexec
ALTER ROLE forge_expiry NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT forge_expiry TO forge_owner WITH INHERIT FALSE, SET TRUE;

-- Owns the three functions that erase an organization fourteen days after its deletion was asked
-- (app_erase_organization, app_finish_erasure, app_purge_erasures, migration 0026, spec 030,
-- ADR-0025). Cannot log in, does not bypass RLS: its policies show it the organizations being
-- erased, and their keys only. Must exist before migration 0026 runs, in production too.
SELECT 'CREATE ROLE forge_eraser NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'forge_eraser') \gexec
ALTER ROLE forge_eraser NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT forge_eraser TO forge_owner WITH INHERIT FALSE, SET TRUE;

-- Owns the four functions of the support access (app_request_support, app_my_support_requests,
-- app_read_support_sheet, app_end_support_accesses, migration 0027, spec 031, ADR-0028). Cannot
-- log in, does not bypass RLS: it reads the columns of the sheet, of the organizations that
-- accepted the current person. Must exist before migration 0027 runs, in production too.
SELECT 'CREATE ROLE forge_support NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'forge_support') \gexec
ALTER ROLE forge_support NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT forge_support TO forge_owner WITH INHERIT FALSE, SET TRUE;

GRANT CONNECT ON DATABASE forge, forge_test TO forge_worker;

-- pgvector is not a trusted extension (checked in T002): only a superuser can create it.
-- Migration 0004 then runs CREATE EXTENSION IF NOT EXISTS vector as forge_owner (no-op).
\connect forge
SET client_min_messages = warning;
CREATE EXTENSION IF NOT EXISTS vector;

\connect forge_test
SET client_min_messages = warning;
CREATE EXTENSION IF NOT EXISTS vector;
