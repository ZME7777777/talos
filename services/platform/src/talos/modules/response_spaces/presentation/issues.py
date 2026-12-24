"""Owned problem and append-only evidence APIs."""

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from talos.modules.response_spaces.application import issues
from talos.shared.http import Db, get_container, run_sync

router = APIRouter()


class IssueCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=300)
    service_key: str | None = Field(default=None, max_length=200)


class EvidenceAppend(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    source_event_id: str = Field(min_length=1, max_length=36)
    requires_attention: bool = True


@router.get("/event-center/{space_id}/issues")
async def list_issues(
    space_id: str,
    db: Db,
    after_number: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict:
    return await run_sync(
        db, lambda session: issues.list_issues(session, space_id, after_number, limit)
    )


@router.post("/event-center/{space_id}/issues", status_code=201)
async def create_issue(space_id: str, payload: IssueCreate, db: Db) -> dict:
    return await run_sync(
        db,
        lambda session: issues.create_issue(session, space_id, payload.title, payload.service_key),
    )


@router.get("/event-center/{space_id}/issues/{issue_id}")
async def get_issue(space_id: str, issue_id: str, db: Db) -> dict:
    return await run_sync(
        db, lambda session: issues.project(issues.issue(session, space_id, issue_id))
    )


@router.get("/event-center/{space_id}/issues/{issue_id}/evidence")
async def evidence(
    space_id: str,
    issue_id: str,
    db: Db,
    after_version: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict:
    return await run_sync(
        db, lambda session: issues.evidence(session, space_id, issue_id, after_version, limit)
    )


@router.post("/event-center/{space_id}/issues/{issue_id}/evidence", status_code=201)
async def append_evidence(space_id: str, issue_id: str, payload: EvidenceAppend, db: Db) -> dict:
    return await run_sync(
        db,
        lambda session: issues.append_evidence(session, space_id, issue_id, **payload.model_dump()),
    )


@router.get("/event-center/{space_id}/events/{event_id}/original")
async def original_event(space_id: str, event_id: str, db: Db) -> dict:
    return await run_sync(db, lambda session: issues.original_event(session, space_id, event_id))


@router.get("/event-center/{space_id}/issues/{issue_id}/events")
async def linked_issue_events(
    space_id: str,
    issue_id: str,
    db: Db,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict:
    return await run_sync(
        db,
        lambda session: issues.linked_events(
            session,
            space_id,
            issue_id,
            offset=offset,
            limit=limit,
        ),
    )


@router.get("/event-center/{space_id}/issues/{issue_id}/work/{work_id}")
async def get_issue_work(space_id: str, issue_id: str, work_id: str, db: Db) -> dict:
    from talos.modules.response_spaces.application.issue_work import read_work

    return await run_sync(db, lambda session: read_work(session, space_id, issue_id, work_id))


@router.get("/event-center/{space_id}/issues/{issue_id}/work")
async def list_issue_work(
    space_id: str,
    issue_id: str,
    db: Db,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict:
    from talos.modules.response_spaces.application.issue_work import list_work

    return await run_sync(
        db, lambda session: list_work(session, space_id, issue_id, offset=offset, limit=limit)
    )


@router.get("/event-center/{space_id}/issues/{issue_id}/work/{work_id}/evidence")
async def get_work_evidence(
    space_id: str,
    issue_id: str,
    work_id: str,
    db: Db,
    after_version: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict:
    from talos.modules.response_spaces.application.issue_work import work_evidence

    return await run_sync(
        db,
        lambda session: work_evidence(
            session, space_id, issue_id, work_id, after_version=after_version, limit=limit
        ),
    )


@router.post("/event-center/{space_id}/issues/{issue_id}/work/{work_id}/recover")
async def recover_issue_work(
    space_id: str, issue_id: str, work_id: str, db: Db, request: Request
) -> dict:
    from talos.modules.response_spaces.application.issue_work import requeue_recovered_work
    from talos.modules.users.application.security import tenant_enforced_user

    async with get_container(request).database.session() as lookup:
        owner = await lookup.run_sync(
            lambda session: issues.issue(session, space_id, issue_id).owner_user_id
        )
    with tenant_enforced_user(owner):
        return await run_sync(
            db, lambda session: requeue_recovered_work(session, space_id, issue_id, work_id)
        )
