from app.core.errors import ModuleNotImplemented
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate


async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Agent 4: choose an explicit horizon and interpret numerical forecast uncertainty."""
    raise ModuleNotImplemented("Dilukshi", "Risk Forecaster agent")
