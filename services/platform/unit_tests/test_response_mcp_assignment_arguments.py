import pytest
from pydantic import ValidationError

from talos.modules.response_spaces.presentation import handler_mcp, tools_mcp


@pytest.mark.parametrize(
    "model,field",
    [
        (handler_mcp.HandlerReadArguments, "work_id"),
        (handler_mcp.CompleteArguments, "work_id"),
        (tools_mcp.ReadArguments, "batch_id"),
        (tools_mcp.DecisionArguments, "batch_id"),
        (tools_mcp.CompleteArguments, "batch_id"),
    ],
)
def test_assignment_id_is_required_in_schema_and_validation(model, field):
    schema = model.model_json_schema()
    assert field in schema["required"]
    with pytest.raises(ValidationError):
        model.model_validate({})


def test_handler_read_tool_schema_requires_work_id():
    for tool in (handler_mcp.TOOL, handler_mcp.COMPLETE_TOOL):
        assert "work_id" in tool["inputSchema"]["required"]


def test_triage_tools_schema_requires_batch_id():
    for tool in (tools_mcp.TOOL, tools_mcp.DECIDE_TOOL, tools_mcp.COMPLETE_TOOL):
        assert "batch_id" in tool["inputSchema"]["required"]
