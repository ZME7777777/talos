from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.response_spaces.application.triage_reconciliation import (
    reconcile_completed_batch,
)


def apply(db, readiness):
    with patch(
        "talos.modules.response_spaces.application.triage_reconciliation.current_user_id",
        return_value="owner",
    ):
        return reconcile_completed_batch(
            db,
            space_id="space",
            segment_id="segment",
            batch_id="batch",
            binding_id="binding",
            fencing_generation=3,
            readiness=readiness,
        )


@pytest.mark.parametrize(
    "status,ready,expected,state",
    [
        ("running", True, "WAIT", "ACTIVE"),
        ("paused", True, "WAIT", "ACTIVE"),
        ("unknown", True, "WAIT", "ACTIVE"),
        ("idle", False, "WAIT", "ACTIVE"),
        ("idle", True, "CONTINUE", "WAITING"),
        ("finished", True, "CONTINUE", "WAITING"),
        ("error", True, "NEEDS_REVIEW", "FAILED"),
    ],
)
def test_formal_state_releases_only_completed_batch(status, ready, expected, state):
    segment = SimpleNamespace(binding_id="binding", state="ACTIVE")
    batch = SimpleNamespace(state="SUCCEEDED", fencing_generation=3)
    db = Mock()
    db.scalar.side_effect = [segment, batch, None]
    assert apply(db, {"execution_status": status, "ready": ready}) == expected
    assert segment.state == state
    assert db.flush.call_count == (expected not in {"WAIT", "UNCHANGED"})


@pytest.mark.parametrize("change", ["binding", "generation", "batch_state", "competing"])
def test_late_observation_never_releases_new_work(change):
    segment = SimpleNamespace(
        binding_id="other" if change == "binding" else "binding", state="ACTIVE"
    )
    batch = SimpleNamespace(
        state="FAILED" if change == "batch_state" else "SUCCEEDED",
        fencing_generation=4 if change == "generation" else 3,
    )
    db = Mock()
    db.scalar.side_effect = [segment, batch, "new-batch" if change == "competing" else None]
    assert apply(db, {"execution_status": "idle", "ready": True}) == "UNCHANGED"
    assert segment.state == "ACTIVE"
    db.flush.assert_not_called()


@pytest.mark.parametrize("status", ["finished", "error", "idle"])
def test_missing_completion_receipt_preserves_decisions_and_marks_undecided_for_review(status):
    segment = SimpleNamespace(binding_id="binding", state="ACTIVE")
    batch = SimpleNamespace(state="RUNNING", fencing_generation=3)
    event = SimpleNamespace(triage_state="CLAIMED")
    grant = SimpleNamespace(revoked_at=None)
    db = Mock()
    db.scalar.side_effect = [segment, batch, None, event]
    member = SimpleNamespace(event_id="event", decision_state="PENDING")
    db.scalars.return_value.all.side_effect = [[member], [grant]]
    assert apply(db, {"execution_status": status, "ready": True}) == "NEEDS_REVIEW"
    assert batch.state == "FAILED"
    assert batch.last_error_code == "RESPONSE_TRIAGE_COMPLETION_MISSING"
    assert event.triage_state == "REVIEW"
    assert member.decision_state == "REVIEW"
    assert grant.revoked_at is not None
    assert segment.state == "FAILED"
