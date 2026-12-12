-- Database of the RAG evaluation campaigns (spec 005, ADR-0006 decision 6).
-- Run as superuser:
--   * by the Postgres image entrypoint, once, when the data volume is empty (after 10-... and
--     20-..., which create forge_owner and forge_worker);
--   * and replayed by scripts/dev.ps1 and scripts/check.ps1 on every run, right after 20-..., for
--     volumes created before spec 005:
--       docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 \
--         -f /docker-entrypoint-initdb.d/30-evaluations.sql
-- Hence IDEMPOTENT: every statement can run again on a server where it already ran.
-- No password and no data here. forge_eval has the same roles as forge: tables, RLS, policies,
-- functions and grants come from the Alembic migrations, which the evaluation command runs on
-- forge_eval (as forge_owner) before each level 2 or 3 campaign; this script never migrates it.

\set ON_ERROR_STOP on
\set QUIET on

SET client_min_messages = warning;

-- CREATE DATABASE has no IF NOT EXISTS: generated only when the database is missing.
SELECT 'CREATE DATABASE forge_eval OWNER forge_owner'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'forge_eval') \gexec

GRANT CONNECT ON DATABASE forge_eval TO forge_worker;

-- pgvector is not a trusted extension: only a superuser can create it (as in 20-...).
\connect forge_eval
SET client_min_messages = warning;
CREATE EXTENSION IF NOT EXISTS vector;
