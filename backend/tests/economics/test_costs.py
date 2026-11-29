import pytest

from app.core.config import Settings
from app.core.contracts import Action, Budgets, CreateRunRequest, Evidence, RiskEstimate, Selection
from app.core.contracts import TestRequest as Request
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime, ToolContext
from app.modules.economics import agent
from app.modules.economics.costs import calculate_costs, compare_actions, load_costs
from app.modules.fleet import simulator


def by_action(rows):
    return {row.action: row for row in rows}


def test_arithmetic_and_monotonic_loss_assumptions():
    config = load_costs()
    bands = ["low", "medium", "high", "unknown"]
    tables = {band: by_action(calculate_costs(config, band, 30)) for band in bands}
    estimate = tables["medium"][Action.INSPECT]
    assert estimate.direct_cost == 110
    assert estimate.downtime_cost == 90
    assert estimate.expected_failure_loss == 187.20
    assert estimate.total_expected_cost == 387.20
    assert "low=0.02, medium=0.12, high=0.45, unknown=1.0" in " ".join(estimate.assumptions)
    for action in Action:
        losses = [tables[band][action].expected_failure_loss for band in bands]
        assert losses == sorted(losses)
    assert not tables["high"][Action.MONITOR].feasible
    assert [row.action for row in tables["unknown"].values() if row.feasible] == [
        Action.HUMAN_REVIEW
    ]


@pytest.mark.asyncio
async def test_missing_or_different_joint_forecast_is_unknown():
    request = Request(tool_name="compare_actions", robot_id="R1", joint_id="J1", reason="Test.")
    evidence = Evidence(
        tool_name="forecast_risk",
        robot_id="R1",
        joint_id="J2",
        quality="good",
        summary="Estimate.",
        source_window="t_s=0..60",
    )
    risk = RiskEstimate(
        horizon_s=30,
        risk_band="low",
        projected_degradation=0.1,
        lower_bound=0.05,
        upper_bound=0.15,
        assumptions=[],
        method="Test",
        evidence_ids=[evidence.id],
    )
    for available in (None, risk):
        result = await compare_actions(
            request, ToolContext({"risk": available, "evidence": [evidence]}, lambda *_: None)
        )
        assert result.evidence.metrics["risk_band"] == "unknown"
        assert result.evidence.metrics["horizon_s"] is None
        assert [row.action for row in result.action_costs if row.feasible] == [Action.HUMAN_REVIEW]


@pytest.mark.asyncio
async def test_agent_preserves_costs_and_interprets_feasible_option():
    generated = simulator.create_run(CreateRunRequest())
    fleet = simulator.get_fleet(generated.summary.id, generated.observations)
    joint = fleet.joints[0]
    settings = Settings(llm_mode="stub")
    model = ModelAdapter(
        settings,
        fixtures={
            "economics": {"action_to_highlight": "urgent_human_review", "tradeoff": "uncertainty"},
        },
    )
    runtime = AgentRuntime(settings, "case", lambda *_: None, model=model)
    state = {
        "fleet": fleet,
        "budgets": Budgets(),
        "risk": None,
        "evidence": [],
        "selection": Selection(
            robot_id=joint.robot_id, joint_id=joint.joint_id, priority_score=0.5, rationale="Test."
        ),
    }
    result = await agent.run(state, runtime)
    assert result["action_costs"] == calculate_costs(load_costs(), "unknown", None)
    assert result["evidence"][0].metrics["highlighted_action"] == Action.HUMAN_REVIEW
    assert runtime.usage.tool_calls == runtime.usage.model_requests == 1
