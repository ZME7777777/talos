"""Separate durable MCP connection identity from single-assignment grants."""

import sqlalchemy as sa
from alembic import op

revision = "0232_response_mcp_connections"
down_revision = "0231_response_listener_bot"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "response_mcp_connections",
        sa.Column("id", sa.String(36), primary_key=True),
        *[
            sa.Column(name, sa.String(36), nullable=False)
            for name in (
                "owner_user_id",
                "space_id",
                "binding_id",
                "runtime_session_id",
                "native_conversation_id",
                "work_directory_version_id",
            )
        ],
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("encrypted_token", sa.LargeBinary(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "owner_user_id", "binding_id", "role", name="uq_response_mcp_binding_role"
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id", "space_id"],
            ["response_spaces.owner_user_id", "response_spaces.id"],
            ondelete="RESTRICT",
            name="fk_response_mcp_connection_space",
        ),
        sa.CheckConstraint("role IN ('triage', 'handler')", name="ck_response_mcp_connection_role"),
    )
    for column in ("owner_user_id", "space_id", "binding_id"):
        op.create_index(
            f"ix_response_mcp_connections_{column}", "response_mcp_connections", [column]
        )
    op.execute("ALTER TABLE response_mcp_connections ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE response_mcp_connections FORCE ROW LEVEL SECURITY")
    predicate = (
        "current_setting('flowweave.bypass', true) = 'on' OR "
        "owner_user_id = current_setting('flowweave.user_id', true)"
    )
    op.execute(
        "CREATE POLICY pl_tenant_response_mcp_connections ON response_mcp_connections "
        f"USING ({predicate}) WITH CHECK ({predicate})"
    )


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM response_mcp_connections) THEN
            RAISE EXCEPTION 'Cannot discard native MCP connection authorization history';
        END IF;
    END $$""")
    op.drop_table("response_mcp_connections")
