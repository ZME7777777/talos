import hashlib
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.response_spaces.application import mcp_connections as connections
from talos.shared.errors import DomainError

OWNER = "00000000-0000-0000-0000-000000000001"
IDENTIFIER = "00000000-0000-0000-0000-000000000002"
TOKEN = f"fwc1.{OWNER}.{IDENTIFIER}.{'x' * 43}"
PREFIX = "talos.modules.response_spaces.application.mcp_connections."


def records():
    return [
        SimpleNamespace(
            owner_user_id=OWNER,
            binding_id="binding",
            space_id="space",
            revoked_at=None,
            token_digest=hashlib.sha256(TOKEN.encode()).hexdigest(),
            runtime_session_id="runtime",
            native_conversation_id="native",
            work_directory_version_id="directory",
        ),
        SimpleNamespace(
            lifecycle="ACTIVE",
            runtime_session_id="runtime",
            openhands_conversation_id="native",
            work_directory_version_id="directory",
        ),
    ]


@pytest.mark.parametrize("change", ["revoked", "digest", "runtime", "directory", "lifecycle"])
def test_connection_rejects_revocation_and_native_identity_changes(change):
    rows = records()
    if change == "revoked":
        rows[0].revoked_at = "now"
    if change == "digest":
        rows[0].token_digest = "wrong"
    if change == "runtime":
        rows[1].runtime_session_id = "other"
    if change == "directory":
        rows[1].work_directory_version_id = "other"
    if change == "lifecycle":
        rows[1].lifecycle = "DELETED"
    db = Mock()
    db.scalar.side_effect = rows
    with patch(PREFIX + "current_user_id", return_value=OWNER), pytest.raises(DomainError):
        connections.authenticate(db, TOKEN, role="handler")


def test_connection_does_not_authorize_missing_or_other_assignment():
    db = Mock()
    db.scalar.return_value = None
    with patch(PREFIX + "authenticate", return_value=records()[0]), pytest.raises(DomainError):
        connections.assignment_token(db, TOKEN, role="handler", assignment_id="other-work")
    query = str(db.scalar.call_args.args[0])
    assert "work_id" in query and "binding_id" in query and "space_id" in query


@pytest.mark.parametrize(
    "role,module", [("handler", "handler_authorization"), ("triage", "tool_authorization")]
)
def test_assignment_requires_existing_full_authorization_checks(role, module):
    db = Mock()
    db.scalar.return_value = SimpleNamespace(encrypted_token=b"encrypted")
    with (
        patch(PREFIX + "authenticate", return_value=records()[0]),
        patch(PREFIX + "decrypt_secret", return_value="task-token"),
        patch(
            f"talos.modules.response_spaces.application.{module}.authenticate",
            side_effect=DomainError("DENIED", "denied", 401),
        ) as validate,
        pytest.raises(DomainError),
    ):
        connections.assignment_token(db, TOKEN, role=role, assignment_id="old-task")
    validate.assert_called_once_with(db, "task-token")


def test_connection_credentials_require_explicit_assignment_id():
    with pytest.raises(DomainError):
        connections.assignment_token(Mock(), TOKEN, role="handler", assignment_id=None)


def test_legacy_task_token_cannot_select_new_assignment():
    with (
        patch(PREFIX + "authenticate_transport", return_value=SimpleNamespace(work_id="old-work")),
        pytest.raises(DomainError),
    ):
        connections.assignment_token(
            Mock(), "fwh1.legacy", role="handler", assignment_id="new-work"
        )


def test_legacy_task_token_only_retains_its_original_authority():
    with patch(PREFIX + "authenticate_transport", return_value=SimpleNamespace(work_id="old-work")):
        assert (
            connections.assignment_token(Mock(), "fwh1.legacy", role="handler", assignment_id=None)
            == "fwh1.legacy"
        )
