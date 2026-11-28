from app.core.errors import ModuleNotImplemented
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate


async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Agent 3: hypotheses and investigation_complete, or justified follow-up requests."""
    raise ModuleNotImplemented("Hamdhan", "Fault Investigator agent")
