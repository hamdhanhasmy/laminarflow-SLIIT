from typing import Literal

from app.core.contracts import DTO, TestRequest
from app.core.errors import AppError
from app.core.runtime import AgentRuntime
from app.core.state import AgentState, NodeUpdate
from app.modules.risk.forecast import HORIZONS_S


class HorizonChoice(DTO):
    horizon_s: Literal[15, 30, 60]
    purpose: Literal["near_term_check", "short_monitoring_window", "planning_window"]


class ForecastInterpretation(DTO):
    focus: Literal["trend", "bounds", "data_quality"]


async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate:
    """Agent 4 selects a simulation horizon and interprets the tool's estimate."""
    selection = state["selection"]
    if selection is None:
        raise AppError("missing_selection", "Risk forecasting requires a selected joint.", 422)
    related = [
        item.model_dump(mode="json")
        for item in state["evidence"]
        if (item.robot_id, item.joint_id) == (selection.robot_id, selection.joint_id)
    ]
    choice = await runtime.structured(
        "risk",
        "Choose a simulation horizon and its purpose. Prefer a shorter horizon for weak, "
        "conflicting or limited observations. Use a longer window only for supported planning. "
        "Use only the supplied horizons and qualitative purposes.",
        {"horizons_s": HORIZONS_S, "joint": selection.model_dump(mode="json"), "evidence": related},
        HorizonChoice,
    )
    reason = {
        "near_term_check": "Check for a near-term change in observed stress.",
        "short_monitoring_window": "Assess stress over a short monitoring window.",
        "planning_window": "Assess stress over a simulated planning window.",
    }[choice.purpose]
    result = await runtime.run_tool(
        TestRequest(
            tool_name="forecast_risk",
            robot_id=selection.robot_id,
            joint_id=selection.joint_id,
            parameters={"horizon_s": choice.horizon_s},
            reason=reason,
        ),
        state,
        role="risk",
    )
    risk = result.risk
    if risk is None:
        raise AppError("invalid_tool_output", "Forecast tool returned no risk estimate.", 422)
    interpretation = await runtime.structured(
        "risk_interpretation",
        "Choose the most important feature of the numerical forecast to highlight. Give "
        "data quality or bounds priority when uncertainty is material. Do not supply numbers "
        "or a failure date.",
        {"risk": risk.model_dump(mode="json"), "metrics": result.evidence.metrics},
        ForecastInterpretation,
    )
    focus = {
        "trend": "Review the projected change in sensor stress.",
        "bounds": "Use the sensitivity bounds when comparing actions.",
        "data_quality": "Resolve the highlighted data-quality limitations before relying on the trend.",
    }[interpretation.focus]
    if risk.risk_band == "unknown":
        focus = "The observations support an uncertain assessment."
    risk = risk.model_copy(
        update={"assumptions": [*risk.assumptions, f"Horizon purpose: {reason}"]}
    )
    evidence = result.evidence.model_copy(
        update={
            "summary": f"{result.evidence.summary} {reason} {focus}",
            "metrics": {
                **result.evidence.metrics,
                "horizon_purpose": choice.purpose,
                "interpretation_focus": interpretation.focus
                if risk.risk_band != "unknown"
                else "data_quality",
            },
        }
    )
    runtime.emit("risk", "forecast_interpreted", evidence.summary, [evidence.id])
    return {"risk": risk, "evidence": [evidence]}
