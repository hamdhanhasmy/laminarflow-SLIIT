from typing import Literal

from app.core.contracts import DTO, Action, TestRequest
from app.core.errors import AppError
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate


class CostInterpretation(DTO):
    action_to_highlight: Action
    tradeoff: Literal["direct_cost", "downtime", "failure_loss", "uncertainty"]


async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Agent 5 highlights a feasible option and its cost trade-off."""
    selection = state["selection"]
    if selection is None:
        raise AppError("missing_selection", "Action comparison requires a selected joint.", 422)
    result = await runtime.run_tool(
        TestRequest(
            tool_name="compare_actions",
            robot_id=selection.robot_id,
            joint_id=selection.joint_id,
            reason="Compare direct cost, downtime and modeled failure loss.",
        ),
        state,
        role="economics",
    )
    feasible = {item.action: item for item in result.action_costs if item.feasible}
    if not feasible:
        raise AppError(
            "missing_costs", "No feasible numerical action comparison is available.", 422
        )
    interpretation = await runtime.structured(
        "economics",
        "Choose a feasible action worth highlighting and the main trade-off. Treat the table "
        "as simulation assumptions. Highlight uncertainty when only human review is feasible. "
        "Return only the categorical interpretation.",
        {"action_costs": [item.model_dump(mode="json") for item in result.action_costs]},
        CostInterpretation,
    )
    if interpretation.action_to_highlight not in feasible:
        raise AppError(
            "infeasible_interpretation", "Economics highlighted an infeasible action.", 422
        )
    lowest = min(feasible.values(), key=lambda item: item.total_expected_cost)
    tradeoff = "uncertainty" if len(feasible) == 1 else interpretation.tradeoff.replace("_", " ")
    evidence = result.evidence.model_copy(
        update={
            "summary": (
                f"{result.evidence.summary} Lowest modeled feasible total: {lowest.action.value} "
                f"({lowest.total_expected_cost:g} simulation units). Agent highlighted "
                f"{interpretation.action_to_highlight.value} for {tradeoff}."
            ),
            "metrics": {
                **result.evidence.metrics,
                "lowest_modeled_cost_action": lowest.action.value,
                "highlighted_action": interpretation.action_to_highlight.value,
                "highlighted_tradeoff": tradeoff,
            },
        }
    )
    runtime.emit("economics", "costs_interpreted", evidence.summary, [evidence.id])
    return {"action_costs": result.action_costs, "evidence": [evidence]}
