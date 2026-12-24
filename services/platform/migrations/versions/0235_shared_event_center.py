"""Share event center records while preserving frozen execution principals."""

import sqlalchemy as sa
from alembic import op

revision = "0235_shared_event_center"
down_revision = "0234_personal_memory_connection_credential"
branch_labels = None
depends_on = None

_TABLES = (
    "response_spaces",
    "response_triggers",
    "response_events",
    "response_issue_work",
    "response_issues",
    "response_issue_events",
    "response_issue_evidence",
    "response_triage_sessions",
    "response_triage_batches",
    "response_triage_batch_events",
    "response_webhook_secrets",
    "response_feishu_connections",
)


def _constraints(shared: bool) -> None:
    prefix = [] if shared else ["owner_user_id"]
    for table, name, action in (
        ("response_issues", "fk_response_issue_owner_space", "CASCADE"),
        ("response_triage_sessions", "fk_response_triage_session_owner_space", "CASCADE"),
        ("response_mcp_connections", "fk_response_mcp_connection_space", "RESTRICT"),
    ):
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(
            name, table, "response_spaces", [*prefix, "space_id"], [*prefix, "id"], ondelete=action
        )
    for table, name, field, action in (
        ("response_issue_events", "fk_response_issue_event_event_scope", "event_id", "CASCADE"),
        (
            "response_issue_evidence",
            "fk_response_issue_evidence_source_event_scope",
            "source_event_id",
            "RESTRICT",
        ),
        (
            "response_triage_batch_events",
            "fk_response_triage_batch_event_event_scope",
            "event_id",
            "RESTRICT",
        ),
    ):
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(
            name,
            table,
            "response_events",
            [*prefix, "space_id", field],
            [*prefix, "space_id", "id"],
            ondelete=action,
        )
    for table, name, columns in (
        ("response_issues", "uq_response_issue_space_number", ["space_id", "issue_number"]),
        (
            "response_triage_sessions",
            "uq_response_triage_session_day_segment",
            ["space_id", "business_date", "segment_no"],
        ),
    ):
        op.drop_constraint(name, table, type_="unique")
        op.create_unique_constraint(name, table, [*prefix, *columns])
    for table, name, columns, predicate in (
        (
            "response_triage_batch_events",
            "uq_response_triage_event_claim",
            ["space_id", "event_id"],
            "decision_state IN ('PENDING', 'RETRY')",
        ),
        (
            "response_triage_batches",
            "uq_response_triage_batch_one_active_per_space",
            ["space_id"],
            "state IN ('CLAIMED', 'DISPATCHING', 'RUNNING')",
        ),
    ):
        op.drop_index(name, table_name=table)
        op.create_index(
            name, table, [*prefix, *columns], unique=True, postgresql_where=sa.text(predicate)
        )


def upgrade() -> None:
    for table in _TABLES:
        op.execute(f'DROP POLICY "pl_tenant_{table}" ON "{table}"')
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
    op.drop_constraint("uq_response_space_owner_name", "response_spaces", type_="unique")
    op.execute("""
        DO $$ DECLARE duplicate record; candidate text; counter integer;
        BEGIN
          FOR duplicate IN SELECT id, name FROM (
             SELECT id, name, row_number() OVER (PARTITION BY name ORDER BY created_at, id) AS pos
             FROM response_spaces
          ) ranked WHERE pos > 1 ORDER BY id LOOP
            counter := 1;
            LOOP
              candidate := left(duplicate.name, 68) || ' (' || duplicate.id
                || '-' || counter || ')';
              EXIT WHEN NOT EXISTS (SELECT 1 FROM response_spaces WHERE name = candidate);
              counter := counter + 1;
            END LOOP;
            UPDATE response_spaces SET name = candidate, row_version = row_version + 1
              WHERE id = duplicate.id;
          END LOOP;
        END $$""")
    op.create_unique_constraint("uq_response_space_name", "response_spaces", ["name"])
    op.create_unique_constraint("uq_response_event_space_id", "response_events", ["space_id", "id"])
    _constraints(True)


def downgrade() -> None:
    _constraints(False)
    op.drop_constraint("uq_response_event_space_id", "response_events", type_="unique")
    op.drop_constraint("uq_response_space_name", "response_spaces", type_="unique")
    op.create_unique_constraint(
        "uq_response_space_owner_name", "response_spaces", ["owner_user_id", "name"]
    )
    predicate = (
        "current_setting('flowweave.bypass', true) = 'on' OR "
        "owner_user_id = current_setting('flowweave.user_id', true)"
    )
    for table in reversed(_TABLES):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f'CREATE POLICY "pl_tenant_{table}" ON "{table}" '
            f"USING ({predicate}) WITH CHECK ({predicate})"
        )
