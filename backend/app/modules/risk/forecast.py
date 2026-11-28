from app.core.contracts import TestRequest, ToolResult
from app.core.errors import ModuleNotImplemented
from app.core.runtime import ToolContext


async def forecast_risk(request: TestRequest, context: ToolContext) -> ToolResult:
    raise ModuleNotImplemented("Dilukshi", "forecast_risk")
