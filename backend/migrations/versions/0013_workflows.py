"""Workflows assembled from blocks, their knowledge bases and their runs (spec 018).

Revision ID: 0013
Revises: 0012

Explicit SQL only (ADR-0003, ADR-0013, ADR-0016).

- `workflows`: 2 to 6 steps, written by one person. Its owner points at `users`, not at
  `memberships`: a workflow survives a departure, out of everybody's reach, and is found again by
  a person who comes back (FR-8). `steps` is checked by the code; the database only counts them.
- `workflow_knowledge_bases`: the bases plugged into a workflow. Deleting the workflow or the base
  unplugs it (CASCADE).
- `workflow_runs`: one launch. What was launched (steps, blocks, model, bases, maximum) never
  changes. A run is at work while it has a lease, and waits for its person while it has a time
  limit and something `pending`: identifiers, and the text to approve if there is one, never the
  text of a document nor a note (FR-34). At the end, `answers` and `pending` are null: a CHECK
  refuses an ended run that still has them. The references of the sources stay (`citations`, with
  the same closed keys as `conversation_messages`). An ended run without `finished_at` was stopped
  while at work: its own stream still has to tell what it used. `reservation_id` has no foreign
  key: a run is written before its reservation, the last step of its transaction.
  `blocks`, `approvals`, `model_calls`, `input_tokens`, `output_tokens`, `limits`: no content, for
  the journal of a run ended by one of the functions below, and for a limit reached before an
  approval (FR-23, FR-35). A counter is null when it is unknown.
- One partial unique index: one run at work per person and organization (FR-14), the second
  barrier behind the lock of the person.
- `audit_events`: a workflow is a target.

Two SECURITY DEFINER functions, owned by forge_expiry (NOLOGIN, no BYPASSRLS), which gives the rest
of a waiting run back to the month it was set aside in, once, and erases its texts WITHOUT being
able to read them (no SELECT on `pending`, `answers` nor `steps`):

- `app_expire_workflow_run(p_now)`: EXECUTE for forge_worker only. Ends one waiting run past its
  time, of any organization, and tells who, which and what it cost. SKIP LOCKED: an approval under
  way wins.
- `app_end_member_workflow_runs(p_user_id, p_now)`: EXECUTE for forge_app only. Ends the runs of a
  person in the ACTIVE organization only: an administrator who removes her does not see her rows.
  The one at work is stopped and keeps its reservation: its stream gives the rest back.

Locks, in this order everywhere: the runs by identifier, the months of the platform from the
oldest, the reservation, the account of the person.

Row level security (ENABLE + FORCE, in this same revision): « organization AND person » on the
three tables for forge_app, as for `conversations`. forge_worker, forge_dispatcher,
forge_self_reader and forge_spending have nothing here. forge_expiry is created by
`infra/postgres/initdb/20-knowledge-bases.sql`, which must run before this revision.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

# --- Tables -----------------------------------------------------------------------------------

STEPS_CHECK = (
    "CASE WHEN jsonb_typeof(steps) = 'array' "
    "THEN jsonb_array_length(steps) BETWEEN 2 AND 6 ELSE false END"
)

# The only keys of a stored citation, and of its address: those of `conversation_messages` (0005).
CITATION_KEYS = ("n", "chunk_id", "document_id", "knowledge_base_id", "address")
ADDRESS_KEYS = ("location_kind", "page_start", "page_end", "heading_path")


def _only_keys(path: str, keys: Sequence[str]) -> str:
    """A jsonpath that finds any key, under `path`, outside `keys`."""
    condition = " && ".join(f'@.key != "{key}"' for key in keys)
    return f"{path}.keyvalue() ? ({condition})"


def _absent(jsonpath: str) -> str:
    # See 0005: silent, `strict` for the elements, `lax` for the optional address.
    return f"NOT jsonb_path_exists(citations, '{jsonpath}', '{{}}', true)"


CITATIONS_CHECK = " AND ".join(
    (
        "jsonb_typeof(citations) = 'array'",
        _absent('strict $[*] ? (@.type() != "object")'),
        _absent(_only_keys("strict $[*]", CITATION_KEYS)),
        _absent('lax $[*].address.type() ? (@ != "object")'),
        _absent(_only_keys("lax $[*].address", ADDRESS_KEYS)),
    )
)

# In creation order. The two foreign keys of `workflow_knowledge_bases` are named by hand, as in
# 0010.
TABLES = {
    "workflows": f"""
        CREATE TABLE workflows (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            owner_user_id uuid NOT NULL,
            name text NOT NULL,
            description text NOT NULL,
            default_model_id text,
            steps jsonb NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT pk_workflows PRIMARY KEY (id),
            CONSTRAINT uq_workflows_organization_id_owner_user_id_id
                UNIQUE (organization_id, owner_user_id, id),
            CONSTRAINT fk_workflows_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES organizations (id),
            CONSTRAINT fk_workflows_owner_user_id_users
                FOREIGN KEY (owner_user_id) REFERENCES users (id),
            CONSTRAINT ck_workflows_name_length
                CHECK (char_length(name) BETWEEN 1 AND 80 AND btrim(name) <> ''),
            CONSTRAINT ck_workflows_description_length CHECK (char_length(description) <= 300),
            CONSTRAINT ck_workflows_steps CHECK ({STEPS_CHECK})
        )
    """,
    "workflow_knowledge_bases": """
        CREATE TABLE workflow_knowledge_bases (
            organization_id uuid NOT NULL,
            owner_user_id uuid NOT NULL,
            workflow_id uuid NOT NULL,
            knowledge_base_id uuid NOT NULL,
            created_at timestamptz NOT NULL,
            CONSTRAINT pk_workflow_knowledge_bases PRIMARY KEY (workflow_id, knowledge_base_id),
            CONSTRAINT fk_workflow_knowledge_bases_workflow
                FOREIGN KEY (organization_id, owner_user_id, workflow_id)
                REFERENCES workflows (organization_id, owner_user_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_workflow_knowledge_bases_knowledge_base
                FOREIGN KEY (organization_id, knowledge_base_id)
                REFERENCES knowledge_bases (organization_id, id) ON DELETE CASCADE
        )
    """,
    "workflow_runs": f"""
        CREATE TABLE workflow_runs (
            id uuid NOT NULL,
            organization_id uuid NOT NULL,
            user_id uuid NOT NULL,
            workflow_id uuid NOT NULL,
            model_id text NOT NULL,
            steps jsonb NOT NULL,
            blocks text[] NOT NULL,
            knowledge_base_ids uuid[] NOT NULL,
            max_cost_micros bigint NOT NULL,
            status text NOT NULL,
            ended_reason text,
            step_index integer NOT NULL,
            answers jsonb,
            pending jsonb,
            citations jsonb NOT NULL,
            spent_micros bigint NOT NULL,
            reservation_id uuid NOT NULL,
            worked_seconds integer NOT NULL,
            approvals integer NOT NULL,
            model_calls integer,
            input_tokens bigint,
            output_tokens bigint,
            limits text[] NOT NULL,
            lease_expires_at timestamptz,
            deadline timestamptz,
            created_at timestamptz NOT NULL,
            finished_at timestamptz,
            CONSTRAINT pk_workflow_runs PRIMARY KEY (id),
            CONSTRAINT fk_workflow_runs_organization_id_workflows
                FOREIGN KEY (organization_id, user_id, workflow_id)
                REFERENCES workflows (organization_id, owner_user_id, id) ON DELETE CASCADE,
            CONSTRAINT ck_workflow_runs_steps CHECK ({STEPS_CHECK}),
            CONSTRAINT ck_workflow_runs_blocks CHECK (
                cardinality(blocks) BETWEEN 2 AND 6
                AND blocks <@ ARRAY['ask', 'search', 'read', 'write', 'approve']::text[]
            ),
            CONSTRAINT ck_workflow_runs_knowledge_bases CHECK (
                cardinality(knowledge_base_ids) BETWEEN 1 AND 10
                AND array_position(knowledge_base_ids, NULL) IS NULL
            ),
            CONSTRAINT ck_workflow_runs_status CHECK (status IN (
                'running', 'waiting', 'completed', 'empty', 'refused', 'stopped', 'expired',
                'failed', 'interrupted'
            )),
            CONSTRAINT ck_workflow_runs_ended_reason CHECK (
                ended_reason IS NULL
                OR (status NOT IN ('running', 'waiting') AND ended_reason IN (
                    'model_unavailable', 'agent_error', 'access_lost', 'model_not_allowed',
                    'member_left'
                ))
            ),
            CONSTRAINT ck_workflow_runs_lease
                CHECK ((lease_expires_at IS NOT NULL) = (status = 'running')),
            CONSTRAINT ck_workflow_runs_deadline
                CHECK ((deadline IS NOT NULL) = (status = 'waiting')),
            CONSTRAINT ck_workflow_runs_pending CHECK (
                (pending IS NOT NULL) = (status = 'waiting')
                AND (pending IS NULL OR jsonb_typeof(pending) = 'object')
            ),
            CONSTRAINT ck_workflow_runs_answers CHECK (
                (answers IS NOT NULL) = (status IN ('running', 'waiting'))
                AND (answers IS NULL OR jsonb_typeof(answers) = 'array')
            ),
            CONSTRAINT ck_workflow_runs_finished
                CHECK (finished_at IS NULL OR status NOT IN ('running', 'waiting')),
            CONSTRAINT ck_workflow_runs_step_index CHECK (step_index BETWEEN 0 AND 5),
            CONSTRAINT ck_workflow_runs_citations CHECK ({CITATIONS_CHECK}),
            CONSTRAINT ck_workflow_runs_costs CHECK (spent_micros >= 0 AND max_cost_micros >= 0),
            CONSTRAINT ck_workflow_runs_counters CHECK (
                worked_seconds >= 0 AND approvals >= 0
                AND (model_calls IS NULL OR model_calls >= 0)
                AND (input_tokens IS NULL OR input_tokens >= 0)
                AND (output_tokens IS NULL OR output_tokens >= 0)
            ),
            CONSTRAINT ck_workflow_runs_limits CHECK (
                limits <@ ARRAY['documents', 'volume', 'duration', 'cost']::text[]
            )
        )
    """,
}
INDEXES = (
    "CREATE UNIQUE INDEX uq_workflow_runs_running ON workflow_runs (organization_id, user_id) "
    "WHERE status = 'running'",
    # What the worker looks for every five minutes, across organizations.
    "CREATE INDEX ix_workflow_runs_deadline ON workflow_runs (deadline) WHERE status = 'waiting'",
    # The runs of a workflow: its page, and its deletion (CASCADE).
    "CREATE INDEX ix_workflow_runs_organization_id_user_id_workflow_id "
    "ON workflow_runs (organization_id, user_id, workflow_id)",
)

# --- Rights -----------------------------------------------------------------------------------

ORGANIZATION = "organization_id = app_current_org()"
OWNERS = {
    "workflows": f"{ORGANIZATION} AND owner_user_id = app_current_user()",
    "workflow_knowledge_bases": f"{ORGANIZATION} AND owner_user_id = app_current_user()",
    "workflow_runs": f"{ORGANIZATION} AND user_id = app_current_user()",
}
APP_GRANTS = {
    "workflows": (
        "SELECT, INSERT, DELETE, UPDATE (name, description, default_model_id, steps, updated_at)"
    ),
    "workflow_knowledge_bases": "SELECT, INSERT, DELETE",
    "workflow_runs": (
        "SELECT, INSERT, UPDATE (status, ended_reason, step_index, pending, answers, citations, "
        "spent_micros, reservation_id, worked_seconds, approvals, model_calls, input_tokens, "
        "output_tokens, limits, lease_expires_at, deadline, finished_at)"
    ),
}
EXPIRY_GRANTS = {
    "workflow_runs": (
        "SELECT (id, organization_id, user_id, workflow_id, model_id, status, deadline, "
        "reservation_id, spent_micros, blocks, approvals, model_calls, input_tokens, "
        "output_tokens, limits), "
        "UPDATE (status, ended_reason, pending, answers, deadline, lease_expires_at, finished_at)"
    ),
    "spending_reservations": "SELECT, UPDATE (spent_micros, settled_at)",
    "person_spending": "SELECT, UPDATE (used_micros)",
}
EXPIRY_POLICY = "expiry_all_organizations"

AUDIT_TARGET_TYPE_CHECK = "ck_audit_events_target_type"
AUDIT_TARGET_TYPES_0012 = (
    "'organization', 'member', 'invitation', 'agent', 'knowledge_base', 'document', 'drive_mount'"
)
AUDIT_TARGET_TYPES_0013 = f"{AUDIT_TARGET_TYPES_0012}, 'workflow'"

# --- Functions --------------------------------------------------------------------------------

COUNT_SIGNATURE = "app_count_platform_spending(date, bigint, bigint)"

# Give the whole reservation of the waiting run `v_run` back: nothing is spent while waiting, and
# what was spent before is another reservation, already settled. The order of `spending.settle`:
# the month of the platform first (a delta of 0 takes its lock), then the reservation, then the
# account. Once: a settled reservation gives nothing back.
GIVE_BACK = """
            SELECT r.month, r.amount_micros INTO v_reserved
              FROM public.spending_reservations AS r
             WHERE r.organization_id = v_run.organization_id
               AND r.user_id = v_run.user_id AND r.id = v_run.reservation_id;
            IF FOUND THEN
                PERFORM public.app_count_platform_spending(v_reserved.month, 0, NULL);
                UPDATE public.spending_reservations AS r
                   SET spent_micros = 0, settled_at = p_now
                 WHERE r.organization_id = v_run.organization_id
                   AND r.user_id = v_run.user_id AND r.id = v_run.reservation_id
                   AND r.settled_at IS NULL;
                IF FOUND THEN
                    PERFORM public.app_count_platform_spending(
                        v_reserved.month, -v_reserved.amount_micros, NULL);
                    UPDATE public.person_spending AS a
                       SET used_micros = a.used_micros - v_reserved.amount_micros
                     WHERE a.organization_id = v_run.organization_id
                       AND a.user_id = v_run.user_id AND a.month = v_reserved.month;
                END IF;
            END IF;
"""
# What the journal of an ended run needs (R1): its columns, then their values.
ENDED_RUN = """
        run_id uuid, workflow_id uuid, model_id text, blocks text[], approvals integer,
        model_calls integer, input_tokens bigint, output_tokens bigint, limits text[],
        spent_micros bigint"""
ENDED_RUN_VALUES = """v_run.id, v_run.workflow_id, v_run.model_id, v_run.blocks,
                v_run.approvals, v_run.model_calls, v_run.input_tokens, v_run.output_tokens,
                v_run.limits, v_run.spent_micros"""
RUN_COLUMNS = """w.id, w.organization_id, w.user_id, w.workflow_id, w.model_id, w.status,
                   w.reservation_id, w.spent_micros, w.blocks, w.approvals, w.model_calls,
                   w.input_tokens, w.output_tokens, w.limits"""

EXPIRE_SIGNATURE = "app_expire_workflow_run(timestamptz)"
EXPIRE_FUNCTION = f"""
    CREATE FUNCTION app_expire_workflow_run(p_now timestamptz)
    RETURNS TABLE (organization_id uuid, user_id uuid, {ENDED_RUN})
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        v_run record;
        v_reserved record;
    BEGIN
        SELECT {RUN_COLUMNS} INTO v_run
          FROM public.workflow_runs AS w
         WHERE w.status = 'waiting' AND w.deadline <= p_now
         ORDER BY w.deadline, w.id
         LIMIT 1
           FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            RETURN;
        END IF;
        UPDATE public.workflow_runs AS w
           SET status = 'expired', pending = NULL, answers = NULL, deadline = NULL,
               finished_at = p_now
         WHERE w.id = v_run.id;
        {GIVE_BACK}
        RETURN QUERY SELECT v_run.organization_id, v_run.user_id, {ENDED_RUN_VALUES};
    END
    $$
"""

END_MEMBER_SIGNATURE = "app_end_member_workflow_runs(uuid, timestamptz)"
END_MEMBER_FUNCTION = f"""
    CREATE FUNCTION app_end_member_workflow_runs(p_user_id uuid, p_now timestamptz)
    RETURNS TABLE (previous_status text, {ENDED_RUN})
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
    DECLARE
        v_run record;
        v_reserved record;
    BEGIN
        -- Every run first, by identifier; then the months, from the oldest.
        PERFORM 1 FROM public.workflow_runs AS w
          WHERE w.organization_id = public.app_current_org() AND w.user_id = p_user_id
            AND w.status IN ('running', 'waiting')
          ORDER BY w.id
            FOR UPDATE;
        FOR v_run IN
            SELECT {RUN_COLUMNS}
              FROM public.workflow_runs AS w
              LEFT JOIN public.spending_reservations AS s
                ON s.organization_id = w.organization_id AND s.user_id = w.user_id
               AND s.id = w.reservation_id
             WHERE w.organization_id = public.app_current_org() AND w.user_id = p_user_id
               AND w.status IN ('running', 'waiting')
             ORDER BY s.month, w.id
        LOOP
            -- Stopped at work: `finished_at` and the reservation are left to its own stream.
            UPDATE public.workflow_runs AS w
               SET status = 'stopped', ended_reason = 'member_left', pending = NULL,
                   answers = NULL, deadline = NULL, lease_expires_at = NULL,
                   finished_at = CASE WHEN v_run.status = 'waiting' THEN p_now END
             WHERE w.id = v_run.id;
            IF v_run.status = 'waiting' THEN
            {GIVE_BACK}
            END IF;
            RETURN QUERY SELECT v_run.status, {ENDED_RUN_VALUES};
        END LOOP;
    END
    $$
"""
FUNCTIONS = {
    EXPIRE_SIGNATURE: (EXPIRE_FUNCTION, "forge_worker"),
    END_MEMBER_SIGNATURE: (END_MEMBER_FUNCTION, "forge_app"),
}


def _set_audit_target_types(values: str, *, not_valid: bool = False) -> None:
    suffix = " NOT VALID" if not_valid else ""
    op.execute(f"ALTER TABLE audit_events DROP CONSTRAINT {AUDIT_TARGET_TYPE_CHECK}")
    op.execute(
        f"ALTER TABLE audit_events ADD CONSTRAINT {AUDIT_TARGET_TYPE_CHECK} "
        f"CHECK (target_type IS NULL OR target_type IN ({values})){suffix}"
    )


def upgrade() -> None:
    for table, definition in TABLES.items():
        op.execute(definition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY app_owner_isolation ON {table} TO forge_app "
            f"USING ({OWNERS[table]}) WITH CHECK ({OWNERS[table]})"
        )
        op.execute(f"GRANT {APP_GRANTS[table]} ON {table} TO forge_app")
    for index in INDEXES:
        op.execute(index)
    for table, grants in EXPIRY_GRANTS.items():
        op.execute(
            f"CREATE POLICY {EXPIRY_POLICY} ON {table} TO forge_expiry "
            "USING (true) WITH CHECK (true)"
        )
        op.execute(f"GRANT {grants} ON {table} TO forge_expiry")
    # Only the owner of a function grants it.
    op.execute("SET ROLE forge_spending")
    op.execute(f"GRANT EXECUTE ON FUNCTION {COUNT_SIGNATURE} TO forge_expiry")
    op.execute("RESET ROLE")

    # As in 0012: CREATE on the schema for the hand-over only; ACL first, while forge_owner still
    # owns the functions (after the hand-over its REVOKE would be a silent no-op).
    op.execute("GRANT CREATE ON SCHEMA public TO forge_expiry")
    for signature, (definition, role) in FUNCTIONS.items():
        op.execute(definition)
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {role}")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO forge_expiry")
    op.execute("REVOKE CREATE ON SCHEMA public FROM forge_expiry")

    _set_audit_target_types(AUDIT_TARGET_TYPES_0013)


def downgrade() -> None:
    # The workflows and their runs are lost; the audit entries stay. Rows written since 0013
    # (target `workflow`) may exist: the constraint of 0006 comes back NOT VALID, enforced on new
    # rows only. What a waiting run had set aside stays counted, as after a crash of the server.
    _set_audit_target_types(AUDIT_TARGET_TYPES_0012, not_valid=True)
    op.execute("SET ROLE forge_expiry")
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")
    op.execute("SET ROLE forge_spending")
    op.execute(f"REVOKE EXECUTE ON FUNCTION {COUNT_SIGNATURE} FROM forge_expiry")
    op.execute("RESET ROLE")
    for table in ("spending_reservations", "person_spending"):
        op.execute(f"DROP POLICY {EXPIRY_POLICY} ON {table}")
        # The grants on the columns go with those on the table.
        op.execute(f"REVOKE ALL ON {table} FROM forge_expiry")
    # Policies, grants, constraints and indexes go with their tables.
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
