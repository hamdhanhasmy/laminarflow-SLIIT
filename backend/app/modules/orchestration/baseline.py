from app.core.errors import ModuleNotImplemented
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate


async def run_single_case(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Independent one-role baseline; runner applies the same policy and request budgets."""
    raise ModuleNotImplemented("Hamdhan", "Single-agent baseline")
