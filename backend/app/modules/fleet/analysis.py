"""Chathumini replaces these explicit stubs with numerical sensor tools."""

from app.core.contracts import TestRequest, ToolResult
from app.core.errors import ModuleNotImplemented
from app.core.runtime import ToolContext


async def thermal_analysis(request: TestRequest, context: ToolContext) -> ToolResult:
    raise ModuleNotImplemented("Chathumini", "thermal_analysis")


async def vibration_analysis(request: TestRequest, context: ToolContext) -> ToolResult:
    raise ModuleNotImplemented("Chathumini", "vibration_analysis")


async def torque_analysis(request: TestRequest, context: ToolContext) -> ToolResult:
    raise ModuleNotImplemented("Chathumini", "torque_analysis")


async def operating_context_check(request: TestRequest, context: ToolContext) -> ToolResult:
    raise ModuleNotImplemented("Chathumini", "operating_context_check")


async def sensor_quality_check(request: TestRequest, context: ToolContext) -> ToolResult:
    raise ModuleNotImplemented("Chathumini", "sensor_quality_check")
