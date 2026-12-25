"""Sharing a workflow inside its organization (spec 020, FR-1 to FR-9; plan « Données »).

Revision ID: 0017
Revises: 0016

- `workflows.shared_with_organization`: the workflows that exist are not shared.
  `workflows.revision`: a random number, renewed by the code when the steps change. It stands for
  the steps in what a launch announces, so that nothing of their texts can be guessed from it.
  `(organization_id, id)` is unique: the target of the keys below.
- `workflow_knowledge_bases` loses `owner_user_id`: giving a workflow to someone else would
  otherwise rewrite every link.
- `workflow_runs` points at the workflow alone: a run may be of someone else's workflow. Its person
  points at `users`, as in `conversations`: the owner of the workflow no longer stands for them.
- `workflow_shares`: the people a workflow is shared with by name. Deleting the workflow deletes
  its shares (CASCADE); a membership still in one cannot be deleted (no CASCADE), so a departure
  takes them back explicitly, as for an agent.

Row level security: `workflows` and its links are now read by their ORGANIZATION, no longer by
their owner alone, and so are the shares (ENABLE + FORCE, in this same revision). Who may do what
is decided by `authz.workflow_actions`, and every query names what it wants. `workflow_runs` keeps
its policy: organization AND person. forge_expiry, forge_worker and the other roles have nothing
new. forge_app may now also change the owner, the sharing and the revision of a workflow.

The new columns of the existing rows are filled by a DEFAULT, dropped at once: this is DDL, which
FORCE ROW LEVEL SECURITY does not hide the rows from (see 0003).

Downgrade: a base is plugged under the name of the owner again. The shares are lost, and so are
the runs of anyone but the owner: the key of 0013 refuses them. What they had set aside stays
counted.
"""

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ORGANIZATION = "organization_id = app_current_org()"
OWNER = f"{ORGANIZATION} AND owner_user_id = app_current_user()"
NEW_WRITES = "UPDATE (owner_user_id, shared_with_organization, revision)"

LINK_KEY = "fk_workflow_knowledge_bases_workflow"
RUN_KEY = "fk_workflow_runs_organization_id_workflows"
RUN_PERSON_KEY = "fk_workflow_runs_user_id_users"

SHARES = """
    CREATE TABLE workflow_shares (
        organization_id uuid NOT NULL,
        workflow_id uuid NOT NULL,
        user_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        CONSTRAINT pk_workflow_shares PRIMARY KEY (workflow_id, user_id),
        CONSTRAINT fk_workflow_shares_organization_id_workflows
            FOREIGN KEY (organization_id, workflow_id)
            REFERENCES workflows (organization_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_workflow_shares_organization_id_memberships
            FOREIGN KEY (organization_id, user_id)
            REFERENCES memberships (organization_id, user_id)
    )
"""


