"""Persist one stable, revocable Personal Memory MCP connection credential."""

import sqlalchemy as sa
from alembic import op

revision = "0234_personal_memory_connection_credential"
down_revision = "0233_response_triage_retry_membership"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("personal_assistant_conversations", sa.Column("mcp_token_digest", sa.String(64)))
    op.add_column(
        "personal_assistant_conversations", sa.Column("mcp_encrypted_token", sa.LargeBinary())
    )
    op.add_column(
        "personal_assistant_conversations",
        sa.Column("mcp_revoked_at", sa.DateTime(timezone=True)),
    )


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (
            SELECT 1 FROM personal_assistant_conversations
            WHERE mcp_encrypted_token IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'Cannot discard native Personal Memory connection credentials';
        END IF;
    END $$""")
    op.drop_column("personal_assistant_conversations", "mcp_revoked_at")
    op.drop_column("personal_assistant_conversations", "mcp_encrypted_token")
    op.drop_column("personal_assistant_conversations", "mcp_token_digest")
