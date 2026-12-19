"""Explicitly requeue an undecided event without rewriting failed batch history."""

from sqlalchemy import select

from talos.modules.response_spaces.application.spaces import read_space
from talos.modules.response_spaces.infrastructure.models import (
    ResponseEvent,
    ResponseTriageBatch,
    ResponseTriageBatchEvent,
)
from talos.modules.users.application.security import current_user_id
from talos.shared.errors import DomainError


def retry_event(db, space_id, event_id):
    space = read_space(db, space_id, lock=True)
    if space.status == "ARCHIVED":
        raise DomainError("RESPONSE_SPACE_ARCHIVED", "归档空间不能重试", 409)
    owner = current_user_id()
    event = db.scalar(
        select(ResponseEvent)
        .where(
            ResponseEvent.owner_user_id == owner,
            ResponseEvent.space_id == space_id,
            ResponseEvent.id == event_id,
        )
        .with_for_update()
    )
    if event is None:
        raise DomainError("RESPONSE_EVENT_NOT_FOUND", "事件不存在", 404)
    if event.triage_decision_json is not None:
        raise DomainError("RESPONSE_EVENT_RETRY_STATE", "已有分诊决定的事件不能重试", 409)
    if event.triage_state == "PENDING":
        return {"event_id": event.id, "triage_state": "PENDING", "already_queued": True}
    if event.triage_state != "REVIEW" or event.triage_decision_json is not None:
        raise DomainError("RESPONSE_EVENT_RETRY_STATE", "只有未决的待复核事件可以重试", 409)
    memberships = db.scalars(
        select(ResponseTriageBatchEvent)
        .where(
            ResponseTriageBatchEvent.owner_user_id == owner,
            ResponseTriageBatchEvent.space_id == space_id,
            ResponseTriageBatchEvent.event_id == event_id,
        )
        .with_for_update()
    ).all()
    if not memberships:
        raise DomainError("RESPONSE_EVENT_RETRY_UNCONFIRMED", "事件缺少原分诊批次，需先核对", 409)
    for member in memberships:
        batch = db.scalar(
            select(ResponseTriageBatch).where(
                ResponseTriageBatch.owner_user_id == owner,
                ResponseTriageBatch.space_id == space_id,
                ResponseTriageBatch.id == member.batch_id,
            )
        )
        if batch is None or batch.state != "FAILED" or member.decision_state == "DECIDED":
            raise DomainError("RESPONSE_EVENT_RETRY_UNCONFIRMED", "原分诊批次仍需核对", 409)
    for member in memberships:
        member.decision_state = "REVIEW"
    event.triage_state = "PENDING"
    db.flush()
    return {"event_id": event.id, "triage_state": "PENDING", "already_queued": False}
