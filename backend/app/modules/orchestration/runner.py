"""Common runner used by the application and future benchmark CLI."""

from time import perf_counter

from app.core.contracts import Action, Budgets
from app.core.errors import AppError
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, append_events, append_evidence
from app.modules.decision.policy import evaluate, human_review_recommendation
from app.modules.orchestration.baseline import run_single_case
from app.modules.orchestration.execution import record_failure
from app.modules.orchestration.graph import build_graph, validate_update


async def run_case(state: AgentState, runtime: AgentRuntime) -> AgentState:
    """Run either system with the given case runtime and apply one external policy."""
    started = perf_counter()
    settings = runtime.settings
    budgets = state["budgets"]
    effective = Budgets(
        max_llm_calls=min(budgets.max_llm_calls, settings.max_llm_calls),
        max_tool_calls=min(budgets.max_tool_calls, settings.max_tool_calls),
        max_followup_rounds=min(budgets.max_followup_rounds, settings.max_followup_rounds),
    )
    state = {**state, "budgets": effective, "usage": runtime.usage}
    # The shared runtime counts model requests against its settings, including calls
    # made by other owners' agents. Narrow only the per-case runtime when needed.
    scoped_model_limit = effective.max_llm_calls != settings.max_llm_calls
    if scoped_model_limit:
        runtime.settings = settings.model_copy(update={"max_llm_calls": effective.max_llm_calls})
    try:
        if state["llm_mode"] != settings.llm_mode or state["case_id"] != runtime.case_id:
            raise AppError(
                "runtime_mismatch", "Case identity or model mode does not match its runtime.", 422
            )
        runtime.model.ensure_ready()
        runtime.emit(
            "system",
            "transition",
            f"Starting {state['system']} investigation in {state['llm_mode']} mode.",
        )
        if state["system"] == "single":
            patch = validate_update(state, await run_single_case(state, runtime))
            state = {
                **state,
                **patch,
                "evidence": append_evidence(state["evidence"], patch.get("evidence", [])),
            }
        else:
            async for snapshot in build_graph(runtime).astream(
                state, config={"recursion_limit": 32}, stream_mode="values"
            ):
                state = snapshot
        if not state["investigation_complete"] and not state["errors"]:
            raise AppError("insufficient_evidence", "Investigation remains incomplete.", 409)
    except Exception as error:
        message = record_failure(runtime, "system", error)
        state = {**state, "errors": state["errors"] + [message]}
        runtime.emit("system", "transition", "Investigation stopped; request human review.")
    finally:
        if scoped_model_limit:
            runtime.settings = settings

    # This layer is outside every model, including the single-agent baseline.
    state["safety"] = evaluate(state)
    if state["errors"] or state["proposal"] is None or not state["safety"].allowed:
        state["recommendation"] = human_review_recommendation(
            state["errors"] + state["safety"].reasons
        )
    else:
        state["recommendation"] = state["proposal"]
    runtime.emit(
        "policy",
        "safety_reviewed",
        "Policy routed the case to human review."
        if state["recommendation"].action == Action.HUMAN_REVIEW
        else "Policy accepted the recommendation.",
    )
    runtime.usage.latency_ms = (perf_counter() - started) * 1000
    state["usage"] = runtime.usage
    state["events"] = append_events(state["events"], runtime.events)
    return state
