from app.core.errors import ModuleNotImplemented
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate


async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Agent 1: choose a fleet joint using observed metrics and justified priorities."""
    raise ModuleNotImplemented("Chathumini", "Fleet Selector agent")
