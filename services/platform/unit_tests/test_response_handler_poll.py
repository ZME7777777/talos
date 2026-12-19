from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.response_spaces.application.handler_poll import poll_completed_work
from talos.modules.tasks.application.service import TaskDeferred

PREFIX = "talos.modules.response_spaces.application.handler_poll."


@pytest.mark.parametrize(
    "status,ready,expected",
    [
        ("idle", True, "SUCCEEDED"),
        ("finished", True, "SUCCEEDED"),
        ("error", True, "FAILED"),
        ("running", False, None),
        ("paused", True, None),
    ],
)
def test_native_completion_controls_processing_fence(status, ready, expected):
    work = SimpleNamespace(
        id="work",
        space_id="space",
        binding_id="binding",
        state="RUNNING",
        evaluated_at=datetime.now(UTC),
    )
    grant = SimpleNamespace(revoked_at=datetime.now(UTC), binding_id="binding")
    binding = SimpleNamespace(id="binding", workspace_id="workspace")
    current = SimpleNamespace(
        binding_id="binding", state="RUNNING", evaluated_at=datetime.now(UTC), last_error_code=None
    )
    db = Mock()
    db.scalar.side_effect = [work, grant, binding, current]
    with (
        patch(PREFIX + "current_user_id", return_value="owner"),
        patch(
            PREFIX + "conversations.input_readiness",
            return_value={"execution_status": status, "ready": ready},
        ),
    ):
        if expected is None:
            with pytest.raises(TaskDeferred):
                poll_completed_work(db, "work")
            assert current.state == "RUNNING"
            db.flush.assert_not_called()
        else:
            poll_completed_work(db, "work")
            assert current.state == expected
            db.flush.assert_called_once()


def test_late_readiness_cannot_release_changed_binding():
    db = Mock()
    db.scalar.side_effect = [
        SimpleNamespace(
            id="work",
            space_id="space",
            binding_id="binding",
            state="RUNNING",
            evaluated_at=datetime.now(UTC),
        ),
        SimpleNamespace(revoked_at=datetime.now(UTC), binding_id="binding"),
        SimpleNamespace(id="binding", workspace_id="workspace"),
        SimpleNamespace(
            binding_id="other-binding", state="RUNNING", evaluated_at=datetime.now(UTC)
        ),
    ]
    with (
        patch(PREFIX + "current_user_id", return_value="owner"),
        patch(
            PREFIX + "conversations.input_readiness",
            return_value={"execution_status": "idle", "ready": True},
        ),
    ):
        poll_completed_work(db, "work")
    db.flush.assert_not_called()


@pytest.mark.parametrize(
    "status,ready,terminal",
    [
        ("finished", True, True),
        ("error", True, True),
        ("running", False, False),
        ("paused", True, False),
        ("idle", True, True),
    ],
)
def test_missing_evaluation_requires_native_termination_and_never_becomes_success(
    status, ready, terminal
):
    work = SimpleNamespace(
        id="work", space_id="space", binding_id="binding", state="RUNNING", evaluated_at=None
    )
    grant = SimpleNamespace(revoked_at=None, binding_id="binding")
    current = SimpleNamespace(
        binding_id="binding", state="RUNNING", evaluated_at=None, last_error_code=None
    )
    db = Mock()
    db.scalar.side_effect = [
        work,
        grant,
        SimpleNamespace(id="binding", workspace_id="workspace"),
        current,
        grant,
    ]
    with (
        patch(PREFIX + "current_user_id", return_value="owner"),
        patch(
            PREFIX + "conversations.input_readiness",
            return_value={
                "execution_status": status,
                "ready": ready,
            },
        ),
    ):
        if terminal:
            poll_completed_work(db, "work")
            assert current.state == "FAILED"
            assert current.last_error_code == "RESPONSE_HANDLER_EVALUATION_MISSING"
            assert current.evaluated_at is None
            assert grant.revoked_at is not None
        else:
            with pytest.raises(TaskDeferred):
                poll_completed_work(db, "work")
            assert current.state == "RUNNING"
            assert grant.revoked_at is None


def test_transient_native_read_failure_keeps_processing_fence():
    from talos.shared.errors import DomainError

    work = SimpleNamespace(
        id="work",
        space_id="space",
        binding_id="binding",
        state="RUNNING",
        evaluated_at=datetime.now(UTC),
    )
    db = Mock()
    db.scalar.side_effect = [
        work,
        SimpleNamespace(revoked_at=datetime.now(UTC), binding_id="binding"),
        SimpleNamespace(id="binding", workspace_id="workspace"),
    ]
    with (
        patch(PREFIX + "current_user_id", return_value="owner"),
        patch(
            PREFIX + "conversations.input_readiness",
            side_effect=DomainError(
                "RUNTIME_UNAVAILABLE",
                "temporarily unavailable",
                503,
            ),
        ),
    ):
        with pytest.raises(TaskDeferred):
            poll_completed_work(db, "work")
    assert work.state == "RUNNING"
    db.flush.assert_not_called()


def test_authorization_read_failure_is_not_retried_as_native_activity():
    from talos.shared.errors import DomainError

    db = Mock()
    db.scalar.side_effect = [
        SimpleNamespace(
            id="work",
            space_id="space",
            binding_id="binding",
            state="RUNNING",
            evaluated_at=datetime.now(UTC),
        ),
        SimpleNamespace(revoked_at=datetime.now(UTC), binding_id="binding"),
        SimpleNamespace(id="binding", workspace_id="workspace"),
    ]
    with (
        patch(PREFIX + "current_user_id", return_value="owner"),
        patch(
            PREFIX + "conversations.input_readiness",
            side_effect=DomainError(
                "ACCESS_DENIED",
                "denied",
                403,
            ),
        ),
    ):
        with pytest.raises(DomainError) as error:
            poll_completed_work(db, "work")
    assert error.value.code == "ACCESS_DENIED"
    db.flush.assert_not_called()


def test_receipt_arriving_during_native_read_uses_locked_current_value():
    work = SimpleNamespace(
        id="work", space_id="space", binding_id="binding", state="RUNNING", evaluated_at=None
    )
    grant = SimpleNamespace(revoked_at=None, binding_id="binding")
    current = SimpleNamespace(
        binding_id="binding", state="RUNNING", evaluated_at=datetime.now(UTC), last_error_code=None
    )
    db = Mock()
    db.scalar.side_effect = [
        work,
        grant,
        SimpleNamespace(id="binding", workspace_id="workspace"),
        current,
    ]
    with (
        patch(PREFIX + "current_user_id", return_value="owner"),
        patch(
            PREFIX + "conversations.input_readiness",
            return_value={"execution_status": "finished", "ready": True},
        ),
    ):
        poll_completed_work(db, "work")
    assert current.state == "SUCCEEDED"
    assert current.last_error_code is None
