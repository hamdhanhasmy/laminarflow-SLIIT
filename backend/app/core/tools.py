"""Frozen tool names and lazy entry points prevent cross-module import cycles."""

from importlib import import_module

from app.core.contracts import TestRequest, ToolResult
from app.core.runtime import ToolContext

SENSOR_TOOLS = {
    "thermal_analysis",
    "vibration_analysis",
    "torque_analysis",
    "operating_context_check",
    "sensor_quality_check",
}
ALL_TOOLS = SENSOR_TOOLS | {"forecast_risk", "compare_actions"}
ROLE_TOOLS = {
    "planner": SENSOR_TOOLS,
    "risk": {"forecast_risk"},
    "economics": {"compare_actions"},
    "single": ALL_TOOLS,
}
TOOL_PATHS = {
    **{name: ("app.modules.fleet.analysis", name) for name in SENSOR_TOOLS},
    "forecast_risk": ("app.modules.risk.forecast", "forecast_risk"),
    "compare_actions": ("app.modules.economics.costs", "compare_actions"),
}


async def execute(request: TestRequest, context: ToolContext) -> ToolResult:
    module, name = TOOL_PATHS[request.tool_name]
    return await getattr(import_module(module), name)(request, context)
