"""Binding-scoped connection identity for Personal Memory MCP.

OpenHands expands an MCP server's Authorization header once when the native
client is initialized; ``update_secrets`` only writes the Secret Registry and
never reaches an already running client. The connection credential must
therefore stay stable for the life of the binding and be revoked explicitly,
not rotated on a timer. Every call revalidates it against the control plane.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from talos.modules.agent_sessions.infrastructure.models import AgentConversationBinding
from talos.modules.personal_assistant.infrastructure.models import PersonalAssistantConversation
from talos.modules.users.application.security import tenant_user
from talos.modules.users.application.service import agent_session_principal
from talos.shared.credentials_crypto import decrypt_secret, encrypt_secret
from talos.shared.errors import DomainError
from talos.shared.settings import get_settings

# Legacy stateless tokens with a one-hour expiry. They are still accepted until
# they expire so an already initialized native client survives the deployment.
PREFIX = "fwpm1"
CONNECTION_PREFIX = "fwm1"


@dataclass(frozen=True, slots=True)
class PersonalMemoryAccess:
    owner_user_id: str
    binding_id: str
    expires_at: int | None = None


def denied() -> DomainError:
    return DomainError("PERSONAL_MEMORY_ACCESS_DENIED", "个人记忆访问凭据无效或已失效", 401)


def _uuid(value: str) -> str:
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError):
        raise denied() from None
    if str(parsed) != value:
        raise denied()
    return value


def legacy_parse(token: str) -> PersonalMemoryAccess:
    """Parse an unexpired legacy stateless token; never used for new issuance."""

    def key() -> bytes:
        configured = get_settings().credentials_master_key
        material = (
            configured.encode("utf-8") if configured else b"flowweave-development-credentials"
        )
        return hashlib.sha256(b"flowweave:personal-memory-mcp:v1:\0" + material).digest()

    def signature(value: str) -> str:
        return (
            base64.urlsafe_b64encode(
                hmac.new(key(), value.encode("ascii"), hashlib.sha256).digest()
            )
            .decode("ascii")
            .rstrip("=")
        )

    if not isinstance(token, str) or len(token) > 1024:
        raise denied()
    try:
        prefix, owner, binding, expires_raw, nonce, signature = token.split(".")
        expires_at = int(expires_raw)
    except (ValueError, AttributeError):
        raise denied() from None
    if (
        prefix != PREFIX
        or not 32 <= len(nonce) <= 128
        or expires_at <= int(time.time())
        or expires_at > int(time.time()) + 3601
        or not hmac.compare_digest(
            signature(".".join((prefix, owner, binding, expires_raw, nonce))),
            token.rsplit(".", 1)[1],
        )
    ):
        raise denied()
    return PersonalMemoryAccess(_uuid(owner), _uuid(binding), expires_at)


def issue(owner_user_id: str, binding_id: str, *, ttl_seconds: int = 3600) -> str:
    """Issue a legacy short-lived token. Only retained for rolling deployment."""

    if not 60 <= ttl_seconds <= 3600:
        raise ValueError("ttl_seconds must be between 60 and 3600")
    configured = get_settings().credentials_master_key
    material = configured.encode("utf-8") if configured else b"flowweave-development-credentials"
    key = hashlib.sha256(b"flowweave:personal-memory-mcp:v1:\0" + material).digest()
    owner = _uuid(owner_user_id)
    binding = _uuid(binding_id)
    expires_at = int(time.time()) + ttl_seconds
    payload = ".".join((PREFIX, owner, binding, str(expires_at), secrets.token_urlsafe(24)))
    signature = (
        base64.urlsafe_b64encode(hmac.new(key, payload.encode("ascii"), hashlib.sha256).digest())
        .decode("ascii")
        .rstrip("=")
    )
    return f"{payload}.{signature}"


parse = legacy_parse


def identity(token: str) -> tuple[str, str]:
    try:
        prefix, owner, binding, nonce = token.split(".")
        if prefix != CONNECTION_PREFIX or not 32 <= len(nonce) <= 128 or len(token) > 1024:
            raise ValueError()
        return _uuid(owner), _uuid(binding)
    except (AttributeError, ValueError):
        raise denied() from None


def prepare(db: Session, binding: AgentConversationBinding) -> str:
    """Return the binding's stable connection credential, creating it once."""
    row = db.scalar(
        select(PersonalAssistantConversation)
        .where(
            PersonalAssistantConversation.owner_user_id == binding.owner_user_id,
            PersonalAssistantConversation.binding_id == binding.id,
        )
        .with_for_update()
    )
    if row is None:
        raise denied()
    if row.mcp_revoked_at is not None:
        raise denied()
    if row.mcp_encrypted_token is None or row.mcp_token_digest is None:
        token = f"{CONNECTION_PREFIX}.{binding.owner_user_id}.{row.id}.{secrets.token_urlsafe(32)}"
        row.mcp_token_digest = hashlib.sha256(token.encode()).hexdigest()
        row.mcp_encrypted_token = encrypt_secret(token)
        db.flush()
        return token
    return decrypt_secret(row.mcp_encrypted_token)


def authorize(db: Session, token: str) -> PersonalMemoryAccess:
    """Revalidate connection identity against the control plane before each read."""
    if isinstance(token, str) and token.startswith(CONNECTION_PREFIX + "."):
        owner, conversation_id = identity(token)
        with tenant_user(owner):
            row = db.scalar(
                select(PersonalAssistantConversation).where(
                    PersonalAssistantConversation.id == conversation_id,
                    PersonalAssistantConversation.owner_user_id == owner,
                )
            )
            binding = (
                db.scalar(
                    select(AgentConversationBinding).where(
                        AgentConversationBinding.id == row.binding_id,
                        AgentConversationBinding.owner_user_id == owner,
                        AgentConversationBinding.lifecycle.in_(("ACTIVE", "PROVISIONING")),
                    )
                )
                if row is not None
                else None
            )
            if (
                row is None
                or binding is None
                or row.mcp_revoked_at is not None
                or row.mcp_token_digest is None
                or not hmac.compare_digest(
                    row.mcp_token_digest, hashlib.sha256(token.encode()).hexdigest()
                )
                or agent_session_principal(db, owner) is None
            ):
                raise denied()
        return PersonalMemoryAccess(owner, binding.id)
    access = legacy_parse(token)
    with tenant_user(access.owner_user_id):
        binding = db.scalar(
            select(AgentConversationBinding)
            .join(
                PersonalAssistantConversation,
                PersonalAssistantConversation.binding_id == AgentConversationBinding.id,
            )
            .where(
                AgentConversationBinding.id == access.binding_id,
                AgentConversationBinding.owner_user_id == access.owner_user_id,
                # The native MCP handshake happens while a newly-created
                # conversation remains provisioning. A token for that narrow
                # interval is only issued to the pending native start.
                AgentConversationBinding.lifecycle.in_(("ACTIVE", "PROVISIONING")),
                PersonalAssistantConversation.owner_user_id == access.owner_user_id,
            )
        )
        if binding is None or agent_session_principal(db, access.owner_user_id) is None:
            raise denied()
    return access


__all__ = (
    "CONNECTION_PREFIX",
    "PREFIX",
    "PersonalMemoryAccess",
    "authorize",
    "denied",
    "identity",
    "issue",
    "legacy_parse",
    "parse",
    "prepare",
)
