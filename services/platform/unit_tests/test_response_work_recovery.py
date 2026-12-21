from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.response_spaces.application import issue_work
from talos.shared.errors import DomainError

PREFIX = "talos.modules.response_spaces.application.issue_work."
OWNER = "00000000-0000-0000-0000-000000000001"


def work(state="FAILED", target=3, binding="binding", evaluated=None):
    return SimpleNamespace(
        id="work",
        state=state,
        target_attention_version=target,
        binding_id=binding,
        evaluated_at=evaluated,
        last_error_code="OLD",
        updated_at=None,
    )


def run(*, item=None, row=None, active=None, status=None, review=1):
    db = Mock()
    space = SimpleNamespace(status="ACTIVE")
    target = item or SimpleNamespace(
        status="INVESTIGATING",
        primary_binding_id="binding",
        reviewed_attention_version=review,
    )
    db.scalar.side_effect = [row if row is not None else work(), active]
    lookup = (
        {"return_value": status}
        if status is not None
        else {"side_effect": DomainError("AGENT_MESSAGE_SUBMISSION_NOT_FOUND", "none", 404)}
    )
    with (
        patch(PREFIX + "read_space", return_value=space),
        patch(PREFIX + "issue", return_value=target),
        patch(PREFIX + "current_user_id", return_value=OWNER),
        patch("talos.modules.agent_sessions.application.message_submissions.status", **lookup),
    ):
        return issue_work.recover_work(db, "space", "issue", "work"), db


def test_recovery_reopens_only_a_terminal_attempt_at_the_same_target():
    result, db = run()
    assert result["state"] == "PENDING"
    assert result["target_attention_version"] == 3
    db.flush.assert_called_once()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"row": work(state="RUNNING")},
        {"row": work(state="PENDING")},
        {"review": 4},
        {"active": "other-work"},
        {"row": work(binding="other-binding")},
    ],
)
def test_recovery_refuses_active_superseded_or_foreign_attempts(kwargs):
    with pytest.raises(DomainError):
        run(**kwargs)


def test_recovery_refuses_an_unreconciled_submission():
    with pytest.raises(DomainError):
        run(status={"phase": "DELIVERED", "event_id": "event"})


def test_recovery_keeps_an_unreconciled_ambiguous_submission():
    with pytest.raises(DomainError):
        run(status={"phase": "AMBIGUOUS", "event_id": None})


def test_recovery_revives_its_own_terminal_delivery_record():
    row = work()
    task = SimpleNamespace(
        state="DEAD", lease_owner="worker", lease_until="later", attempts=3, last_error="boom"
    )
    db = Mock()
    db.scalar.side_effect = [row, None, task]
    target = SimpleNamespace(
        status="INVESTIGATING", primary_binding_id="binding", reviewed_attention_version=1
    )
    with (
        patch(PREFIX + "read_space", return_value=SimpleNamespace(status="ACTIVE")),
        patch(PREFIX + "issue", return_value=target),
        patch(PREFIX + "current_user_id", return_value=OWNER),
        patch(
            "talos.modules.agent_sessions.application.message_submissions.status",
            side_effect=DomainError("AGENT_MESSAGE_SUBMISSION_NOT_FOUND", "none", 404),
        ),
    ):
        issue_work.requeue_recovered_work(db, "space", "issue", "work")
    assert task.state == "RETRY"
    assert (task.lease_owner, task.lease_until, task.attempts, task.last_error) == (
        None,
        None,
        0,
        None,
    )
