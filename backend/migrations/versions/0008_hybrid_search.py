"""Hybrid search: the exact words of the passages (spec 007, ADR-0008).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-18

Explicit SQL only (ADR-0003, ADR-0005). Written in two parts (tasks T007 and T010 of spec 007,
the constraint of part 1 with the writes, T009); this revision is not applied to the developer's
`forge` database before it is complete. `lock_timeout`: the migration fails rather than make the
searches wait behind a lock (plan « Migration 0008 »).

Part 1 (T007): the search terms of the passages (plan P1, P2, P3, P7).

- `unaccent` (contrib, a trusted extension: forge_owner, owner of the database, creates it).
- Two stop-word dictionaries, `forge_stop_fr` and `forge_stop_en` (template `simple`, the lists
  `french` and `english` shipped with Postgres, `ACCEPT = false`: a stop word is dropped, any
  other word goes on to the next dictionary), and two configurations, `forge_fr` and `forge_en`
  (default parser): words (`asciiword`, `word`, parts of compound words) → stop words of BOTH
  languages, `unaccent`, then the stemmer of the configuration's language; words with digits and
  numbers (`numword`, `numhword`, `hword_numpart`, `uint`) → `unaccent`, `simple` (kept whole).
  No other token type is indexed (web addresses, paths, e-mails, signed numbers).
- `app_search_vector(name, headings, text)`: the ONLY source of the terms of a passage (write,
  backfill, renaming) and, through `app_search_query`, of a question. The name without its
  extension, the headings, the text; separators `-/._` between letters or digits read as spaces;
  both configurations, concatenated (no language detection, ADR-0008); plus every whole reference
  (letters and digits joined by `-/._`), lower-case and without accents, as a term. Plain SQL
  function of the invoker (STABLE: `unaccent` is), reading no table; qualified names, so that the
  caller's `search_path` cannot change it.
- `app_search_query(question)`: the terms of the question, each one quoted, joined by OR. The
  question only goes through the parser and the regular expressions, never through `to_tsquery`
  nor a query syntax; anything but letters, digits and `-/._` is removed from each term before
  it is quoted (apostrophes and backslashes included: `unaccent` turns some letters into them).
  No useful word: NULL (no passage found by the words, FR-7).
- `chunks.search_vector tsvector`, nullable (the existing passages are filled by the worker's
  backfill, T017; no DEFAULT: instantaneous), `CHECK (search_vector IS NOT NULL) NOT VALID`
  (no new passage without terms, the existing ones allowed until the backfill), its GIN index,
  and the partial index of the passages still without terms (the backfill finds them per
  organization).
- forge_worker: `UPDATE (search_vector)` only (backfill and Drive renaming); it can change
  nothing else of a passage (FR-18). forge_app reads the column through its table grant.

Part 2 (T010): the state of the backfill (plan P9, « Droits par rôle »).

- `search_backfill`: one row per organization that has passages without terms at the migration
  (its count; `completed_at` set by the worker's injected clock once none is left, never by the
  database). Filled here, BEFORE its RLS is enabled, with FORCE ROW LEVEL SECURITY lifted on
  `chunks` for the count only, inside this revision's transaction (as 0004 for `organizations`).
- An organization table: `organization_id`, ENABLE + FORCE ROW LEVEL SECURITY, the policy TO
  forge_app (and no grant at all: no organization view shows the state, FR-20), the policy TO
  forge_worker (SELECT, `UPDATE (remaining, completed_at)`), and a read-only policy TO
  forge_dispatcher (`USING (true)`, SELECT).
- `app_search_backfill_status()`: SECURITY DEFINER, owned by forge_dispatcher (NOLOGIN, no
  BYPASSRLS), `search_path` frozen, STABLE (read only), EXECUTE revoked from PUBLIC before the
  hand-over, granted to forge_worker only. The worker calls it without any context and gets
  identifiers and counters only; it then works under one organization.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '10s'"

# --- Part 1: the search terms of the passages ----------------------------------------------------

STOP_WORD_DICTIONARIES = {"forge_stop_fr": "french", "forge_stop_en": "english"}
# {configuration: stemmer of its language}
CONFIGURATIONS = {"forge_fr": "french_stem", "forge_en": "english_stem"}
WORD_TOKENS = "asciiword, word, hword_part, hword_asciipart"
NUMBER_TOKENS = "numword, numhword, hword_numpart, uint"

# Whole references: letters and digits joined by single `-`, `/`, `.` or `_` (« CTR-2024-118 »).
REFERENCE = "[[:alnum:]]+(?:[-/._][[:alnum:]]+)+"
# A separator between two letters or digits, read as a space (« CTR 2024 118 »).
SEPARATOR = "(?<=[[:alnum:]])[-/._](?=[[:alnum:]])"
# The extension of a document name (« .pdf »), not searched.
EXTENSION = r"\.[[:alnum:]]{1,5}$"
# A term longer than this is not indexable (tsvector limit, 2 047 bytes).
MAX_TERM_BYTES = 2048

SEARCH_VECTOR_FUNCTION = "app_search_vector(p_name text, p_headings text[], p_text text)"
SEARCH_VECTOR_SIGNATURE = "app_search_vector(text, text[], text)"
SEARCH_VECTOR_DEFINITION = f"""
    RETURNS tsvector
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$
        SELECT to_tsvector('public.forge_fr'::regconfig, t.words)
               || to_tsvector('public.forge_en'::regconfig, t.words)
               || array_to_tsvector(ARRAY(
                    SELECT DISTINCT lower(public.unaccent('public.unaccent'::regdictionary,
                                                         m.ref[1]))
                    FROM regexp_matches(t.raw, '({REFERENCE})', 'g') AS m(ref)
                    WHERE octet_length(m.ref[1]) < {MAX_TERM_BYTES}))
        FROM (SELECT s.raw, regexp_replace(s.raw, '{SEPARATOR}', ' ', 'g') AS words
              FROM (SELECT concat_ws(' ', regexp_replace(p_name, '{EXTENSION}', ''),
                                     array_to_string(p_headings, ' '), p_text) AS raw) AS s) AS t
    $$"""

SEARCH_QUERY_FUNCTION = "app_search_query(p_question text)"
SEARCH_QUERY_SIGNATURE = "app_search_query(text)"
# Anything but a letter, a digit or `-/._` is removed from a term before it is quoted: the parser
# keeps in a word some characters that are neither (U+0600), and `unaccent` turns some letters
# into an apostrophe (U+02BC) or a backslash, the only characters a quoted term could escape with.
UNSAFE_IN_TERM = "[^[:alnum:]./_-]"
SEARCH_QUERY_DEFINITION = f"""
    RETURNS tsquery
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$
        SELECT string_agg('''' || w.term || '''', ' | ' ORDER BY w.term)::tsquery
        FROM (SELECT DISTINCT regexp_replace(l, '{UNSAFE_IN_TERM}', '', 'g') AS term
              FROM unnest(tsvector_to_array(
                       public.app_search_vector(NULL, '{{}}', p_question))) AS l) AS w
        WHERE w.term <> ''
    $$"""

SEARCH_VECTOR_CHECK = "ck_chunks_search_vector"
CHUNK_SEARCH_INDEXES = {
    "ix_chunks_search_vector": "CREATE INDEX ix_chunks_search_vector ON chunks "
    "USING gin (search_vector)",
    # The passages still without terms, per organization (the backfill, plan P9).
    "ix_chunks_search_pending": "CREATE INDEX ix_chunks_search_pending ON chunks "
    "(organization_id) WHERE search_vector IS NULL",
}


def _create_search_terms() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    for dictionary, stop_words in STOP_WORD_DICTIONARIES.items():
        op.execute(
            f"CREATE TEXT SEARCH DICTIONARY {dictionary} "
            f"(TEMPLATE = simple, STOPWORDS = {stop_words}, ACCEPT = false)"
        )
    stop_words = ", ".join(STOP_WORD_DICTIONARIES)
    for configuration, stemmer in CONFIGURATIONS.items():
        op.execute(f"CREATE TEXT SEARCH CONFIGURATION {configuration} (PARSER = default)")
        op.execute(
            f"ALTER TEXT SEARCH CONFIGURATION {configuration} ADD MAPPING FOR {WORD_TOKENS} "
            f"WITH {stop_words}, unaccent, {stemmer}"
        )
        op.execute(
            f"ALTER TEXT SEARCH CONFIGURATION {configuration} ADD MAPPING FOR {NUMBER_TOKENS} "
            "WITH unaccent, simple"
        )
    op.execute(f"CREATE FUNCTION {SEARCH_VECTOR_FUNCTION} {SEARCH_VECTOR_DEFINITION}")
    op.execute(f"CREATE FUNCTION {SEARCH_QUERY_FUNCTION} {SEARCH_QUERY_DEFINITION}")

    op.execute("ALTER TABLE chunks ADD COLUMN search_vector tsvector")
    # T009 (RP1, with the writes of the worker): NOT VALID, the existing passages stay without
    # terms until the backfill, but no passage is ever written without them again (a worker left
    # on the old code during the migration fails, and its job is taken again).
    op.execute(
        f"ALTER TABLE chunks ADD CONSTRAINT {SEARCH_VECTOR_CHECK} "
        "CHECK (search_vector IS NOT NULL) NOT VALID"
    )
    for ddl in CHUNK_SEARCH_INDEXES.values():
        op.execute(ddl)
    op.execute("GRANT UPDATE (search_vector) ON chunks TO forge_worker")


def _drop_search_terms() -> None:
    op.execute("REVOKE UPDATE (search_vector) ON chunks FROM forge_worker")
    # Its constraint and its indexes go with the column.
    op.execute("ALTER TABLE chunks DROP COLUMN search_vector")
    op.execute(f"DROP FUNCTION {SEARCH_QUERY_SIGNATURE}")
    op.execute(f"DROP FUNCTION {SEARCH_VECTOR_SIGNATURE}")
    for configuration in reversed(CONFIGURATIONS):
        op.execute(f"DROP TEXT SEARCH CONFIGURATION {configuration}")
    for dictionary in reversed(STOP_WORD_DICTIONARIES):
        op.execute(f"DROP TEXT SEARCH DICTIONARY {dictionary}")
    op.execute("DROP EXTENSION unaccent")


# --- Part 2: the state of the backfill --------------------------------------------------------

ORG_POLICY = "organization_id = public.app_current_org()"
BACKFILL_TABLE = """
    CREATE TABLE search_backfill (
        organization_id uuid NOT NULL,
        remaining integer NOT NULL,
        completed_at timestamptz,
        CONSTRAINT pk_search_backfill PRIMARY KEY (organization_id),
        CONSTRAINT fk_search_backfill_organization_id_organizations
            FOREIGN KEY (organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
        CONSTRAINT ck_search_backfill_remaining CHECK (remaining >= 0),
        CONSTRAINT ck_search_backfill_completed CHECK (completed_at IS NULL OR remaining = 0)
    )
"""
# forge_owner has no policy on `chunks`: under FORCE it would count no row. FORCE is lifted for
# this count only, inside the revision's transaction (ALTER TABLE holds an ACCESS EXCLUSIVE lock
# until the commit: no other session ever sees the table unforced; as 0004 for `organizations`).
# Before the RLS of `search_backfill` is enabled: its owner fills it freely.
BACKFILL_FILL = (
    "INSERT INTO search_backfill (organization_id, remaining) "
    "SELECT organization_id, count(*) FROM chunks WHERE search_vector IS NULL "
    "GROUP BY organization_id"
)
BACKFILL_WORKER_UPDATES = "remaining, completed_at"

BACKFILL_STATUS_FUNCTION = "app_search_backfill_status()"
BACKFILL_STATUS_SIGNATURE = "app_search_backfill_status()"
# The organizations and their counters, identifiers and counters only (never a name nor a text);
# read only. The worker calls it without any context, then works under one organization.
BACKFILL_STATUS_DEFINITION = """
    RETURNS TABLE (organization_id uuid, remaining integer, completed_at timestamptz)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
        SELECT b.organization_id, b.remaining, b.completed_at
        FROM public.search_backfill AS b
        ORDER BY b.organization_id
    $$"""


def _create_backfill_state() -> None:
    op.execute(BACKFILL_TABLE)
    op.execute("ALTER TABLE chunks NO FORCE ROW LEVEL SECURITY")
    op.execute(BACKFILL_FILL)
    op.execute("ALTER TABLE chunks FORCE ROW LEVEL SECURITY")

    op.execute("ALTER TABLE search_backfill ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE search_backfill FORCE ROW LEVEL SECURITY")
    # forge_app: the organization policy every organization table carries, and no grant at all
    # (FR-20: no organization view shows the state).
    op.execute(
        "CREATE POLICY app_org_isolation ON search_backfill TO forge_app "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    # forge_worker: the state of the organization it works under; its counter and its end only.
    op.execute(
        "CREATE POLICY worker_org_isolation ON search_backfill TO forge_worker "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute("GRANT SELECT ON search_backfill TO forge_worker")
    op.execute(f"GRANT UPDATE ({BACKFILL_WORKER_UPDATES}) ON search_backfill TO forge_worker")
    # forge_dispatcher: every organization's state, read only (the status function).
    op.execute(
        "CREATE POLICY dispatcher_status ON search_backfill FOR SELECT TO forge_dispatcher "
        "USING (true)"
    )
    op.execute("GRANT SELECT ON search_backfill TO forge_dispatcher")

    # ALTER ... OWNER TO needs the new owner to have CREATE on the schema: granted for the
    # hand-over only, then revoked (as 0004 and 0006; forge_owner may SET ROLE forge_dispatcher).
    op.execute("GRANT CREATE ON SCHEMA public TO forge_dispatcher")
    op.execute(f"CREATE FUNCTION {BACKFILL_STATUS_FUNCTION} {BACKFILL_STATUS_DEFINITION}")
    # ACL first, while forge_owner still owns the function: after the hand-over its REVOKE
    # would be a silent no-op. The ACL follows the new owner.
    op.execute(f"REVOKE EXECUTE ON FUNCTION {BACKFILL_STATUS_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {BACKFILL_STATUS_SIGNATURE} TO forge_worker")
    op.execute(f"ALTER FUNCTION {BACKFILL_STATUS_SIGNATURE} OWNER TO forge_dispatcher")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_dispatcher")


def _drop_backfill_state() -> None:
    # The function belongs to forge_dispatcher: only its owner may drop it.
    op.execute("SET ROLE forge_dispatcher")
    op.execute(f"DROP FUNCTION {BACKFILL_STATUS_SIGNATURE}")
    op.execute("RESET ROLE")
    # Policies and grants go with the table.
    op.execute("DROP TABLE search_backfill")


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    _create_search_terms()
    _create_backfill_state()


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    _drop_backfill_state()
    _drop_search_terms()
