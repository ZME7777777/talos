"""Existing native MCP registration is authoritative during grant preparation."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from talos.modules.response_spaces.application.handler_native_tools import prepare


def test_new_handler_grant_reuses_existing_native_capability():
    db = Mock()
    work = SimpleNamespace(
        id="batch",
        issue_id="segment",
        space_id="space",
        state="DISPATCHING",
        binding_id="binding",
    )
    issue = SimpleNamespace(primary_binding_id="binding")
    reference = SimpleNamespace(capability_version_id="frozen-version", digest="frozen-digest")
    db.scalar.side_effect = [work, issue, reference, None]
    binding = SimpleNamespace(
        id="binding",
        owner_user_id="owner",
        work_directory_version_id="directory-version",
        runtime_session_id="runtime",
        openhands_conversation_id="native-conversation",
    )
    published = SimpleNamespace(
        version=SimpleNamespace(id="frozen-version", digest="frozen-digest"),
        blob=SimpleNamespace(id="blob", content_hash="hash"),
    )
    prefix = "talos.modules.response_spaces.application.handler_native_tools."
    with (
        patch(prefix + "current_user_id", return_value="owner"),
        patch(prefix + "resolve_version", return_value=published) as resolve,
        patch(prefix + "ensure_platform_mcp") as install,
        patch(prefix + "encrypt_secret", return_value=b"encrypted"),
        patch(
            "talos.modules.response_spaces.application.mcp_connections.prepare",
            return_value="test-token",
        ),
    ):
        result = prepare(db, "batch", binding)
    resolve.assert_called_once_with(db, "frozen-version")
    install.assert_not_called()
    assert result == {"FLOWWEAVE_RESPONSE_HANDLER_ACCESS": "test-token"}
    grant = db.add.call_args.args[0]
    assert grant.capability_version_id == "frozen-version"
    assert grant.capability_digest == "frozen-digest"
    assert grant.work_id == "batch"
    assert grant.fencing_generation == 1


def test_finished_handler_accepts_new_grant_without_restarting_old_turn():
    from talos.modules.response_spaces.application.handler_native_tools import update_native_access

    binding = SimpleNamespace(owner_user_id="owner", lifecycle="ACTIVE")
    runtime = Mock()
    runtime.input_readiness.return_value = SimpleNamespace(execution_status="finished", ready=True)
    prefix = "talos.modules.response_spaces.application.handler_native_tools."
    with (
        patch(prefix + "current_user_id", return_value="owner"),
        patch(
            "talos.modules.agent_sessions.application.conversations.usage_reconciliation_handle",
            return_value="handle",
        ),
        patch("talos.runtime.dependencies.get_runtime", return_value=runtime),
        patch(prefix + "prepare", return_value={"access": "token"}) as prepare_grant,
    ):
        db = Mock()
        update_native_access(db, "work", binding)
    prepare_grant.assert_called_once_with(db, "work", binding)
    runtime.update_conversation_secrets.assert_called_once_with("handle", {"access": "token"})
    runtime.run.assert_not_called()
