"""Preserve failed batch membership while permitting a new recovery batch."""

from alembic import op

revision = "0233_response_triage_retry_membership"
down_revision = "0232_response_mcp_connections"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint(
        "uq_response_triage_event_claim", "response_triage_batch_events", type_="unique"
    )
    op.execute("""CREATE UNIQUE INDEX uq_response_triage_event_claim
        ON response_triage_batch_events (owner_user_id, space_id, event_id)
        WHERE decision_state IN ('PENDING', 'RETRY')""")


def downgrade():
    # PostgreSQL refuses this transition if recovery history contains repeated
    # memberships. Never delete history just to make downgrade succeed.
    op.drop_index("uq_response_triage_event_claim", table_name="response_triage_batch_events")
    op.create_unique_constraint(
        "uq_response_triage_event_claim",
        "response_triage_batch_events",
        ["owner_user_id", "space_id", "event_id"],
    )
