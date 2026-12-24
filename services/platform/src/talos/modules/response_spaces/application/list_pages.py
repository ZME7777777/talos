"""Bounded, space-scoped UI list queries; searches precede pagination."""

from typing import Any

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from talos.modules.response_spaces.application.spaces import read_space
from talos.modules.response_spaces.infrastructure.models import (
    ResponseEvent,
    ResponseIssue,
    ResponseIssueEvent,
    ResponseIssueEvidence,
    ResponseIssueWork,
    ResponseSpace,
    ResponseTriageBatch,
    ResponseTriageBatchEvent,
    ResponseTriageSession,
    ResponseTrigger,
)
from talos.shared.errors import DomainError


def list_page(
    db: Session,
    resource: str,
    *,
    space_id: str | None = None,
    issue_id: str | None = None,
    query: str = "",
    status: str = "",
    sort: str = "",
    order: str = "desc",
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    models: dict[str, type[Any]] = {
        "work": ResponseIssueWork,
        "spaces": ResponseSpace,
        "triggers": ResponseTrigger,
        "issues": ResponseIssue,
        "events": ResponseEvent,
        "triage": ResponseTriageSession,
        "evidence": ResponseIssueEvidence,
        "linked-events": ResponseEvent,
    }
    model = models.get(resource)
    sortable = {
        "work": ["created_at", "state", "target_attention_version"],
        "spaces": ["name", "status", "created_at"],
        "triggers": ["name", "enabled", "created_at"],
        "issues": ["issue_number", "title", "status", "severity", "evidence_version"],
        "events": ["received_at", "triage_state"],
        "linked-events": ["received_at", "triage_state"],
        "triage": ["business_date", "segment_no", "state"],
        "evidence": ["version", "created_at"],
    }
    if (
        model is None
        or offset < 0
        or not 1 <= limit <= 100
        or len(query) > 200
        or order not in ("asc", "desc")
        or (sort and sort not in sortable[resource])
    ):
        raise DomainError("RESPONSE_LIST_QUERY_INVALID", "列表查询参数无效", 422)
    if resource != "spaces":
        if not space_id:
            raise DomainError("RESPONSE_SPACE_NOT_FOUND", "请指定事件中心", 422)
        read_space(db, space_id)
    statement = select(model)
    if resource != "spaces":
        statement = statement.where(model.space_id == space_id)
    if resource in ("evidence", "linked-events", "work"):
        from talos.modules.response_spaces.application.issues import has_current_link, issue

        if not space_id or not issue_id:
            raise DomainError("RESPONSE_ISSUE_NOT_FOUND", "请指定问题", 422)
        issue(db, space_id, issue_id)
        if resource != "linked-events":
            statement = statement.where(model.issue_id == issue_id)
        else:
            statement = statement.where(has_current_link(issue_id))
    fields = {
        "work": ["state", "last_error_code", "target_attention_version"],
        "spaces": ["name"],
        "triggers": ["name", "feishu_chat_id", "message_pattern"],
        "issues": ["id", "title", "service_key", "status", "issue_number"],
        "events": ["id", "normalized_content", "source_message_id"],
        "linked-events": ["id", "normalized_content", "source_message_id"],
        "triage": ["id", "business_date", "segment_no", "state"],
        "evidence": ["title", "change_kind", "version"],
    }[resource]
    if query.strip():
        statement = statement.where(
            or_(
                *[
                    cast(getattr(model, field), String).icontains(query.strip(), autoescape=True)
                    for field in fields
                ]
            )
        )
    if status and resource == "events":
        statement = statement.where(ResponseEvent.triage_state == status)
    if status and resource == "issues":
        statement = statement.where(ResponseIssue.status == status)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    primary = getattr(model, sort) if sort else getattr(model, "created_at", model.id)
    direction = primary.asc() if order == "asc" else primary.desc()
    tiebreak = model.id.asc() if order == "asc" else model.id.desc()
    rows = db.scalars(statement.order_by(direction, tiebreak).offset(offset).limit(limit)).all()
    allowed = {
        "work": ["id", "state", "last_error_code", "target_attention_version", "created_at"],
        "spaces": ["id", "name", "status", "row_version"],
        "triggers": [
            "id",
            "name",
            "feishu_chat_id",
            "message_pattern",
            "enabled",
            "bot_webhook_secret_ref",
        ],
        "issues": [
            "id",
            "issue_number",
            "title",
            "service_key",
            "status",
            "severity",
            "evidence_version",
            "primary_binding_id",
        ],
        "events": [
            "id",
            "trigger_id",
            "normalized_content",
            "source_message_id",
            "received_at",
            "triage_state",
            "triage_decision_json",
        ],
        "linked-events": [
            "id",
            "trigger_id",
            "normalized_content",
            "source_message_id",
            "received_at",
            "triage_state",
            "triage_decision_json",
        ],
        "triage": ["id", "business_date", "segment_no", "state", "binding_id"],
        "evidence": [
            "id",
            "version",
            "title",
            "change_kind",
            "source_event_id",
            "detail_json",
            "created_at",
        ],
    }[resource]
    items: list[dict[str, Any]] = [{key: getattr(row, key) for key in allowed} for row in rows]
    if resource in ("events", "linked-events"):
        names = {
            key: value
            for key, value in db.execute(
                select(ResponseTrigger.id, ResponseTrigger.name).where(
                    ResponseTrigger.id.in_([item["trigger_id"] for item in items]),
                    ResponseTrigger.space_id == space_id,
                )
            ).all()
        }
        for item in items:
            item["content"] = item.pop("normalized_content")
            item["trigger_name"] = names.get(item["trigger_id"], "")
    if resource == "issues" and rows:
        counts = {
            key: value
            for key, value in db.execute(
                select(
                    ResponseIssueEvent.issue_id,
                    func.count(func.distinct(ResponseIssueEvent.event_id)),
                )
                .where(
                    ResponseIssueEvent.space_id == space_id,
                    ResponseIssueEvent.is_current.is_(True),
                    ResponseIssueEvent.issue_id.in_([row.id for row in rows]),
                )
                .group_by(ResponseIssueEvent.issue_id)
            ).all()
        }
        for item in items:
            item["event_count"] = counts.get(item["id"], 0)
    if resource == "triage" and rows:
        triage_counts = db.execute(
            select(
                ResponseTriageBatch.triage_session_id,
                func.count(func.distinct(ResponseTriageBatch.id)),
                func.count(ResponseTriageBatchEvent.id),
                func.count(func.distinct(ResponseTriageBatchEvent.decision_ref)),
            )
            .outerjoin(
                ResponseTriageBatchEvent,
                (ResponseTriageBatchEvent.owner_user_id == ResponseTriageBatch.owner_user_id)
                & (ResponseTriageBatchEvent.space_id == ResponseTriageBatch.space_id)
                & (ResponseTriageBatchEvent.batch_id == ResponseTriageBatch.id),
            )
            .where(
                ResponseTriageBatch.space_id == space_id,
                ResponseTriageBatch.triage_session_id.in_([row.id for row in rows]),
            )
            .group_by(ResponseTriageBatch.triage_session_id)
        ).all()
        by_id = {
            identifier: (batches, events, issues)
            for identifier, batches, events, issues in triage_counts
        }
        for item in items:
            batches, events, issues = by_id.get(item["id"], (0, 0, 0))
            item.update(batch_count=batches, event_count=events, issue_count=issues)
    return {
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "sort": sort,
        "order": order,
        "next_offset": offset + limit if offset + limit < total else None,
    }
