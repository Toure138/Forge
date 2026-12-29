"""The browser copilot: links, setting, forbidden sites, pages (spec 042, ADR-0027).

Revision ID: 0025
Revises: 0024

- `copilot_links`: a global table, like `sessions`: a token is looked up before its person is known.
  Only SHA-256 of the code and of the token.
- `copilot_forbidden_sites`: of an organization, RLS forced.
- `conversation_messages`: the site and the level of the page shared with a question, never its
  title, its address nor its text; a citation of the page is `{n, page: true}`; the outcome
  `unsourced` is a draft written from a page without any citation.
"""

from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORG_POLICY = "organization_id = app_current_org()"
SITE = "char_length({0}) BETWEEN 1 AND 253 AND {0} !~ '[^a-z0-9.:-]'"
OLD_OUTCOMES = "'answered', 'not_found', 'no_source', 'no_documents'"
SOURCE_KEYS = ("chunk_id", "document_id", "knowledge_base_id", "address")
ADDRESS_KEYS = ("location_kind", "page_start", "page_end", "heading_path")


def _absent(jsonpath: str) -> str:
    return f"NOT jsonb_path_exists(citations, '{jsonpath}', '{{}}', true)"


def _only_keys(path: str, keys: tuple[str, ...]) -> str:
    condition = " && ".join(f'@.key != "{key}"' for key in keys)
    return _absent(f"{path}.keyvalue() ? ({condition})")


def _citations(*, page: bool) -> str:
    """The rule of 0005, and with `page` the form `{n, page: true}`, alone in its object."""
    others = " || ".join(f"exists(@.{key})" for key in SOURCE_KEYS)
    rules = [
        "jsonb_typeof(citations) = 'array'",
        _absent('strict $[*] ? (@.type() != "object")'),
        _only_keys("strict $[*]", ("n", *SOURCE_KEYS, *(("page",) if page else ()))),
        _absent('lax $[*].address.type() ? (@ != "object")'),
        _only_keys("lax $[*].address", ADDRESS_KEYS),
        "(role = 'assistant' OR citations = '[]'::jsonb)",
    ]
    if page:
        rules.append(
            _absent(
                'lax $[*] ? (exists(@.page) && (@.page.type() != "boolean" '
                f"|| @.page == false || {others}))"
            )
        )
    return " AND ".join(rules)


def _message_checks(outcomes: str, *, page: bool) -> None:
    op.execute(f"""
        ALTER TABLE conversation_messages
            DROP CONSTRAINT ck_conversation_messages_outcome,
            DROP CONSTRAINT ck_conversation_messages_citations,
            ADD CONSTRAINT ck_conversation_messages_outcome CHECK (
                (role = 'assistant') = (outcome IS NOT NULL)
                AND (outcome IS NULL OR outcome IN ({outcomes}))),
            ADD CONSTRAINT ck_conversation_messages_citations CHECK ({_citations(page=page)})
    """)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE copilot_links (
            id uuid NOT NULL,
            user_id uuid NOT NULL,
            name text NOT NULL,
            challenge bytea NOT NULL,
            code_hash bytea NOT NULL,
            code_expires_at timestamptz NOT NULL,
            token_hash bytea,
            created_at timestamptz NOT NULL,
            claimed_at timestamptz,
            last_used_at timestamptz,
            revoked_at timestamptz,
            CONSTRAINT pk_copilot_links PRIMARY KEY (id),
            CONSTRAINT fk_copilot_links_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
            CONSTRAINT uq_copilot_links_code_hash UNIQUE (code_hash),
            CONSTRAINT uq_copilot_links_token_hash UNIQUE (token_hash),
            CONSTRAINT ck_copilot_links_name CHECK (
                char_length(name) BETWEEN 1 AND 60 AND btrim(name) <> ''),
            CONSTRAINT ck_copilot_links_claimed CHECK (
                (token_hash IS NULL) = (claimed_at IS NULL)
                AND (token_hash IS NULL) = (last_used_at IS NULL))
        )
    """)
    op.execute("CREATE INDEX ix_copilot_links_user_id ON copilot_links (user_id)")
    op.execute("GRANT SELECT, INSERT, DELETE ON copilot_links TO forge_app")
    op.execute(
        "GRANT UPDATE (token_hash, claimed_at, last_used_at, revoked_at) "
        "ON copilot_links TO forge_app"
    )

    op.execute(f"""
        CREATE TABLE copilot_forbidden_sites (
            organization_id uuid NOT NULL,
            site text NOT NULL,
            CONSTRAINT pk_copilot_forbidden_sites PRIMARY KEY (organization_id, site),
            CONSTRAINT fk_copilot_forbidden_sites_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT ck_copilot_forbidden_sites_site CHECK ({SITE.format("site")})
        )
    """)
    op.execute("ALTER TABLE copilot_forbidden_sites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE copilot_forbidden_sites FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_org_isolation ON copilot_forbidden_sites TO forge_app "
        f"USING ({ORG_POLICY}) WITH CHECK ({ORG_POLICY})"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON copilot_forbidden_sites TO forge_app")

    op.execute("""
        ALTER TABLE organizations
            ADD COLUMN copilot_access text NOT NULL DEFAULT 'off',
            ADD CONSTRAINT ck_organizations_copilot_access
                CHECK (copilot_access IN ('off', 'standard', 'confidential'))
    """)
    op.execute("ALTER TABLE conversations ADD COLUMN from_copilot boolean NOT NULL DEFAULT false")
    op.execute(f"""
        ALTER TABLE conversation_messages
            ADD COLUMN page_site text,
            ADD COLUMN page_level text,
            ADD CONSTRAINT ck_conversation_messages_page CHECK (
                (page_site IS NULL) = (page_level IS NULL)
                AND (page_site IS NULL OR (role = 'user'
                    AND page_level IN ('standard', 'confidential')
                    AND {SITE.format("page_site")})))
    """)
    _message_checks(f"{OLD_OUTCOMES}, 'unsourced'", page=True)


def downgrade() -> None:
    # The old rules know neither `unsourced` nor a citation of a page: refused rather than lost.
    op.execute("ALTER TABLE conversation_messages NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM conversation_messages
                       WHERE outcome = 'unsourced'
                          OR jsonb_path_exists(citations, 'lax $[*].page')) THEN
                RAISE EXCEPTION 'answers about a page exist: delete these conversations first';
            END IF;
        END $$
    """)
    op.execute("ALTER TABLE conversation_messages FORCE ROW LEVEL SECURITY")
    _message_checks(OLD_OUTCOMES, page=False)
    op.execute("ALTER TABLE conversation_messages DROP COLUMN page_site, DROP COLUMN page_level")
    op.execute("ALTER TABLE conversations DROP COLUMN from_copilot")
    op.execute("ALTER TABLE organizations DROP COLUMN copilot_access")
    op.execute("DROP TABLE copilot_forbidden_sites")
    op.execute("DROP TABLE copilot_links")
