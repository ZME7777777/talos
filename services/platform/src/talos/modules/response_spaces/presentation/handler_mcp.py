"""Issue-scoped native handler MCP context endpoint."""

import json
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from talos.modules.response_spaces.application import (
    handler_authorization,
    handler_completion,
    handler_context,
    mcp_connections,
)
from talos.modules.users.application.security import tenant_user
from talos.shared.http import get_container, run_blocking_history, run_blocking_mutation

router = APIRouter()
MCP_PATH = handler_authorization.MCP_PATH


class HandlerReadArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_id: str = Field(
        min_length=36,
        max_length=36,
        description=(
            "The assignment ID from the task message. Every call must repeat it; "
            "the connection cannot infer the assignment."
        ),
    )
    resource: Literal["assignment", "issue", "evidence", "original_event"]
    after_version: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=50)
    event_id: str | None = Field(default=None, min_length=1, max_length=36)


TOOL = {
    "name": "read_response_issue",
    "description": "Read the assigned processing task and its issue evidence by ID.",
    "inputSchema": HandlerReadArguments.model_json_schema(),
}


class CompleteArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_id: str = Field(
        min_length=36,
        max_length=36,
        description=(
            "The assignment ID from the task message. Every call must repeat it; "
            "the connection cannot infer the assignment."
        ),
    )


COMPLETE_TOOL = {
    "name": "complete_response_work",
    "description": (
        "Confirm evaluation of all evidence in this assignment; newer evidence stays pending."
    ),
    "inputSchema": CompleteArguments.model_json_schema(),
}


def reply(identity: Any, value: dict, *, error: bool = False) -> JSONResponse:
    return JSONResponse(
        jsonable_encoder({"jsonrpc": "2.0", "id": identity, "error" if error else "result": value}),
        headers={"Cache-Control": "no-store"},
    )


@router.post(MCP_PATH)
async def handle(request: Request) -> Response:
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer "):
        raise handler_authorization.denied()
    token = header[7:]
    owner = mcp_connections.transport_owner(token, role="handler")
    container = get_container(request)
    with tenant_user(owner):
        await run_blocking_history(
            container,
            lambda db: bool(mcp_connections.authenticate_transport(db, token, role="handler")),
        )
    decision = await container.rate_limiter.allow(
        "response-handler-mcp", owner, limit=120, window_seconds=60
    )
    if not decision.allowed:
        return Response(status_code=429)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 16_384:
            return Response(status_code=413)
    try:
        message = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return reply(None, {"code": -32700, "message": "Invalid JSON"}, error=True)
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return reply(None, {"code": -32600, "message": "Invalid request"}, error=True)
    identity = message.get("id")
    method = message.get("method")
    if "id" not in message and method == "notifications/initialized":
        return Response(status_code=202)
    if not isinstance(identity, str | int) or isinstance(identity, bool):
        return reply(None, {"code": -32600, "message": "Invalid ID"}, error=True)
    if method == "initialize":
        return reply(
            identity,
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": handler_authorization.SERVER_NAME, "version": "1.0.0"},
            },
        )
    if method == "ping":
        return reply(identity, {})
    if method == "tools/list":
        return reply(identity, {"tools": [TOOL, COMPLETE_TOOL]})
    params = message.get("params", {})
    if (
        method != "tools/call"
        or not isinstance(params, dict)
        or params.get("name") not in {TOOL["name"], COMPLETE_TOOL["name"]}
    ):
        return reply(
            identity, {"code": -32601, "message": "Method or tool unavailable"}, error=True
        )
    try:
        with tenant_user(owner):
            if params["name"] == COMPLETE_TOOL["name"]:
                args = CompleteArguments.model_validate(params.get("arguments", {}))
                result = await run_blocking_mutation(
                    container,
                    lambda db: handler_completion.complete_work(
                        db,
                        mcp_connections.assignment_token(
                            db, token, role="handler", assignment_id=args.work_id
                        ),
                    ),
                )
            else:
                args = HandlerReadArguments.model_validate(params.get("arguments", {}))
                operation = (
                    run_blocking_mutation if args.resource == "evidence" else run_blocking_history
                )
                result = await operation(
                    container,
                    lambda db: handler_context.read_context(
                        db,
                        mcp_connections.assignment_token(
                            db, token, role="handler", assignment_id=args.work_id
                        ),
                        **args.model_dump(exclude={"work_id"}),
                    ),
                )
    except (ValueError, ValidationError):
        return reply(identity, {"code": -32602, "message": "Invalid tool arguments"}, error=True)
    return reply(
        identity,
        {
            "content": [
                {"type": "text", "text": json.dumps(jsonable_encoder(result), ensure_ascii=False)}
            ],
            "isError": False,
        },
    )
