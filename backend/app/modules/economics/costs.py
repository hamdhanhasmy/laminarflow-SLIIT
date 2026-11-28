from app.core.contracts import TestRequest, ToolResult
from app.core.errors import ModuleNotImplemented
from app.core.runtime import ToolContext


async def compare_actions(request: TestRequest, context: ToolContext) -> ToolResult:
    raise ModuleNotImplemented("Dilukshi", "compare_actions")
