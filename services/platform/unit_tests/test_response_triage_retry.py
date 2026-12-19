from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.response_spaces.application.triage_retry import retry_event
from talos.shared.errors import DomainError

PREFIX = "talos.modules.response_spaces.application.triage_retry."


def test_retry_preserves_failed_membership_and_requeues_undecided_event():
    event = SimpleNamespace(id="event", triage_state="REVIEW", triage_decision_json=None)
    member = SimpleNamespace(batch_id="old-batch", decision_state="PENDING")
    db = Mock()
    db.scalar.side_effect = [event, SimpleNamespace(state="FAILED")]
    db.scalars.return_value.all.return_value = [member]
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
    ):
        result = retry_event(db, "space", "event")
    assert result["triage_state"] == "PENDING"
    assert member.batch_id == "old-batch" and member.decision_state == "REVIEW"
    assert event.triage_decision_json is None
    db.delete.assert_not_called()


@pytest.mark.parametrize("state", ["DECIDED", "CLAIMED", "RETRY"])
def test_retry_never_overwrites_decisions_or_active_claims(state):
    db = Mock()
    db.scalar.return_value = SimpleNamespace(triage_state=state, triage_decision_json=None)
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
        pytest.raises(DomainError),
    ):
        retry_event(db, "space", "event")
    db.flush.assert_not_called()


def test_running_source_batch_cannot_be_requeued():
    db = Mock()
    db.scalar.side_effect = [
        SimpleNamespace(triage_state="REVIEW", triage_decision_json=None),
        SimpleNamespace(state="RUNNING"),
    ]
    db.scalars.return_value.all.return_value = [
        SimpleNamespace(batch_id="old", decision_state="PENDING")
    ]
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
        pytest.raises(DomainError),
    ):
        retry_event(db, "space", "event")
    db.flush.assert_not_called()


def test_review_without_original_membership_requires_reconciliation():
    db = Mock()
    db.scalar.return_value = SimpleNamespace(triage_state="REVIEW", triage_decision_json=None)
    db.scalars.return_value.all.return_value = []
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
        pytest.raises(DomainError) as failure,
    ):
        retry_event(db, "space", "event")
    assert failure.value.code == "RESPONSE_EVENT_RETRY_UNCONFIRMED"
    db.flush.assert_not_called()


def test_already_queued_retry_is_idempotent_and_does_not_rewrite_memberships():
    db = Mock()
    db.scalar.return_value = SimpleNamespace(
        id="event", triage_state="PENDING", triage_decision_json=None
    )
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
    ):
        result = retry_event(db, "space", "event")
    assert result == {"event_id": "event", "triage_state": "PENDING", "already_queued": True}
    db.scalars.assert_not_called()
    db.flush.assert_not_called()


def test_archived_space_rejects_retry_before_reading_event():
    db = Mock()
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ARCHIVED")),
        pytest.raises(DomainError) as failure,
    ):
        retry_event(db, "space", "event")
    assert failure.value.code == "RESPONSE_SPACE_ARCHIVED"
    db.scalar.assert_not_called()
    db.flush.assert_not_called()


def test_review_with_committed_decision_cannot_be_replayed():
    db = Mock()
    db.scalar.return_value = SimpleNamespace(
        triage_state="REVIEW", triage_decision_json={"action": "CREATE_ISSUE", "issue_id": "issue"}
    )
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
        pytest.raises(DomainError) as failure,
    ):
        retry_event(db, "space", "event")
    assert failure.value.code == "RESPONSE_EVENT_RETRY_STATE"
    db.scalars.assert_not_called()
    db.flush.assert_not_called()


def test_missing_event_is_not_revealed_or_requeued():
    db = Mock()
    db.scalar.return_value = None
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
        pytest.raises(DomainError) as failure,
    ):
        retry_event(db, "space", "unknown-event")
    assert failure.value.code == "RESPONSE_EVENT_NOT_FOUND"
    from sqlalchemy.dialects import postgresql

    sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "owner_user_id = 'owner'" in sql
    assert "space_id = 'space'" in sql
    db.flush.assert_not_called()


def test_pending_projection_with_committed_decision_cannot_claim_retry_success():
    db = Mock()
    db.scalar.return_value = SimpleNamespace(
        id="event",
        triage_state="PENDING",
        triage_decision_json={"action": "CREATE_ISSUE", "issue_id": "existing"},
    )
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "current_user_id", return_value="owner"),
        pytest.raises(DomainError) as failure,
    ):
        retry_event(db, "space", "event")
    assert failure.value.code == "RESPONSE_EVENT_RETRY_STATE"
    db.flush.assert_not_called()
    db.scalars.assert_not_called()
