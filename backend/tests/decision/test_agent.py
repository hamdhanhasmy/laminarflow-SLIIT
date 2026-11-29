"""Agent 6 with explicit offline fixtures; these prove wiring, not model quality."""

import pytest

from app.core.contracts import (
    ActionCost,
    Diagnosis,
    Evidence,
    Hypothesis,
    RiskEstimate,
    Selection,
)
from app.core.errors import AppError, ModuleNotImplemented
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime
from app.modules.decision.agent import run


@pytest.fixture
def decided(state):
    state["selection"] = Selection(robot_id="R1", joint_id="J1", priority_score=0.8, rationale="x")
    state["evidence"] = [
        Evidence(
            id="ev-1",
            tool_name="vibration_analysis",
            robot_id="R1",
            joint_id="J1",
            quality="good",
            summary="Raised vibration",
            source_window="t_s=0..59",
        ),
        Evidence(
            id="ev-2",
            tool_name="thermal_analysis",
            robot_id="R1",
            joint_id="J1",
            quality="suspect",
            summary="Noisy temperature",
            source_window="t_s=0..59",
        ),
    ]
    state["hypotheses"] = [
        Hypothesis(
            cause=cause,
            confidence={"bearing_wear": 0.6, "lubrication_deterioration": 0.55}.get(cause, 0.1),
            supporting_evidence_ids=["ev-1"] if cause == "bearing_wear" else [],
            contradicting_evidence_ids=["ev-2"] if cause == "bearing_wear" else [],
            explanation="test",
        )
        for cause in Diagnosis
    ]
    state["risk"] = RiskEstimate(
        horizon_s=30,
        risk_band="unknown",
        projected_degradation=None,
        lower_bound=None,
        upper_bound=None,
        method="test",
        assumptions=[],
        evidence_ids=["ev-1"],
    )
    state["action_costs"] = [
        ActionCost(
            action="inspect_now",
            direct_cost=1,
            downtime_cost=1,
            expected_failure_loss=1,
            total_expected_cost=3,
            assumptions=[],
            feasible=True,
        )
    ]
    return state


def output(**changes):
    return {
        "diagnosis": "bearing_wear",
        "action": "inspect_now",
        "rationale": "Vibration supports wear; inspection is the cheapest feasible check.",
        "evidence_ids": ["ev-1", "ev-1"],
        "uncertainty_notes": ["Temperature is noisy."],
        "alternatives_considered": ["inspect_now", "schedule_maintenance", "schedule_maintenance"],
        **changes,
    }


def runtime_for(settings, state, fixture):
    model = ModelAdapter(settings, fixtures={"decision": fixture} if fixture else {})
    return AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)


async def test_proposal_cites_real_evidence_and_adds_state_facts(settings, decided):
    runtime = runtime_for(settings, decided, output())
    patch = await run(decided, runtime)
    proposal = patch["proposal"]
    assert set(patch) == {"proposal"}
    assert proposal.evidence_ids == ["ev-1"]
    assert proposal.alternatives_considered == ["schedule_maintenance"]
    notes = " ".join(proposal.uncertainty_notes)
    assert "Temperature is noisy." in notes
    assert "lubrication_deterioration ranks close" in notes
    assert "contradict bearing_wear" in notes
    assert "thermal_analysis" in notes
    assert "risk band is unknown" in notes
    assert runtime.usage.model_requests == 1
    assert [e.event_type for e in runtime.events][-1] == "proposal"


async def test_invented_evidence_reference_is_rejected(settings, decided):
    runtime = runtime_for(settings, decided, output(evidence_ids=["fabricated"]))
    with pytest.raises(AppError) as error:
        await run(decided, runtime)
    assert error.value.code == "invalid_evidence_reference"


async def test_malformed_model_output_is_rejected(settings, decided):
    runtime = runtime_for(settings, decided, {"action": "inspect_now"})
    with pytest.raises(ValueError):
        await run(decided, runtime)


async def test_missing_selection_is_rejected_before_model_call(settings, decided):
    decided["selection"] = None
    runtime = runtime_for(settings, decided, output())
    with pytest.raises(AppError):
        await run(decided, runtime)
    assert runtime.usage.model_requests == 0


async def test_stub_mode_requires_an_explicit_fixture(settings, decided):
    with pytest.raises(ModuleNotImplemented):
        await run(decided, runtime_for(settings, decided, None))
