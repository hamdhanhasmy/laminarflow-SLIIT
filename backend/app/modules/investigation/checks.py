"""Validation and context for investigations over the registered numerical tools."""

from sys import float_info

from app.core.contracts import Evidence, Hypothesis, Selection, TestRequest, ToolName
from app.core.errors import AppError, BudgetExceeded
from app.core.state import AgentState
from app.core.tools import ROLE_TOOLS, SENSOR_TOOLS

INITIAL_TOOLS: tuple[ToolName, ...] = (
    "thermal_analysis",
    "vibration_analysis",
    "torque_analysis",
)

# What tool metrics measure physically. Descriptions only: no metric is mapped to a cause.
METRIC_GUIDE: dict[str, str] = {
    "torque_residual_*": "Measured minus payload-aware expected torque; unmodeled load or "
    "friction. Early/late values compare the first and last thirds of the window.",
    "residual_speed_correlation": "How strongly the residual grows with joint speed. Viscous "
    "(fluid) friction scales with speed; dry or contact friction stays roughly constant "
    "while moving.",
    "comparable_workload / unexplained_excess_torque": "Whether payload and speed stayed "
    "comparable, and whether excess torque remains once workload is comparable.",
    "peak_frequency_hz / late_peak_frequency_hz": "Dominant vibration frequency overall and "
    "in the latest bursts. Motor rotation and its harmonic sit below about 20 Hz here; a "
    "new component at higher frequency points to a mechanical contact defect.",
    "high_band_energy_fraction": "Share of vibration energy above 25 Hz.",
    "temperature_rise_c / temperature_slope_c_per_s": "Heating across the window; resistive "
    "heating follows motor current, friction heating follows friction.",
    "operating_demand_changed / payload_change_fraction": "Whether the task itself got "
    "heavier or faster, which raises torque, current and heat without a fault.",
    "plausible / implausible_channels / quality_notes": "Whether a channel's readings are "
    "physically credible; implausible readings describe the sensor, not the joint.",
}

TOOL_PURPOSES: dict[ToolName, str] = {
    "thermal_analysis": "Check temperature level and trend.",
    "vibration_analysis": "Check vibration magnitude and spectral features.",
    "torque_analysis": "Compare measured torque with workload-adjusted expected torque.",
    "operating_context_check": "Check payload and movement as alternative explanations.",
    "sensor_quality_check": "Check plausibility and missingness when signals disagree.",
    "forecast_risk": "Estimate risk from observed evidence. Requires positive horizon_s.",
    "compare_actions": "Compute maintenance costs from the case context and risk.",
}


def require_selection(state: AgentState) -> Selection:
    selection = state["selection"]
    if selection is None:
        raise AppError("missing_selection", "Select a fleet joint before investigating.", 422)
    return selection


def selected_evidence(state: AgentState) -> list[Evidence]:
    selection = require_selection(state)
    return [
        item
        for item in state["evidence"]
        if (item.robot_id, item.joint_id) == (selection.robot_id, selection.joint_id)
    ]


def unused_sensor_tools(state: AgentState) -> set[str]:
    return SENSOR_TOOLS - {item.tool_name for item in selected_evidence(state)}


def test_identity(request: TestRequest) -> tuple[str, int | float | None]:
    """Identify a validated request on the current selected window."""
    horizon = request.parameters.get("horizon_s")
    return (request.tool_name, horizon if type(horizon) in (int, float) else None)


def validate_requests(
    state: AgentState, requests: list[TestRequest], role: str, remaining: int
) -> None:
    """Validate one queue before it can submit any work."""
    evidence = selected_evidence(state)
    selection = require_selection(state)
    if not any(
        (joint.robot_id, joint.joint_id) == (selection.robot_id, selection.joint_id)
        for joint in state["fleet"].joints
    ):
        raise AppError("unknown_joint", "Selected joint is not in the observed fleet.", 422)
    if len(requests) > remaining:
        raise BudgetExceeded("tool-call")
    sensor_tools_used = {item.tool_name for item in evidence if item.tool_name in SENSOR_TOOLS}
    seen: set[tuple[str, int | float | None]] = set()
    for request in requests:
        if request.tool_name not in ROLE_TOOLS[role]:
            raise AppError("tool_not_allowed", "This role cannot request that tool.", 422)
        if (request.robot_id, request.joint_id) != (selection.robot_id, selection.joint_id):
            raise AppError("invalid_test_joint", "Test must target the selected joint.", 422)
        if not request.reason.strip():
            raise AppError("missing_test_reason", "Each test needs a specific reason.", 422)
        if request.tool_name == "forecast_risk":
            horizon = request.parameters.get("horizon_s")
            if (
                set(request.parameters) != {"horizon_s"}
                or type(horizon) not in (float, int)
                or not 0 < horizon <= float_info.max
            ):
                raise AppError("invalid_test_parameters", "Risk needs a positive horizon_s.", 422)
        elif request.parameters:
            raise AppError(
                "invalid_test_parameters",
                "This tool has no documented parameters or selectable window.",
                422,
            )
        key = test_identity(request)
        if key in seen or request.tool_name in sensor_tools_used:
            raise AppError(
                "duplicate_test", "Identical test for this window was already requested.", 422
            )
        seen.add(key)


def evidence_refs(evidence: list[Evidence]) -> dict[str, str]:
    """Short citation handles (E1, E2, ...) so models need not copy long UUIDs."""
    return {f"E{index}": item.id for index, item in enumerate(evidence, start=1)}


def cite_view(evidence: list[Evidence]) -> list[dict]:
    refs = {item_id: ref for ref, item_id in evidence_refs(evidence).items()}
    return [{"ref": refs[item.id], **item.model_dump(mode="json")} for item in evidence]


def resolve_citation(citation: str, evidence: list[Evidence]) -> str | None:
    """Map a ref, full ID, or unique ID prefix (6+ chars) to a collected evidence ID."""
    refs = evidence_refs(evidence)
    text = citation.strip()
    if text.upper() in refs:
        return refs[text.upper()]
    ids = [item.id for item in evidence]
    if text in ids:
        return text
    matches = [item_id for item_id in ids if len(text) >= 6 and item_id.startswith(text)]
    return matches[0] if len(matches) == 1 else None


def resolve_ids(citations: list[str], evidence: list[Evidence]) -> list[str]:
    """Resolve citations to collected IDs; any unresolvable citation is an error."""
    resolved = [resolve_citation(citation, evidence) for citation in citations]
    if None in resolved:
        raise AppError("invalid_evidence_reference", "Output cites unavailable evidence IDs.", 422)
    return list(dict.fromkeys(item for item in resolved if item is not None))


def normalize_hypotheses(
    hypotheses: list[Hypothesis], evidence: list[Evidence]
) -> tuple[list[Hypothesis], list[str]]:
    """Resolve citations; evidence cited on both sides no longer counts as support."""
    normalized, notes = [], []
    for item in hypotheses:
        supporting = resolve_ids(item.supporting_evidence_ids, evidence)
        contradicting = resolve_ids(item.contradicting_evidence_ids, evidence)
        both = set(supporting) & set(contradicting)
        if both:
            supporting = [eid for eid in supporting if eid not in both]
            notes.append(f"{item.cause.value}: evidence cited on both sides kept as contra.")
        normalized.append(
            item.model_copy(
                update={
                    "supporting_evidence_ids": supporting,
                    "contradicting_evidence_ids": contradicting,
                }
            )
        )
    return normalized, notes
