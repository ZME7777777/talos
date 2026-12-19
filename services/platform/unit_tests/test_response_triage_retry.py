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
