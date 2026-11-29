"""Validation and context for investigations over the registered numerical tools."""

from sys import float_info

from app.core.contracts import Evidence, Selection, TestRequest, ToolName
from app.core.errors import AppError, BudgetExceeded
from app.core.state import AgentState
from app.core.tools import ROLE_TOOLS, SENSOR_TOOLS

INITIAL_TOOLS: tuple[ToolName, ...] = (
    "thermal_analysis",
    "vibration_analysis",
    "torque_analysis",
)

TOOL_PURPOSES: dict[ToolName, str] = {
    "thermal_analysis": "Check temperature level and trend.",
    "vibration_analysis": "Check vibration magnitude and spectral features.",
    "torque_analysis": "Compare measured torque with workload-adjusted expected torque.",
    "operating_context_check": "Check payload and movement as alternative explanations.",
    "sensor_quality_check": "Check plausibility and missingness when signals disagree.",
    "forecast_risk": "Estimate risk from observed evidence. Requires positive horizon_s.",
    "compare_actions": "Compute maintenance costs from the case context and risk.",
}


def require_selection(state: AgentState) -> Selection:
    selection = state["selection"]
    if selection is None:
        raise AppError("missing_selection", "Select a fleet joint before investigating.", 422)
    return selection


def selected_evidence(state: AgentState) -> list[Evidence]:
    selection = require_selection(state)
    return [
        item
        for item in state["evidence"]
        if (item.robot_id, item.joint_id) == (selection.robot_id, selection.joint_id)
    ]


def unused_sensor_tools(state: AgentState) -> set[str]:
    return SENSOR_TOOLS - {item.tool_name for item in selected_evidence(state)}


def test_identity(request: TestRequest) -> tuple[str, int | float | None]:
    """Identify a validated request on the current selected window."""
    horizon = request.parameters.get("horizon_s")
    return (request.tool_name, horizon if type(horizon) in (int, float) else None)


def validate_requests(
    state: AgentState, requests: list[TestRequest], role: str, remaining: int
) -> None:
    """Validate one queue before it can submit any work."""
    evidence = selected_evidence(state)
    selection = require_selection(state)
    if not any(
        (joint.robot_id, joint.joint_id) == (selection.robot_id, selection.joint_id)
        for joint in state["fleet"].joints
    ):
        raise AppError("unknown_joint", "Selected joint is not in the observed fleet.", 422)
    if len(requests) > remaining:
        raise BudgetExceeded("tool-call")
    sensor_tools_used = {item.tool_name for item in evidence if item.tool_name in SENSOR_TOOLS}
    seen: set[tuple[str, int | float | None]] = set()
    for request in requests:
        if request.tool_name not in ROLE_TOOLS[role]:
            raise AppError("tool_not_allowed", "This role cannot request that tool.", 422)
        if (request.robot_id, request.joint_id) != (selection.robot_id, selection.joint_id):
            raise AppError("invalid_test_joint", "Test must target the selected joint.", 422)
        if not request.reason.strip():
            raise AppError("missing_test_reason", "Each test needs a specific reason.", 422)
        if request.tool_name == "forecast_risk":
            horizon = request.parameters.get("horizon_s")
            if (
                set(request.parameters) != {"horizon_s"}
                or type(horizon) not in (float, int)
                or not 0 < horizon <= float_info.max
            ):
                raise AppError("invalid_test_parameters", "Risk needs a positive horizon_s.", 422)
        elif request.parameters:
            raise AppError(
                "invalid_test_parameters",
                "This tool has no documented parameters or selectable window.",
                422,
            )
        key = test_identity(request)
        if key in seen or request.tool_name in sensor_tools_used:
            raise AppError(
                "duplicate_test", "Identical test for this window was already requested.", 422
            )
        seen.add(key)
