from app.core.errors import ModuleNotImplemented
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate


async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Agent 2: return requested_tests, explaining missing evidence."""
    raise ModuleNotImplemented("Hamdhan", "Investigation Planner agent")
