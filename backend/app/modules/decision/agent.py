from app.core.errors import ModuleNotImplemented
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate


async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Agent 6: return proposal; the external policy creates the final recommendation."""
    raise ModuleNotImplemented("Pubudini", "Decision agent")