def _replace_policy(table: str, old: str, new: str, condition: str) -> None:
    op.execute(f"DROP POLICY {old} ON {table}")
    op.execute(
        f"CREATE POLICY {new} ON {table} TO forge_app USING ({condition}) WITH CHECK ({condition})"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE workflows "
        "ADD COLUMN shared_with_organization boolean NOT NULL DEFAULT false, "
        "ADD COLUMN revision uuid NOT NULL DEFAULT gen_random_uuid()"
    )
    # Given explicitly by the code from now on.
    op.execute(
        "ALTER TABLE workflows ALTER COLUMN shared_with_organization DROP DEFAULT, "
        "ALTER COLUMN revision DROP DEFAULT, "
        "ADD CONSTRAINT uq_workflows_organization_id_id UNIQUE (organization_id, id)"
    )
    op.execute(f"GRANT {NEW_WRITES} ON workflows TO forge_app")

    for table in ("workflows", "workflow_knowledge_bases"):
        _replace_policy(table, "app_owner_isolation", "app_org_isolation", ORGANIZATION)

    op.execute(f"ALTER TABLE workflow_knowledge_bases DROP CONSTRAINT {LINK_KEY}")
    op.execute("ALTER TABLE workflow_knowledge_bases DROP COLUMN owner_user_id")
    op.execute(
        f"ALTER TABLE workflow_knowledge_bases ADD CONSTRAINT {LINK_KEY} "
        "FOREIGN KEY (organization_id, workflow_id) "
        "REFERENCES workflows (organization_id, id) ON DELETE CASCADE"
    )
    op.execute(f"ALTER TABLE workflow_runs DROP CONSTRAINT {RUN_KEY}")
    op.execute(
        f"ALTER TABLE workflow_runs ADD CONSTRAINT {RUN_KEY} "
        "FOREIGN KEY (organization_id, workflow_id) "
        "REFERENCES workflows (organization_id, id) ON DELETE CASCADE, "
        f"ADD CONSTRAINT {RUN_PERSON_KEY} FOREIGN KEY (user_id) REFERENCES users (id)"
    )
    # Every run of a workflow, whoever launched it: its deletion (CASCADE), and their end.
    op.execute(
        "CREATE INDEX ix_workflow_runs_organization_id_workflow_id "
        "ON workflow_runs (organization_id, workflow_id)"
    )

    op.execute(SHARES)
    op.execute("ALTER TABLE workflow_shares ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workflow_shares FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY app_org_isolation ON workflow_shares TO forge_app "
        f"USING ({ORGANIZATION}) WITH CHECK ({ORGANIZATION})"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON workflow_shares TO forge_app")
    # « Shared with me », and the shares to remove when a person leaves.
    op.execute(
        "CREATE INDEX ix_workflow_shares_organization_id_user_id "
        "ON workflow_shares (organization_id, user_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE workflow_shares")
    op.execute("DROP INDEX ix_workflow_runs_organization_id_workflow_id")
    op.execute(
        f"ALTER TABLE workflow_runs DROP CONSTRAINT {RUN_KEY}, DROP CONSTRAINT {RUN_PERSON_KEY}"
    )
    op.execute(f"ALTER TABLE workflow_knowledge_bases DROP CONSTRAINT {LINK_KEY}")
    op.execute("ALTER TABLE workflow_knowledge_bases ADD COLUMN owner_user_id uuid")

    # forge_owner owns the tables and has no policy on them: under FORCE it would find no row, and
    # the two keys would be accepted without looking at any.
    tables = ("workflows", "workflow_knowledge_bases", "workflow_runs")
    for table in tables:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "UPDATE workflow_knowledge_bases AS p SET owner_user_id = w.owner_user_id "
        "FROM workflows AS w WHERE w.organization_id = p.organization_id AND w.id = p.workflow_id"
    )
    op.execute(
        "DELETE FROM workflow_runs AS r USING workflows AS w "
        "WHERE w.organization_id = r.organization_id AND w.id = r.workflow_id "
        "AND w.owner_user_id <> r.user_id"
    )
    op.execute("ALTER TABLE workflow_knowledge_bases ALTER COLUMN owner_user_id SET NOT NULL")
    op.execute(
        f"ALTER TABLE workflow_knowledge_bases ADD CONSTRAINT {LINK_KEY} "
        "FOREIGN KEY (organization_id, owner_user_id, workflow_id) "
        "REFERENCES workflows (organization_id, owner_user_id, id) ON DELETE CASCADE"
    )
    op.execute(
        f"ALTER TABLE workflow_runs ADD CONSTRAINT {RUN_KEY} "
        "FOREIGN KEY (organization_id, user_id, workflow_id) "
        "REFERENCES workflows (organization_id, owner_user_id, id) ON DELETE CASCADE"
    )
    for table in tables:
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    for table in ("workflows", "workflow_knowledge_bases"):
        _replace_policy(table, "app_org_isolation", "app_owner_isolation", OWNER)

    op.execute("REVOKE UPDATE (owner_user_id) ON workflows FROM forge_app")
    op.execute("ALTER TABLE workflows DROP CONSTRAINT uq_workflows_organization_id_id")
    # The rights on these two go with them.
    op.execute("ALTER TABLE workflows DROP COLUMN shared_with_organization, DROP COLUMN revision")
