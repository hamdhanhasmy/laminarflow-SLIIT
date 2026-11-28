"""Common runner used by the application and future benchmark CLI."""

from time import perf_counter

from app.core.errors import AppError
from app.core.runtime import AgentRuntime
from app.core.state import AgentState
from app.modules.decision.policy import evaluate, human_review_recommendation
from app.modules.orchestration.baseline import run_single_case
from app.modules.orchestration.graph import build_graph, validate_update


async def run_case(state: AgentState, runtime: AgentRuntime) -> AgentState:
    started = perf_counter()
    try:
        runtime.model.ensure_ready()
        if state["system"] == "single":
            state = {**state, **validate_update(state, await run_single_case(state, runtime))}
        else:
            async for snapshot in build_graph(runtime).astream(
                state, config={"recursion_limit": 32}, stream_mode="values"
            ):
                state = snapshot
        if not state["investigation_complete"]:
            raise AppError("insufficient_evidence", "Investigation remains incomplete.", 409)
    except AppError as error:
        state = {**state, "errors": state["errors"] + [error.message]}
        runtime.emit("system", error.code, error.message)
    except Exception:
        # Raw provider errors can include credentials or prompts. Never put them in public records.
        message = "Workflow failed validation or execution. Review the module and retry a new case."
        state = {**state, "errors": state["errors"] + [message]}
        runtime.emit("system", "workflow_error", message)

    # This layer is outside every model, including the single-agent baseline.
    state["safety"] = evaluate(state)
    if state["errors"] or not state["safety"].allowed:
        state["recommendation"] = human_review_recommendation(
            state["errors"] + state["safety"].reasons
        )
    else:
        state["recommendation"] = state["proposal"]
    runtime.emit("policy", "safety_reviewed", "Applied deterministic recommendation constraints.")
    runtime.usage.latency_ms = (perf_counter() - started) * 1000
    state["usage"] = runtime.usage
    state["events"] = list(runtime.events)
    return state
