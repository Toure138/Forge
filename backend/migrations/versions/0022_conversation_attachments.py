"""Private documents and passages belonging to a conversation (spec 017)."""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE documents
            ALTER COLUMN knowledge_base_id DROP NOT NULL,
            ADD COLUMN conversation_id uuid,
            ADD COLUMN attachment_level text,
            ADD CONSTRAINT ck_documents_base_or_conversation
                CHECK ((knowledge_base_id IS NULL) <> (conversation_id IS NULL)),
            ADD CONSTRAINT ck_documents_attachment CHECK (
                (conversation_id IS NULL) = (attachment_level IS NULL)
                AND attachment_level IN ('standard', 'confidential')
                AND (conversation_id IS NULL OR (uploaded_by IS NOT NULL AND drive_item_id IS NULL))
            ),
            ADD CONSTRAINT fk_documents_conversations
                FOREIGN KEY (organization_id, uploaded_by, conversation_id)
                REFERENCES conversations (organization_id, user_id, id) ON DELETE CASCADE,
            ADD CONSTRAINT uq_documents_attachment
                UNIQUE (organization_id, uploaded_by, conversation_id, id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_documents_conversation_name_key
            ON documents (conversation_id, name_key) WHERE conversation_id IS NOT NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_documents_conversation_sha256
            ON documents (conversation_id, sha256) WHERE conversation_id IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX ix_documents_attachments ON documents (organization_id, uploaded_by)
            WHERE conversation_id IS NOT NULL
    """)
    op.execute("""
        ALTER TABLE chunks
            ALTER COLUMN knowledge_base_id DROP NOT NULL,
            ADD COLUMN conversation_id uuid,
            ADD COLUMN user_id uuid,
            ADD CONSTRAINT ck_chunks_base_or_conversation
                CHECK ((knowledge_base_id IS NULL) <> (conversation_id IS NULL)),
            ADD CONSTRAINT ck_chunks_attachment
                CHECK ((conversation_id IS NULL) = (user_id IS NULL)),
            ADD CONSTRAINT fk_chunks_attachments
                FOREIGN KEY (organization_id, user_id, conversation_id, document_id)
                REFERENCES documents (organization_id, uploaded_by, conversation_id, id)
                ON DELETE CASCADE
    """)
    op.execute("""
        CREATE INDEX ix_chunks_conversation ON chunks (organization_id, conversation_id)
            WHERE conversation_id IS NOT NULL
    """)
    for table, owner in (("documents", "uploaded_by"), ("chunks", "user_id")):
        condition = ("organization_id = app_current_org() AND "
                     f"(conversation_id IS NULL OR {owner} = app_current_user())")
        op.execute(f"ALTER POLICY app_org_isolation ON {table} USING ({condition}) "
                   f"WITH CHECK ({condition})")
    op.execute("ALTER TABLE conversations ADD COLUMN unasked_until timestamptz")
    op.execute("GRANT UPDATE (unasked_until) ON conversations TO forge_app")
    op.execute(
        "ALTER TABLE ingestion_jobs ADD COLUMN for_attachment boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE documents NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM documents WHERE conversation_id IS NOT NULL")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY")
    for table in ("documents", "chunks"):
        op.execute(f"ALTER POLICY app_org_isolation ON {table} "
                   "USING (organization_id = app_current_org()) "
                   "WITH CHECK (organization_id = app_current_org())")
    op.execute("ALTER TABLE chunks DROP CONSTRAINT fk_chunks_attachments, "
               "DROP CONSTRAINT ck_chunks_base_or_conversation, "
               "DROP CONSTRAINT ck_chunks_attachment, "
               "DROP COLUMN conversation_id, DROP COLUMN user_id, "
               "ALTER COLUMN knowledge_base_id SET NOT NULL")
    op.execute("ALTER TABLE documents DROP CONSTRAINT fk_documents_conversations, "
               "DROP CONSTRAINT uq_documents_attachment, DROP CONSTRAINT ck_documents_attachment, "
               "DROP CONSTRAINT ck_documents_base_or_conversation, DROP COLUMN conversation_id, "
               "DROP COLUMN attachment_level, ALTER COLUMN knowledge_base_id SET NOT NULL")
    op.execute("ALTER TABLE conversations DROP COLUMN unasked_until")
    op.execute("ALTER TABLE ingestion_jobs DROP COLUMN for_attachment")
