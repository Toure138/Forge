"""Model gateway (spec 003): model rules of each organization, model of each conversation.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-26

Explicit SQL only (ADR-0003, ADR-0004 point 4).

- `organizations.allowed_model_ids text[]` and `organizations.default_model_id text`, with the
  invariants of FR-10 in `ck_organizations_model_rules`: 1 to 50 allowed models, the default
  among them.
- `conversations.model_id text`: the model fixed at the conversation's creation (FR-18).
- `audit_events`: outcome `error` and target type `agent` (usage log, FR-29).

Existing rows (organizations and conversations created before spec 003) get the platform default
of that time, `INITIAL_MODEL_ID` (FR-9, R6), through the columns' DEFAULT: `ADD COLUMN … DEFAULT`
is DDL, it does not go through row level security, so FORCE ROW LEVEL SECURITY is never lifted
and no UPDATE is run as the owner (who has no policy on these tables). The DEFAULTs are dropped
right after: from then on, the code gives the rules of each new organization (the platform
default at creation time, `LLM_MODEL`) and the model of each new conversation, or the INSERT fails.

Grants are unchanged: forge_app keeps UPDATE on `organizations` (the rules) and still has no
UPDATE on `conversations` (the model of a conversation cannot change).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here on purpose: the platform default when this revision shipped, not `LLM_MODEL`.
# tests/llm/test_catalog.py::test_migration_default_is_a_catalog_entry keeps it in the catalog.
INITIAL_MODEL_ID = "anthropic:claude-opus-5-5"

MODEL_RULES_CHECK = (
    "cardinality(allowed_model_ids) BETWEEN 1 AND 50 AND default_model_id = ANY (allowed_model_ids)"
)

# audit_events CHECKs: (name, expression) at 0002 and from 0003 on. 0001 created them through
# op.create_table with names already prefixed, and the naming convention of `app/db/tables.py`
# (`ck_%(table_name)s_%(constraint_name)s`) prefixed them again: their real names are doubled.
# 0003 recreates them under the names `tables.py` declares; the downgrade restores 0002's.
AUDIT_CHECKS_0002 = {
    "ck_audit_events_ck_audit_events_outcome": "outcome IN ('success', 'denied')",
    "ck_audit_events_ck_audit_events_target_type": (
        "target_type IS NULL OR target_type IN ('organization', 'member', 'invitation')"
    ),
}
AUDIT_CHECKS_0003 = {
    "ck_audit_events_outcome": "outcome IN ('success', 'denied', 'error')",
    "ck_audit_events_target_type": (
        "target_type IS NULL OR target_type IN ('organization', 'member', 'invitation', 'agent')"
    ),
}


def _replace_audit_checks(
    old: dict[str, str], new: dict[str, str], *, not_valid: bool = False
) -> None:
    suffix = " NOT VALID" if not_valid else ""
    for name in old:
        op.execute(f"ALTER TABLE audit_events DROP CONSTRAINT {name}")
    for name, expression in new.items():
        op.execute(f"ALTER TABLE audit_events ADD CONSTRAINT {name} CHECK ({expression}){suffix}")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE organizations "
        f"ADD COLUMN allowed_model_ids text[] NOT NULL DEFAULT ARRAY['{INITIAL_MODEL_ID}'], "
        f"ADD COLUMN default_model_id text NOT NULL DEFAULT '{INITIAL_MODEL_ID}'"
    )
    op.execute(
        "ALTER TABLE organizations "
        f"ADD CONSTRAINT ck_organizations_model_rules CHECK ({MODEL_RULES_CHECK})"
    )
    op.execute(
        f"ALTER TABLE conversations ADD COLUMN model_id text NOT NULL DEFAULT '{INITIAL_MODEL_ID}'"
    )
    # The DEFAULTs only fill the rows that exist now.
    op.execute(
        "ALTER TABLE organizations "
        "ALTER COLUMN allowed_model_ids DROP DEFAULT, ALTER COLUMN default_model_id DROP DEFAULT"
    )
    op.execute("ALTER TABLE conversations ALTER COLUMN model_id DROP DEFAULT")
    _replace_audit_checks(AUDIT_CHECKS_0002, AUDIT_CHECKS_0003)


def downgrade() -> None:
    # Rows written since 0003 (outcome `error`, target `agent`) may exist: the constraints of
    # 0002 come back NOT VALID, enforced on new rows only.
    _replace_audit_checks(AUDIT_CHECKS_0003, AUDIT_CHECKS_0002, not_valid=True)
    op.execute("ALTER TABLE conversations DROP COLUMN model_id")
    op.execute("ALTER TABLE organizations DROP CONSTRAINT ck_organizations_model_rules")
    op.execute(
        "ALTER TABLE organizations DROP COLUMN default_model_id, DROP COLUMN allowed_model_ids"
    )
