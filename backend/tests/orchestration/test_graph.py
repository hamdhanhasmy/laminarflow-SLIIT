from importlib import import_module

import pytest

from app.core.contracts import (
    ActionCost,
    Budgets,
    Evidence,
    Hypothesis,
    Recommendation,
    RiskEstimate,
    Selection,
    ToolResult,
)
from app.core.contracts import TestRequest as ToolRequest
from app.core.runtime import AgentRuntime
from app.modules.orchestration.graph import validate_update
from app.modules.orchestration.runner import run_case


@pytest.fixture
def wired_roles(monkeypatch):
    """Deterministic wiring doubles, not claims about implemented diagnostic agents."""

    async def fleet(state, runtime):
        return {
            "selection": Selection(
                robot_id="R1", joint_id="J1", priority_score=0.5, rationale="Test fixture"
            )
        }

    async def planner(state, runtime):
        tool = "thermal_analysis" if not state["evidence"] else "sensor_quality_check"
        return {
            "requested_tests": [
                ToolRequest(
                    tool_name=tool, robot_id="R1", joint_id="J1", reason="Collect missing evidence"
                )
            ]
        }

    async def investigator(state, runtime):
        return {
            "investigation_complete": len(state["evidence"]) >= 2,
            "hypotheses": [
                Hypothesis(
                    cause="bearing_wear",
                    confidence=0.5,
                    supporting_evidence_ids=[state["evidence"][0].id],
                    explanation="Test fixture",
                )
            ],
        }

    async def risk(state, runtime):
        return {
            "risk": RiskEstimate(
                horizon_s=600,
                risk_band="medium",
                projected_degradation=0.5,
                lower_bound=0.2,
                upper_bound=0.8,
                method="test fixture",
                assumptions=["test only"],
                evidence_ids=[state["evidence"][0].id],
            )
        }

    async def economics(state, runtime):
        return {
            "action_costs": [
                ActionCost(
                    action="inspect_now",
                    direct_cost=1,
                    downtime_cost=2,
                    expected_failure_loss=3,
                    total_expected_cost=6,
                    assumptions=["test only"],
                    feasible=True,
                )
            ]
        }

    async def decision(state, runtime):
        return {
            "proposal": Recommendation(
                diagnosis="bearing_wear",
                action="inspect_now",
                rationale="Test fixture",
                evidence_ids=[state["evidence"][0].id],
            )
        }

    async def tool(request, context):
        return ToolResult(
            evidence=Evidence(
                tool_name=request.tool_name,
                robot_id=request.robot_id,
                joint_id=request.joint_id,
                quality="good",
                summary="Wiring fixture evidence",
                source_window="0:60s",
            )
        )

    nodes = {
        "fleet.agent": fleet,
        "investigation.planner": planner,
        "investigation.investigator": investigator,
        "risk.agent": risk,
        "economics.agent": economics,
        "decision.agent": decision,
    }
    for path, function in nodes.items():
        monkeypatch.setattr(import_module(f"app.modules.{path}"), "run", function)
    monkeypatch.setattr("app.core.tools.execute", tool)


async def test_real_graph_wiring_reinvestigates_and_finishes(settings, state, wired_roles):
    runtime = AgentRuntime(settings, state["case_id"], lambda r, j: None)
    result = await run_case(state, runtime)
    assert not result["errors"]
    assert result["investigation_round"] == 2
    assert len(result["evidence"]) == 2
    assert result["recommendation"].action == "inspect_now"
    roles = [event.agent for event in runtime.events if event.event_type == "agent_started"]
    assert roles == [
        "fleet",
        "planner",
        "investigator",
        "planner",
        "investigator",
        "risk",
        "economics",
        "decision",
    ]


async def test_followup_limit_preserves_collected_evidence(settings, state, wired_roles):
    state["budgets"] = Budgets(max_followup_rounds=0)
    runtime = AgentRuntime(settings, state["case_id"], lambda r, j: None)
    result = await run_case(state, runtime)
    assert len(result["evidence"]) == 1
    assert result["recommendation"].action == "urgent_human_review"
    assert any("Follow-up" in error for error in result["errors"])


async def test_tool_budget_terminates_loop(settings, state, wired_roles):
    state["budgets"] = Budgets(max_tool_calls=1)
    runtime = AgentRuntime(settings, state["case_id"], lambda r, j: None)
    result = await run_case(state, runtime)
    assert runtime.usage.tool_calls == 1
    assert result["recommendation"].action == "urgent_human_review"


def test_agent_cannot_cite_uncollected_evidence(state):
    with pytest.raises(ValueError, match="not been collected"):
        validate_update(
            state,
            {
                "proposal": Recommendation(
                    diagnosis="healthy",
                    action="continue_monitoring",
                    rationale="Unsupported",
                    evidence_ids=["made-up"],
                )
            },
        )


def test_agent_cannot_change_case_identity(state):
    with pytest.raises(ValueError, match="Unknown"):
        validate_update(state, {"case_id": "replacement"})
