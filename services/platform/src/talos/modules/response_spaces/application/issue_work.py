"""Prepare one processing intent per issue under the issue row lock."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from talos.modules.response_spaces.application.issues import issue
from talos.modules.response_spaces.application.spaces import read_space
from talos.modules.response_spaces.infrastructure.models import ResponseIssueWork
from talos.modules.users.application.security import current_user_id
from talos.shared.database import uid

ACTIVE_STATES = ("PENDING", "DISPATCHING", "RUNNING", "UNKNOWN")


def prepare_issue_work(db: Session, space_id: str, issue_id: str) -> str | None:
    space = read_space(db, space_id, lock=True)
    item = issue(db, space_id, issue_id, lock=True)
    if space.status != "ACTIVE" or item.status not in {"OPEN", "INVESTIGATING", "OBSERVING"}:
        return None
    if item.attention_version <= item.reviewed_attention_version:
        return None
    existing = db.scalar(
        select(ResponseIssueWork).where(
            ResponseIssueWork.owner_user_id == current_user_id(),
            ResponseIssueWork.space_id == space_id,
            ResponseIssueWork.issue_id == issue_id,
            ResponseIssueWork.state.in_(ACTIVE_STATES),
        )
    )
    if existing is not None:
        # Keep the original assignment immutable; later evidence remains pending.
        return existing.id
    previous = db.scalar(
        select(ResponseIssueWork).where(
            ResponseIssueWork.owner_user_id == current_user_id(),
            ResponseIssueWork.space_id == space_id,
            ResponseIssueWork.issue_id == issue_id,
            ResponseIssueWork.target_attention_version == item.attention_version,
        )
    )
    if previous is not None:
        # A failed attempt requires explicit recovery, not an endless retry loop.
        return None
    work = ResponseIssueWork(
        id=uid(),
        owner_user_id=current_user_id(),
        space_id=space_id,
        issue_id=issue_id,
        target_attention_version=item.attention_version,
        target_evidence_version=item.evidence_version,
        binding_id=item.primary_binding_id,
        state="PENDING",
    )
    db.add(work)
    db.flush()
    return work.id


RECOVERABLE_STATES = ("FAILED", "UNKNOWN")


def recover_work(db: Session, space_id: str, issue_id: str, work_id: str) -> dict:
    """Re-open one terminal attempt at the same frozen target for explicit recovery.

    Recovery never advances evidence or attention versions, never reuses a
    revoked grant, and never starts a second active attempt: it returns the
    existing attempt to PENDING under the issue lock so the normal dispatcher
    re-delivers it. A superseded attempt (newer evidence already reviewed by a
    later attempt) is refused instead of being silently resurrected.
    """
    from talos.shared.database import now
    from talos.shared.errors import DomainError

    space = read_space(db, space_id, lock=True)
    item = issue(db, space_id, issue_id, lock=True)
    work = db.scalar(
        select(ResponseIssueWork)
        .where(
            ResponseIssueWork.owner_user_id == current_user_id(),
            ResponseIssueWork.space_id == space_id,
            ResponseIssueWork.issue_id == issue_id,
            ResponseIssueWork.id == work_id,
        )
        .with_for_update()
    )
    if work is None:
        raise DomainError("RESPONSE_ISSUE_WORK_NOT_FOUND", "问题处理任务不存在", 404)
    if space.status != "ACTIVE" or item.status not in {"OPEN", "INVESTIGATING", "OBSERVING"}:
        raise DomainError("RESPONSE_WORK_NOT_RECOVERABLE", "事件中心或问题当前不可处理", 409)
    if work.state not in RECOVERABLE_STATES:
        raise DomainError("RESPONSE_WORK_NOT_RECOVERABLE", "只有失败或结果未知的任务可恢复", 409)
    if work.target_attention_version < item.reviewed_attention_version:
        raise DomainError("RESPONSE_WORK_SUPERSEDED", "该任务目标已被后续处理覆盖", 409)
    active = db.scalar(
        select(ResponseIssueWork.id).where(
            ResponseIssueWork.owner_user_id == current_user_id(),
            ResponseIssueWork.space_id == space_id,
            ResponseIssueWork.issue_id == issue_id,
            ResponseIssueWork.id != work.id,
            ResponseIssueWork.state.in_(ACTIVE_STATES),
        )
    )
    if active is not None:
        raise DomainError("RESPONSE_WORK_ALREADY_ACTIVE", "该问题已有进行中的处理任务", 409)
    if work.binding_id is not None and work.binding_id != item.primary_binding_id:
        raise DomainError("RESPONSE_HANDLER_BINDING_MISMATCH", "处理会话身份需要核对", 409)
    # A prior continuation may have left a delivered or ambiguous ledger
    # entry. Re-dispatch reads that ledger first and would adopt the old turn
    # instead of sending a new one, so recovery must refuse until it is
    # reconciled rather than silently marking the task RUNNING.
    from talos.modules.agent_sessions.application import message_submissions

    if work.binding_id is not None:
        try:
            status = message_submissions.status(
                db, work.binding_id, f"response-handler-continuation:{work.id}"
            )
        except DomainError as exc:
            if exc.code != "AGENT_MESSAGE_SUBMISSION_NOT_FOUND":
                raise
            status = None
        if status is not None and status.get("phase") not in {"FAILED", "CANCELLED"}:
            raise DomainError(
                "RESPONSE_WORK_SUBMISSION_UNRECONCILED",
                "上次提交结果尚未对账，暂不能重派",
                409,
            )
        if status is not None and status.get("phase") == "CANCELLED":
            # Re-dispatch raises for a cancelled ledger entry. Remove the
            # tombstone only after proving no native append happened.
            if status.get("event_id"):
                raise DomainError(
                    "RESPONSE_WORK_SUBMISSION_UNRECONCILED",
                    "上次提交结果尚未对账，暂不能重派",
                    409,
                )
            from sqlalchemy import delete

            from talos.modules.agent_sessions.infrastructure.models import (
                AgentMessageSubmission,
            )

            db.execute(
                delete(AgentMessageSubmission).where(
                    AgentMessageSubmission.owner_user_id == current_user_id(),
                    AgentMessageSubmission.binding_id == work.binding_id,
                    AgentMessageSubmission.submission_id
                    == f"response-handler-continuation:{work.id}",
                    AgentMessageSubmission.phase == "CANCELLED",
                    AgentMessageSubmission.event_id.is_(None),
                )
            )
    # A terminal attempt's authorization was retired with it. Clear the receipt
    # so the native turn must call complete_response_work again; the
    # dispatcher then issues a fresh grant for this same frozen assignment.
    work.state = "PENDING"
    work.evaluated_at = None
    work.last_error_code = None
    work.updated_at = now()
    db.flush()
    return {
        "work_id": work.id,
        "state": work.state,
        "target_attention_version": work.target_attention_version,
        "binding_id": work.binding_id,
    }


def requeue_recovered_work(db: Session, space_id: str, issue_id: str, work_id: str) -> dict:
    """Recover one attempt and make its dispatch task runnable again.

    The original delivery record is terminal, so a plain ``enqueue`` would only
    return it. Move that exact record back to RETRY under its own lock instead
    of creating a second task for the same attempt.
    """
    from datetime import UTC, datetime

    from talos.modules.tasks.infrastructure.models import BackgroundTask
    from talos.shared.domain.enums import TaskState

    result = recover_work(db, space_id, issue_id, work_id)
    task = db.scalar(
        select(BackgroundTask)
        .where(
            BackgroundTask.owner_user_id == current_user_id(),
            BackgroundTask.idempotency_key == f"response-handler:{work_id}",
        )
        .with_for_update()
    )
    if task is not None and task.state in {TaskState.DEAD, TaskState.SUCCEEDED}:
        task.state = TaskState.RETRY
        task.lease_owner = None
        task.lease_until = None
        task.attempts = 0
        task.available_at = datetime.now(UTC)
        task.last_error = None
    db.flush()
    return result


def read_work(db: Session, space_id: str, issue_id: str, work_id: str) -> dict:
    """Read a processing assignment without granting access by opaque ID alone."""
    from talos.shared.errors import DomainError

    item = issue(db, space_id, issue_id)
    work = db.scalar(
        select(ResponseIssueWork).where(
            ResponseIssueWork.owner_user_id == current_user_id(),
            ResponseIssueWork.space_id == space_id,
            ResponseIssueWork.issue_id == issue_id,
            ResponseIssueWork.id == work_id,
        )
    )
    if work is None:
        raise DomainError("RESPONSE_ISSUE_WORK_NOT_FOUND", "问题处理任务不存在", 404)
    return {
        "id": work.id,
        "space_id": work.space_id,
        "issue_id": work.issue_id,
        "state": work.state,
        "binding_id": work.binding_id,
        "target_attention_version": work.target_attention_version,
        "latest_attention_version": item.attention_version,
        "reviewed_attention_version": item.reviewed_attention_version,
        "has_newer_evidence": item.attention_version > work.target_attention_version,
        "last_error_code": work.last_error_code,
        "created_at": work.created_at,
        "updated_at": work.updated_at,
    }


def list_work(db: Session, space_id: str, issue_id: str, *, offset: int, limit: int) -> dict:
    """Bounded history projection; every row belongs to the authorized issue."""
    from talos.shared.errors import DomainError

    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise DomainError("RESPONSE_WORK_PAGE_INVALID", "处理记录分页参数无效", 422)
    item = issue(db, space_id, issue_id)
    rows = db.scalars(
        select(ResponseIssueWork)
        .where(
            ResponseIssueWork.owner_user_id == current_user_id(),
            ResponseIssueWork.space_id == space_id,
            ResponseIssueWork.issue_id == issue_id,
        )
        .order_by(ResponseIssueWork.created_at.desc(), ResponseIssueWork.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {
        "items": [
            {
                "id": work.id,
                "state": work.state,
                "binding_id": work.binding_id,
                "target_attention_version": work.target_attention_version,
                "has_newer_evidence": item.attention_version > work.target_attention_version,
                "last_error_code": work.last_error_code,
                "created_at": work.created_at,
                "updated_at": work.updated_at,
            }
            for work in rows[:limit]
        ],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


def work_evidence(
    db: Session, space_id: str, issue_id: str, work_id: str, *, after_version: int, limit: int
) -> dict:
    """Read only evidence inside the assignment's immutable upper boundary."""
    from talos.modules.response_spaces.infrastructure.models import ResponseIssueEvidence
    from talos.shared.errors import DomainError

    if (
        type(after_version) is not int
        or after_version < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise DomainError("RESPONSE_WORK_PAGE_INVALID", "证据分页参数无效", 422)
    item = issue(db, space_id, issue_id)
    work = db.scalar(
        select(ResponseIssueWork).where(
            ResponseIssueWork.owner_user_id == current_user_id(),
            ResponseIssueWork.space_id == space_id,
            ResponseIssueWork.issue_id == issue_id,
            ResponseIssueWork.id == work_id,
        )
    )
    if work is None:
        raise DomainError("RESPONSE_ISSUE_WORK_NOT_FOUND", "问题处理任务不存在", 404)
    upper = work.target_evidence_version
    if type(upper) is not int or upper < 1:
        raise DomainError("RESPONSE_WORK_EVIDENCE_UNKNOWN", "任务证据边界未知，需显式恢复", 409)
    rows = db.scalars(
        select(ResponseIssueEvidence)
        .where(
            ResponseIssueEvidence.owner_user_id == current_user_id(),
            ResponseIssueEvidence.space_id == space_id,
            ResponseIssueEvidence.issue_id == issue_id,
            ResponseIssueEvidence.version > after_version,
            ResponseIssueEvidence.version <= upper,
        )
        .order_by(ResponseIssueEvidence.version)
        .limit(limit + 1)
    ).all()
    return {
        "work_id": work.id,
        "through_version": upper,
        "latest_evidence_version": item.evidence_version,
        "has_newer_evidence": item.evidence_version > upper,
        "items": [
            {
                key: getattr(row, key)
                for key in (
                    "id",
                    "version",
                    "change_kind",
                    "title",
                    "source_event_id",
                    "attention_version",
                    "detail_json",
                    "created_at",
                )
            }
            for row in rows[:limit]
        ],
        "next_after_version": rows[limit - 1].version if len(rows) > limit else None,
    }
