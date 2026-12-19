"""Transactional decisions for the exact events held by a native triage grant."""

import re
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from talos.modules.response_spaces.application import issues, tool_authorization
from talos.modules.response_spaces.infrastructure.models import (
    ResponseEvent,
    ResponseTriageBatch,
    ResponseTriageBatchEvent,
)
from talos.modules.tasks.application.service import enqueue
from talos.shared.database import now
from talos.shared.errors import DomainError


def decide(
    db: Session,
    token: str,
    *,
    event_id: str,
    action: Literal["IGNORE", "CREATE_ISSUE", "LINK_ISSUE"],
    reason: str,
    issue_id: str | None = None,
    title: str | None = None,
    requires_attention: bool = True,
    service_key: str | None = None,
) -> dict:
    grant = tool_authorization.authenticate(db, token, write=True)
    batch = db.scalar(
        select(ResponseTriageBatch)
        .where(
            ResponseTriageBatch.owner_user_id == grant.owner_user_id,
            ResponseTriageBatch.space_id == grant.space_id,
            ResponseTriageBatch.id == grant.batch_id,
        )
        .with_for_update()
    )
    member = db.scalar(
        select(ResponseTriageBatchEvent)
        .where(
            ResponseTriageBatchEvent.owner_user_id == grant.owner_user_id,
            ResponseTriageBatchEvent.space_id == grant.space_id,
            ResponseTriageBatchEvent.batch_id == grant.batch_id,
            ResponseTriageBatchEvent.event_id == event_id,
        )
        .with_for_update()
    )
    if batch is None or member is None:
        raise DomainError("RESPONSE_EVENT_OUTSIDE_BATCH", "事件不属于当前分诊批次", 403)
    event = db.scalar(
        select(ResponseEvent)
        .where(
            ResponseEvent.owner_user_id == grant.owner_user_id,
            ResponseEvent.space_id == grant.space_id,
            ResponseEvent.id == event_id,
        )
        .with_for_update()
    )
    if event is None:
        raise DomainError("RESPONSE_EVENT_NOT_FOUND", "事件不存在", 404)
    if member.decision_state == "DECIDED":
        return {"decision": event.triage_decision_json, "duplicate": True}
    if not reason.strip():
        raise DomainError("RESPONSE_DECISION_REASON_REQUIRED", "分诊原因不能为空", 422)
    # Explicit structured markers survive old native MCP tool schemas which
    # do not yet advertise service_key. Never infer a service from prose.
    content = getattr(event, "normalized_content", "")
    explicit_keys = set(
        re.findall(
            r"(?<![A-Za-z0-9_])service_key=([A-Za-z0-9][A-Za-z0-9_.:/-]{0,199})(?![A-Za-z0-9_.:/-])",
            content if isinstance(content, str) else "",
        )
    )
    if len(explicit_keys) > 1:
        raise DomainError("RESPONSE_SERVICE_KEY_AMBIGUOUS", "事件包含多个服务标识，请复核", 409)
    explicit_key = next(iter(explicit_keys), None)
    if explicit_key is not None:
        if service_key is not None and service_key.strip() != explicit_key:
            raise DomainError("RESPONSE_SERVICE_KEY_MISMATCH", "分诊服务标识与原始事件不一致", 409)
        service_key = explicit_key
    if service_key is not None:
        service_key = service_key.strip()
        if not service_key or len(service_key) > 200:
            raise DomainError("RESPONSE_SERVICE_KEY_INVALID", "服务标识无效", 422)
    if action == "CREATE_ISSUE":
        if not title or not title.strip() or issue_id:
            raise DomainError("RESPONSE_DECISION_INVALID", "新建问题需提供标题", 422)
        created = issues.create_issue(db, grant.space_id, title, service_key)
        issue_id = created["id"]
    if action in {"CREATE_ISSUE", "LINK_ISSUE"}:
        if not issue_id:
            raise DomainError("RESPONSE_DECISION_INVALID", "请选择关联问题", 422)
        item = issues.issue(db, grant.space_id, issue_id, lock=True)
        if service_key and item.service_key and service_key != item.service_key:
            raise DomainError(
                "RESPONSE_SERVICE_MISMATCH", "事件与问题的服务标识不同，请重新核对关联", 409
            )
        issues.append_evidence(
            db,
            grant.space_id,
            issue_id,
            expected_row_version=item.row_version,
            source_event_id=event_id,
            requires_attention=True if action == "CREATE_ISSUE" else requires_attention,
        )
    elif action != "IGNORE" or issue_id or title:
        raise DomainError("RESPONSE_DECISION_INVALID", "分诊动作无效", 422)
    event.triage_decision_json = {
        "action": action,
        "reason": reason,
        "service_key": service_key,
        "issue_id": issue_id,
        "batch_id": batch.id,
        "binding_id": grant.binding_id,
        "requires_attention": (True if action == "CREATE_ISSUE" else requires_attention)
        if action != "IGNORE"
        else False,
    }
    event.triage_state = "DECIDED"
    member.decision_state, member.decision_ref = "DECIDED", issue_id
    db.flush()
    return {"decision": event.triage_decision_json, "duplicate": False}


def complete(db: Session, token: str) -> dict:
    grant = tool_authorization.authenticate(db, token, write=True)
    batch = db.scalar(
        select(ResponseTriageBatch)
        .where(
            ResponseTriageBatch.owner_user_id == grant.owner_user_id,
            ResponseTriageBatch.space_id == grant.space_id,
            ResponseTriageBatch.id == grant.batch_id,
        )
        .with_for_update()
    )
    outstanding = db.scalar(
        select(ResponseTriageBatchEvent.id)
        .where(
            ResponseTriageBatchEvent.owner_user_id == grant.owner_user_id,
            ResponseTriageBatchEvent.space_id == grant.space_id,
            ResponseTriageBatchEvent.batch_id == grant.batch_id,
            ResponseTriageBatchEvent.decision_state != "DECIDED",
        )
        .limit(1)
    )
    if batch is None or outstanding:
        raise DomainError("RESPONSE_BATCH_INCOMPLETE", "批次仍有未分诊事件", 409)
    # Persist business completion only; OpenHands still owns execution readiness.
    batch.state = "SUCCEEDED"
    grant.revoked_at = now()
    enqueue(
        db,
        task_type="POLL_RESPONSE_TRIAGE",
        aggregate_type="RESPONSE_TRIAGE_BATCH",
        aggregate_id=batch.id,
        idempotency_key=f"response-triage-poll:{batch.id}",
    )
    db.flush()
    return {"batch_id": batch.id, "completed": True}
