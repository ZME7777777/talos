"""Exercise two independent request identities against the same event center."""

from unittest.mock import Mock, patch

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from talos.modules.model_providers.infrastructure.models import ModelProvider, ProviderModel
from talos.modules.response_spaces.application import (
    configuration,
    ingest,
    issues,
    list_pages,
    session_locator,
    spaces,
    triggers,
)
from talos.modules.response_spaces.infrastructure.models import ResponseIssue
from talos.modules.users.application.security import current_user_id, tenant_enforced_user
from talos.shared.database import Base
from talos.shared.errors import DomainError


def test_shared_actions_preserve_frozen_execution_and_personal_provider_scope():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def install_set_config(connection, _):
        connection.create_function("set_config", 3, lambda key, value, local: value)

    tables = [
        table
        for name, table in Base.metadata.tables.items()
        if name.startswith("response_") or name in {"model_providers", "provider_models"}
    ]
    Base.metadata.create_all(engine, tables=tables)
    exercise_shared_actions(engine)


def exercise_shared_actions(engine):
    for user in ("alice", "bob"):
        with tenant_enforced_user(user), Session(engine) as db, db.begin():
            db.add(
                ModelProvider(
                    id=user,
                    name=user,
                    base_url="https://example.invalid",
                    connection_state="CONNECTED",
                    encrypted_api_key=b"test",
                )
            )
            db.add(ProviderModel(provider_id=user, model_name="model", is_default=True))
    alice = {"model_provider_id": "alice", "model_name": "model"}
    bob = {"model_provider_id": "bob", "model_name": "model"}
    with tenant_enforced_user("alice"), Session(engine) as db, db.begin():
        center = spaces.create_space(db, "Alerts")["id"]
        configuration.save_configuration(db, center, "triage", alice, 1)
        configuration.save_configuration(db, center, "handler", alice, 2)
        original = issues.create_issue(db, center, "Original", None)
    with tenant_enforced_user("bob"), Session(engine) as db, db.begin():
        assert spaces.list_spaces(db)[0]["id"] == center
        assert db.get(ModelProvider, "alice") is None
        visible = configuration.get_configuration(db, center, "handler")["configuration"]
        assert visible["provider_name"] == "alice"
        assert not {"model_provider_id", "configured_by", "credential_ids"}.intersection(visible)
        with pytest.raises(DomainError, match="供应商"):
            configuration.save_configuration(db, center, "handler", alice, 3)
        configuration.save_configuration(db, center, "handler", bob, 3)
        spaces.update_space(db, center, expected_row_version=4, name="Alerts", status="ACTIVE")
        assert current_user_id() == "bob"
        assert (
            issues.issue(db, center, original["id"]).handler_configuration_snapshot_json[
                "configured_by"
            ]
            == "alice"
        )
        triggers.create_trigger(
            db,
            space_id=center,
            name="test",
            feishu_chat_id="chat",
            bot_webhook_secret_ref=None,
            message_pattern="",
        )
    store = Mock()
    with (
        tenant_enforced_user("alice"),
        Session(engine) as db,
        db.begin(),
        patch.object(ingest, "get_artifact_store", return_value=store),
    ):
        result = ingest.ingest_feishu_message(
            db,
            space_id=center,
            feishu_chat_id="chat",
            source_message_id="message",
            source_revision=None,
            occurred_at=None,
            payload={"text": "test"},
            normalized_content="test",
        )
        new = issues.create_issue(db, center, "Investigate", None)
        assert new["issue_number"] == 2
        item = db.get(ResponseIssue, new["id"])
        assert item.owner_user_id == "bob"
        assert item.handler_configuration_snapshot_json["model_provider_id"] == "bob"
        issues.append_evidence(
            db,
            center,
            new["id"],
            expected_row_version=new["row_version"],
            source_event_id=result["event_id"],
            requires_attention=True,
        )
        item.primary_binding_id = "shared-session"
        db.flush()
        assert session_locator.execution_scope(db, "shared-session") == (center, "bob")
        with pytest.raises(DomainError):
            session_locator.execution_scope(db, "shared-session", "other")
        with pytest.raises(DomainError):
            session_locator.execution_scope(db, "private-session")
    with tenant_enforced_user("bob"), Session(engine) as db, db.begin():
        for resource in ("triggers", "events", "issues", "evidence", "linked-events"):
            page = list_pages.list_page(db, resource, space_id=center, issue_id=new["id"])
            assert page["total"] == (2 if resource == "issues" else 1)
        store.read.return_value = store.put.call_args.args[1]
        with patch.object(issues, "get_artifact_store", return_value=store):
            event_data = issues.original_event(db, center, result["event_id"])
            assert event_data["original_payload"] == {"text": "test"}


def test_recovered_handler_rearms_only_its_completed_poll_once():
    from talos.modules.response_spaces.application.scan import recover_completed_work_polls
    from talos.modules.response_spaces.infrastructure.models import ResponseIssueWork
    from talos.modules.tasks.infrastructure.models import BackgroundTask
    from talos.shared.domain.enums import TaskState

    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def install_set_config(connection, _):
        connection.create_function("set_config", 3, lambda key, value, local: value)

    ResponseIssueWork.__table__.create(engine)
    BackgroundTask.__table__.create(engine)
    with tenant_enforced_user("executor"), Session(engine) as db, db.begin():
        for state in (TaskState.SUCCEEDED, TaskState.DEAD, TaskState.RUNNING):
            db.add(
                ResponseIssueWork(
                    id=state,
                    space_id="space",
                    issue_id=state,
                    target_attention_version=1,
                    binding_id="binding",
                    state="RUNNING",
                )
            )
            db.add(
                BackgroundTask(
                    id=state,
                    task_type="POLL_RESPONSE_HANDLER",
                    owner_user_id="executor",
                    aggregate_type="RESPONSE_ISSUE_WORK",
                    aggregate_id=state,
                    state=state,
                    idempotency_key=f"response-handler-poll:{state}",
                    attempts=4,
                )
            )
        db.flush()
        assert recover_completed_work_polls(db) == 1
        assert recover_completed_work_polls(db) == 0
        assert db.get(BackgroundTask, TaskState.SUCCEEDED).state == TaskState.RETRY
        assert db.get(BackgroundTask, TaskState.SUCCEEDED).attempts == 0
        for state in (TaskState.DEAD, TaskState.RUNNING):
            assert db.get(BackgroundTask, state).state == state
