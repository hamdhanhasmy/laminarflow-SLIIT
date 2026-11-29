"""Counted model and tool calls shared by both investigation paths."""

from collections.abc import Awaitable, Callable

from openai import APIConnectionError, APIStatusError
from pydantic import BaseModel

from app.core.contracts import TestRequest, ToolResult
from app.core.errors import AppError, BudgetExceeded
from app.core.runtime import AgentRuntime
from app.core.state import AgentState


def remaining_tools(state: AgentState, runtime: AgentRuntime) -> int:
    return max(0, state["budgets"].max_tool_calls - runtime.usage.tool_calls)


def remaining_models(state: AgentState, runtime: AgentRuntime) -> int:
    limit = min(state["budgets"].max_llm_calls, runtime.settings.max_llm_calls)
    return max(0, limit - runtime.usage.model_requests)


def is_transient(error: Exception) -> bool:
    return isinstance(error, (TimeoutError, ConnectionError, APIConnectionError)) or (
        isinstance(error, APIStatusError) and error.status_code in {408, 429, 500, 502, 503, 504}
    )


async def call_with_retry[T](
    runtime: AgentRuntime,
    role: str,
    resource: str,
    remaining: Callable[[], int],
    invoke: Callable[[], Awaitable[T]],
) -> T:
    """Retry one transient failure through the same counted runtime method."""
    if not remaining():
        raise BudgetExceeded(resource)
    try:
        return await invoke()
    except Exception as error:
        if not is_transient(error):
            raise
        if not remaining():
            raise BudgetExceeded(resource) from error
        runtime.emit(role, "request_retry", f"Retrying a transient {resource} failure once.")
    return await invoke()


async def ask[Output: BaseModel](
    state: AgentState,
    runtime: AgentRuntime,
    role: str,
    instructions: str,
    inputs: dict,
    output: type[Output],
) -> Output:
    response = await call_with_retry(
        runtime,
        role,
        "model-request",
        lambda: remaining_models(state, runtime),
        lambda: runtime.structured(role, instructions, inputs, output),
    )
    return output.model_validate(response)


async def execute_test(
    state: AgentState, runtime: AgentRuntime, role: str, request: TestRequest
) -> ToolResult:
    response = await call_with_retry(
        runtime,
        role,
        "tool-call",
        lambda: remaining_tools(state, runtime),
        lambda: runtime.run_tool(request, state, role=role),
    )
    result = ToolResult.model_validate(response)
    item = result.evidence
    if (item.tool_name, item.robot_id, item.joint_id) != (
        request.tool_name,
        request.robot_id,
        request.joint_id,
    ):
        raise AppError("invalid_tool_output", "Tool evidence does not match its request.", 422)
    if any(previous.id == item.id for previous in state["evidence"]):
        raise AppError("invalid_tool_output", "Tool returned an existing evidence ID.", 422)
    return result


def record_failure(runtime: AgentRuntime, role: str, error: Exception) -> str:
    """Expose safe diagnostics while preserving any previously accepted results."""
    if isinstance(error, AppError):
        code, message = error.code, error.message
    elif is_transient(error):
        code, message = "request_failed", "A transient request failure could not be resolved."
    elif isinstance(error, ValueError):
        code, message = "invalid_workflow_output", "A workflow output failed validation."
    else:
        code, message = "workflow_error", "Workflow execution failed. Review the module and retry."
    runtime.emit(role, code, message)
    return message
