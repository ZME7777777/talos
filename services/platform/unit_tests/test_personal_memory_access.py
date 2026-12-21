import hashlib
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.personal_assistant.application import memory_access
from talos.shared.errors import DomainError

OWNER = "00000000-0000-0000-0000-000000000001"
CONVERSATION = "00000000-0000-0000-0000-000000000002"
BINDING = "00000000-0000-0000-0000-000000000003"
TOKEN = f"fwm1.{OWNER}.{CONVERSATION}.{'x' * 43}"
PREFIX = "talos.modules.personal_assistant.application.memory_access."


def conversation(**changes):
    values = dict(
        id=CONVERSATION,
        owner_user_id=OWNER,
        binding_id=BINDING,
        mcp_token_digest=hashlib.sha256(TOKEN.encode()).hexdigest(),
        mcp_encrypted_token=b"encrypted",
        mcp_revoked_at=None,
    )
    values.update(changes)
    return SimpleNamespace(**values)


def binding(**changes):
    values = dict(id=BINDING, owner_user_id=OWNER, lifecycle="ACTIVE")
    values.update(changes)
    return SimpleNamespace(**values)


def test_connection_identity_requires_its_own_prefix_and_uuids():
    assert memory_access.identity(TOKEN) == (OWNER, CONVERSATION)
    for forged in (
        f"fwpm1.{OWNER}.{CONVERSATION}.{'x' * 43}",
        f"fwm1.{OWNER}.not-a-uuid.{'x' * 43}",
        f"fwm1.{OWNER}.{CONVERSATION}.short",
    ):
        with pytest.raises(DomainError):
            memory_access.identity(forged)


def test_prepare_creates_the_connection_once_and_then_reuses_it():
    row = conversation(mcp_token_digest=None, mcp_encrypted_token=None)
    db = Mock()
    db.scalar.return_value = row
    with patch(PREFIX + "encrypt_secret", return_value=b"sealed") as encrypt:
        first = memory_access.prepare(db, binding())
    assert first.startswith(f"fwm1.{OWNER}.{CONVERSATION}.")
    assert row.mcp_token_digest == hashlib.sha256(first.encode()).hexdigest()
    assert row.mcp_encrypted_token == b"sealed"
    encrypt.assert_called_once()
    db.flush.assert_called_once()
    db.scalar.return_value = conversation()
    with patch(PREFIX + "decrypt_secret", return_value=TOKEN) as decrypt:
        assert memory_access.prepare(db, binding()) == TOKEN
    decrypt.assert_called_once_with(b"encrypted")


@pytest.mark.parametrize(
    "change", ["revoked", "digest", "no-token", "lifecycle", "principal", "missing-binding"]
)
def test_connection_is_revalidated_against_the_control_plane(change):
    row = conversation()
    target = binding()
    if change == "revoked":
        row.mcp_revoked_at = "now"
    if change == "digest":
        row.mcp_token_digest = "wrong"
    if change == "no-token":
        row.mcp_token_digest = None
    # The lifecycle filter runs in SQL, so an inactive binding resolves to no row.
    resolved = None if change in {"lifecycle", "missing-binding"} else target
    db = Mock()
    db.scalar.side_effect = [row, resolved]
    principal = None if change == "principal" else SimpleNamespace(id=OWNER)
    with (
        patch(PREFIX + "tenant_user"),
        patch(PREFIX + "agent_session_principal", return_value=principal),
        pytest.raises(DomainError),
    ):
        memory_access.authorize(db, TOKEN)


def test_connection_authorizes_the_bound_binding_without_expiry():
    db = Mock()
    db.scalar.side_effect = [conversation(), binding()]
    with (
        patch(PREFIX + "tenant_user"),
        patch(PREFIX + "agent_session_principal", return_value=SimpleNamespace(id=OWNER)),
    ):
        access = memory_access.authorize(db, TOKEN)
    assert (access.owner_user_id, access.binding_id, access.expires_at) == (
        OWNER,
        BINDING,
        None,
    )


def test_legacy_stateless_token_is_still_parsed_until_expiry():
    with patch(
        PREFIX + "legacy_parse",
        return_value=memory_access.PersonalMemoryAccess(OWNER, BINDING, 123),
    ) as legacy:
        db = Mock()
        db.scalar.return_value = binding()
        with (
            patch(PREFIX + "tenant_user"),
            patch(PREFIX + "agent_session_principal", return_value=SimpleNamespace(id=OWNER)),
        ):
            memory_access.authorize(db, f"fwpm1.{OWNER}.{BINDING}.1.{'x' * 32}.sig")
    legacy.assert_called_once()
