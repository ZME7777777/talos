"""Store account-specific Codex context limits and historical bindings."""

import sqlalchemy as sa
from alembic import op

revision = "0236_codex_catalog"
down_revision = "0235_shared_event_center"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("provider_models", sa.Column("codex_context_window", sa.Integer()))
    op.add_column(
        "provider_models",
        sa.Column("codex_retired", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("provider_models", "codex_retired")
    op.drop_column("provider_models", "codex_context_window")
