"""Repeated observations retain evidence without manufacturing attention changes."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.response_spaces.application.triage_decisions import decide

PREFIX = "talos.modules.response_spaces.application.triage_decisions."


@pytest.mark.parametrize("requires_attention", [True, False])
def test_link_decision_preserves_attention_classification(requires_attention):
    db = Mock()
    batch = SimpleNamespace(id="batch")
    member = SimpleNamespace(decision_state="PENDING")
    event = SimpleNamespace(triage_decision_json=None)
    db.scalar.side_effect = [batch, member, event]
    grant = SimpleNamespace(
        owner_user_id="owner", space_id="space", batch_id="batch", binding_id="binding"
    )
    with (
        patch(PREFIX + "tool_authorization.authenticate", return_value=grant),
        patch(
            PREFIX + "issues.issue", return_value=SimpleNamespace(row_version=3, service_key=None)
        ),
        patch(PREFIX + "issues.append_evidence") as append,
    ):
        result = decide(
            db,
            "token",
            event_id="event",
            action="LINK_ISSUE",
            reason="Repeated observation",
            issue_id="issue",
            requires_attention=requires_attention,
        )
    assert append.call_args.kwargs["requires_attention"] is requires_attention
    assert result["decision"]["requires_attention"] is requires_attention
    assert member.decision_state == "DECIDED"
    assert event.triage_state == "DECIDED"


def test_new_issue_always_requires_initial_processing():
    db = Mock()
    db.scalar.side_effect = [
        SimpleNamespace(id="batch"),
        SimpleNamespace(decision_state="PENDING"),
        SimpleNamespace(triage_decision_json=None),
    ]
    grant = SimpleNamespace(
        owner_user_id="owner", space_id="space", batch_id="batch", binding_id="binding"
    )
    with (
        patch(PREFIX + "tool_authorization.authenticate", return_value=grant),
        patch(PREFIX + "issues.create_issue", return_value={"id": "issue"}),
        patch(
            PREFIX + "issues.issue", return_value=SimpleNamespace(row_version=1, service_key=None)
        ),
        patch(PREFIX + "issues.append_evidence") as append,
    ):
        result = decide(
            db,
            "token",
            event_id="event",
            action="CREATE_ISSUE",
            reason="New problem",
            title="Problem",
            requires_attention=False,
        )
    assert append.call_args.kwargs["requires_attention"] is True
    assert result["decision"]["requires_attention"] is True


def test_explicit_service_mismatch_cannot_append_evidence():
    from talos.shared.errors import DomainError

    db = Mock()
    db.scalar.side_effect = [
        SimpleNamespace(id="batch"),
        SimpleNamespace(decision_state="PENDING"),
        SimpleNamespace(triage_decision_json=None),
    ]
    grant = SimpleNamespace(
        owner_user_id="owner", space_id="space", batch_id="batch", binding_id="binding"
    )
    with (
        patch(PREFIX + "tool_authorization.authenticate", return_value=grant),
        patch(
            PREFIX + "issues.issue",
            return_value=SimpleNamespace(row_version=1, service_key="market-service"),
        ),
        patch(PREFIX + "issues.append_evidence") as append,
        pytest.raises(DomainError) as failure,
    ):
        decide(
            db,
            "token",
            event_id="event",
            action="LINK_ISSUE",
            reason="same symptom",
            issue_id="issue",
            service_key="inventory-f",
        )
    assert failure.value.code == "RESPONSE_SERVICE_MISMATCH"
    append.assert_not_called()


@pytest.mark.parametrize("supplied", [None, "other-service"])
def test_explicit_event_marker_cannot_be_bypassed_by_cached_tool_schema(supplied):
    from talos.shared.errors import DomainError

    db = Mock()
    db.scalar.side_effect = [
        SimpleNamespace(id="batch"),
        SimpleNamespace(decision_state="PENDING"),
        SimpleNamespace(normalized_content="ERROR service_key=inventory-f。 restart"),
    ]
    grant = SimpleNamespace(
        owner_user_id="owner", space_id="space", batch_id="batch", binding_id="binding"
    )
    with (
        patch(PREFIX + "tool_authorization.authenticate", return_value=grant),
        patch(
            PREFIX + "issues.issue",
            return_value=SimpleNamespace(row_version=1, service_key="market-service"),
        ),
        patch(PREFIX + "issues.append_evidence") as append,
        pytest.raises(DomainError) as failure,
    ):
        decide(
            db,
            "token",
            event_id="event",
            action="LINK_ISSUE",
            reason="same symptom",
            issue_id="issue",
            service_key=supplied,
        )
    assert failure.value.code in {"RESPONSE_SERVICE_MISMATCH", "RESPONSE_SERVICE_KEY_MISMATCH"}
    append.assert_not_called()


def test_explicit_event_service_marker_is_saved_on_issue_creation():
    db = Mock()
    db.scalar.side_effect = [
        SimpleNamespace(id="batch"),
        SimpleNamespace(decision_state="PENDING"),
        SimpleNamespace(normalized_content="ERROR service_key=cache-mix-a。 connection refused"),
    ]
    grant = SimpleNamespace(
        owner_user_id="owner", space_id="space", batch_id="batch", binding_id="binding"
    )
    with (
        patch(PREFIX + "tool_authorization.authenticate", return_value=grant),
        patch(PREFIX + "issues.create_issue", return_value={"id": "issue"}) as create,
        patch(
            PREFIX + "issues.issue",
            return_value=SimpleNamespace(row_version=1, service_key="cache-mix-a"),
        ),
        patch(PREFIX + "issues.append_evidence"),
    ):
        result = decide(
            db,
            "token",
            event_id="event",
            action="CREATE_ISSUE",
            reason="independent fault",
            title="cache",
        )
    create.assert_called_once_with(db, "space", "cache", "cache-mix-a")
    assert result["decision"]["service_key"] == "cache-mix-a"
