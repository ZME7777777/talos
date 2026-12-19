"""Conversation-scoped transport identity with exact assignment resolution.

The connection credential authorizes MCP negotiation only. Every business tool
must additionally name an assignment whose independent grant is still valid.
"""

import hashlib
import hmac
import secrets
from uuid import UUID

from sqlalchemy import select

from talos.modules.agent_sessions.infrastructure.models import AgentConversationBinding
from talos.modules.response_spaces.infrastructure.models import (
    ResponseHandlerGrant,
    ResponseMcpConnection,
    ResponseToolGrant,
)
from talos.modules.users.application.security import current_user_id
from talos.shared.credentials_crypto import decrypt_secret, encrypt_secret
from talos.shared.database import uid
from talos.shared.errors import DomainError


def denied():
    return DomainError("RESPONSE_MCP_CONNECTION_DENIED", "会话工具连接授权无效", 401)


def identity(token):
    try:
        prefix, owner, identifier, value = token.split(".")
        if prefix != "fwc1" or not 32 <= len(value) <= 128 or len(token) > 512:
            raise ValueError()
        if str(UUID(owner)) != owner or str(UUID(identifier)) != identifier:
            raise ValueError()
        return owner, identifier
    except (AttributeError, ValueError):
        raise denied() from None


def prepare(db, binding, *, space_id, role):
    if role not in {"triage", "handler"} or binding.owner_user_id != current_user_id():
        raise denied()
    # The dispatch caller holds its space/assignment lock before preparation.
    row = db.scalar(
        select(ResponseMcpConnection)
        .where(
            ResponseMcpConnection.owner_user_id == binding.owner_user_id,
            ResponseMcpConnection.binding_id == binding.id,
            ResponseMcpConnection.role == role,
        )
        .with_for_update()
    )
    if row is None:
        identifier = uid()
        token = f"fwc1.{binding.owner_user_id}.{identifier}.{secrets.token_urlsafe(32)}"
        row = ResponseMcpConnection(
            id=identifier,
            owner_user_id=binding.owner_user_id,
            space_id=space_id,
            binding_id=binding.id,
            role=role,
            runtime_session_id=binding.runtime_session_id,
            native_conversation_id=binding.openhands_conversation_id,
            work_directory_version_id=binding.work_directory_version_id,
            token_digest=hashlib.sha256(token.encode()).hexdigest(),
            encrypted_token=encrypt_secret(token),
        )
        db.add(row)
        db.flush()
    if row.revoked_at is not None or (
        row.space_id,
        row.runtime_session_id,
        row.native_conversation_id,
        row.work_directory_version_id,
    ) != (
        space_id,
        binding.runtime_session_id,
        binding.openhands_conversation_id,
        binding.work_directory_version_id,
    ):
        raise denied()
    return decrypt_secret(row.encrypted_token)


def authenticate(db, token, *, role):
    owner, identifier = identity(token)
    if owner != current_user_id() or role not in {"triage", "handler"}:
        raise denied()
    row = db.scalar(
        select(ResponseMcpConnection).where(
            ResponseMcpConnection.owner_user_id == owner,
            ResponseMcpConnection.id == identifier,
            ResponseMcpConnection.role == role,
        )
    )
    if (
        row is None
        or row.revoked_at is not None
        or not hmac.compare_digest(row.token_digest, hashlib.sha256(token.encode()).hexdigest())
    ):
        raise denied()
    binding = db.scalar(
        select(AgentConversationBinding).where(
            AgentConversationBinding.owner_user_id == owner,
            AgentConversationBinding.id == row.binding_id,
        )
    )
    if (
        binding is None
        or binding.lifecycle not in {"PROVISIONING", "ACTIVE"}
        or (
            binding.runtime_session_id,
            binding.openhands_conversation_id,
            binding.work_directory_version_id,
        )
        != (row.runtime_session_id, row.native_conversation_id, row.work_directory_version_id)
    ):
        raise denied()
    return row


def assignment_token(db, token, *, role, assignment_id):
    """Resolve only the named assignment; never infer the latest active task."""
    if not token.startswith("fwc1."):
        # Historical clients retain only their original, unexpired task grant.
        # Never reinterpret an old task token as another task's connection.
        grant = authenticate_transport(db, token, role=role)
        original_id = grant.batch_id if role == "triage" else grant.work_id
        if assignment_id is not None and assignment_id != original_id:
            raise denied()
        return token
    if not assignment_id:
        raise denied()
    connection = authenticate(db, token, role=role)
    model = ResponseToolGrant if role == "triage" else ResponseHandlerGrant
    field = model.batch_id if role == "triage" else model.work_id
    grant = db.scalar(
        select(model).where(
            model.owner_user_id == connection.owner_user_id,
            model.space_id == connection.space_id,
            model.binding_id == connection.binding_id,
            field == assignment_id,
        )
    )
    if grant is None:
        raise denied()
    # Reuse the existing complete task/fence/capability/native identity checks.
    from talos.modules.response_spaces.application import handler_authorization, tool_authorization

    credential = decrypt_secret(grant.encrypted_token)
    validator = tool_authorization if role == "triage" else handler_authorization
    validator.authenticate(db, credential)
    return credential


def transport_owner(token, *, role):
    if token.startswith("fwc1."):
        return identity(token)[0]
    from talos.modules.response_spaces.application import handler_authorization, tool_authorization

    validator = tool_authorization if role == "triage" else handler_authorization
    return validator.identity(token)[0]


def authenticate_transport(db, token, *, role):
    if token.startswith("fwc1."):
        return authenticate(db, token, role=role)
    from talos.modules.response_spaces.application import handler_authorization, tool_authorization

    validator = tool_authorization if role == "triage" else handler_authorization
    return validator.authenticate(db, token)
