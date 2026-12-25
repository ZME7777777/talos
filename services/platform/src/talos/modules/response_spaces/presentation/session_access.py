"""Narrow access to existing, frozen event-center conversations on the native gateway."""

from collections.abc import AsyncIterator

from fastapi import WebSocketException
from sqlalchemy import select
from starlette.requests import HTTPConnection

from talos.modules.agent_workspaces.infrastructure.models import AgentWorkspace
from talos.modules.response_spaces.application.session_locator import (
    execution_scope,
    find_execution_scope,
    locate,
)
from talos.modules.users.application.security import tenant_enforced_user
from talos.shared.errors import DomainError
from talos.shared.http import get_container, require_agent_session_access

# Use registered endpoints. New workspace APIs must opt in explicitly. In particular,
# no model changes, credential synchronization, history grants or private settings.
_SESSION = frozenset(
    """
get_agent_conversation agent_events agent_conversation_stream agent_conversation_hydration
agent_input_readiness agent_conversation_head agent_message agent_message_submission_status
cancel_agent_message_submission agent_context agent_pending_confirmation agent_pending_question
agent_confirmation_decision agent_condense_conversation agent_interrupt agent_resume
agent_conversation_goal agent_rerun_edited_message agent_conversation_message_index
agent_conversation_file_edit
agent_conversation_history set_agent_conversation_unread agent_attachment
delete_agent_pending_attachment
create_resumable_agent_attachment_upload resumable_agent_attachment_upload_status
upload_resumable_agent_attachment_part complete_resumable_agent_attachment_upload
cancel_resumable_agent_attachment_upload list_agent_conversations list_agent_work_directories
agent_conversation_activity get_agent_workspace_details list_agent_workspace_directory
download_agent_workspace_file list_agent_workspace_git_repositories workspace_git_branches
agent_workspace_git_log agent_workspace_git_changes agent_workspace_git_working_diff
agent_workspace_git_commit agent_workspace_git_diff agent_workspace_terminal
close_agent_workspace_terminal proxy_agent_workspace_preview proxy_agent_workspace_browser
""".split()
)


async def workspace_access(connection: HTTPConnection) -> AsyncIterator[None]:
    workspace = connection.path_params.get("workspace_id")
    container = get_container(connection)
    shared = False
    if workspace:
        async with container.database.session() as lookup:
            shared = await lookup.run_sync(
                lambda db: db.scalar(
                    select(AgentWorkspace.scope_key).where(AgentWorkspace.id == workspace)
                )
                == "response-spaces"
            )
    if not shared:
        await require_agent_session_access(connection)
        yield
        return

    endpoint = connection.scope["endpoint"].__name__
    if endpoint in {"get_agent_workspace", "get_agent_workspace_runtime"}:
        yield
        return
    query = connection.query_params
    ids = {
        value
        for value in (
            connection.path_params.get("binding_id"),
            query.get("binding_id"),
            query.get("event_binding_id"),
            query.get("active_binding_id"),
        )
        if value
    }
    try:
        if endpoint not in _SESSION or len(ids) != 1:
            raise DomainError("EVENT_SESSION_REQUIRED", "请从事件中心打开已绑定的会话", 403)
        binding_id = ids.pop()
        async with container.database.session() as lookup:
            space, owner = await lookup.run_sync(lambda db: execution_scope(db, binding_id))
        with tenant_enforced_user(owner):
            async with container.database.session() as lookup:
                target = await lookup.run_sync(lambda db: locate(db, space, binding_id))
            directory = query.get("work_directory_id")
            if target["workspace_id"] != workspace or (
                directory is not None and directory != target["work_directory_id"]
            ):
                raise DomainError("EVENT_SESSION_MISMATCH", "会话与工作目录不匹配", 403)
    except DomainError as error:
        if connection.scope["type"] == "websocket":
            raise WebSocketException(code=4403) from error
        raise
    with tenant_enforced_user(owner):
        yield


_CHILD = frozenset(
    """
child_list unread details events hydration stream readiness context message control upload
delete_attachment file reference pending_confirmation confirm
""".split()
)


async def child_access(connection: HTTPConnection) -> AsyncIterator[None]:
    """Share children only through their event parent. Native child services verify lineage."""
    parent = connection.path_params["parent_id"]
    container = get_container(connection)
    async with container.database.session() as lookup:
        scope = await lookup.run_sync(lambda db: find_execution_scope(db, parent))
    if scope is None:
        yield
        return
    if connection.scope["endpoint"].__name__ not in _CHILD:
        raise DomainError("EVENT_CHILD_CONFIGURATION_FROZEN", "事件中心会话配置已锁定", 403)
    space, owner = scope
    with tenant_enforced_user(owner):
        async with container.database.session() as lookup:
            await lookup.run_sync(lambda db: locate(db, space, parent))
        yield
