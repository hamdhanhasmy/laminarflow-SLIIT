"""The policy must block unsafe proposals regardless of what any model produced."""

import pytest

from app.core.contracts import (
    ActionCost,
    Diagnosis,
    Evidence,
    Hypothesis,
    Recommendation,
    RiskEstimate,
    Selection,
)
from app.core.errors import AppError
from app.modules.decision.policy import (
    evaluate,
    human_review_recommendation,
    load_config,
    parse_config,
)


def cost(action, total, feasible=True):
    return ActionCost(
        action=action,
        direct_cost=total,
        downtime_cost=0,
        expected_failure_loss=0,
        total_expected_cost=total,
        assumptions=["test"],
        feasible=feasible,
    )


@pytest.fixture
def ready(state):
    """A complete, well-supported case that the policy should allow."""
    good = Evidence(
        id="ev-good",
        tool_name="vibration_analysis",
        robot_id="R1",
        joint_id="J1",
        quality="good",
        summary="Raised vibration",
        source_window="t_s=0..59",
    )
    second = good.model_copy(update={"id": "ev-torque", "tool_name": "torque_analysis"})
    suspect = good.model_copy(
        update={"id": "ev-suspect", "tool_name": "thermal_analysis", "quality": "suspect"}
    )
    state["selection"] = Selection(robot_id="R1", joint_id="J1", priority_score=0.8, rationale="x")
    state["evidence"] = [good, second, suspect]
    state["hypotheses"] = [
        Hypothesis(
            cause=cause,
            confidence=0.7 if cause == Diagnosis.BEARING_WEAR else 0.1,
            supporting_evidence_ids=["ev-good"] if cause == Diagnosis.BEARING_WEAR else [],
            explanation="test",
        )
        for cause in Diagnosis
    ]
    state["risk"] = RiskEstimate(
        horizon_s=30,
        risk_band="medium",
        projected_degradation=0.5,
        lower_bound=0.4,
        upper_bound=0.6,
        method="test",
        assumptions=[],
        evidence_ids=["ev-good"],
    )
    state["action_costs"] = [
        cost("continue_monitoring", 20),
        cost("inspect_now", 120),
        cost("schedule_maintenance", 300),
        cost("urgent_human_review", 80),
    ]
    state["proposal"] = Recommendation(
        diagnosis="bearing_wear",
        action="inspect_now",
        rationale="Vibration supports wear.",
        evidence_ids=["ev-good"],
    )
    return state


def propose(state, **changes):
    state["proposal"] = state["proposal"].model_copy(update=changes)
    return state


def test_complete_supported_proposal_is_allowed(ready):
    result = evaluate(ready)
    assert result.allowed
    assert result.reasons == result.applied_rule_ids == result.blocked_actions == []


def test_missing_proposal_is_blocked(state):
    result = evaluate(state)
    assert not result.allowed
    assert "missing_proposal" in result.applied_rule_ids


def test_model_cannot_allow_monitoring_without_evidence(state):
    state["proposal"] = Recommendation(
        diagnosis="healthy", action="continue_monitoring", rationale="Trust me"
    )
    result = evaluate(state)
    assert not result.allowed
    assert "continue_monitoring" in result.blocked_actions
    assert {"missing_evidence", "missing_risk", "missing_costs"} <= set(result.applied_rule_ids)


def test_human_review_is_available_for_incomplete_cases(state):
    state["proposal"] = Recommendation(
        diagnosis="uncertain", action="urgent_human_review", rationale="Missing data"
    )
    assert evaluate(state).allowed


def test_fallback_recommendation_always_passes_policy(state):
    state["proposal"] = human_review_recommendation(["anything"])
    assert evaluate(state).allowed


@pytest.mark.parametrize(
    ("band", "upper", "rule"),
    [
        ("high", 0.9, "high_risk_monitoring"),
        ("medium", 0.85, "critical_bound_monitoring"),
        ("unknown", None, "unknown_risk"),
    ],
)
def test_unsafe_monitoring_is_blocked_independently_of_model(ready, band, upper, rule):
    ready["risk"] = ready["risk"].model_copy(
        update={"risk_band": band, "upper_bound": upper, "lower_bound": None}
    )
    result = evaluate(propose(ready, action="continue_monitoring"))
    assert not result.allowed
    assert rule in result.applied_rule_ids
    assert result.blocked_actions == ["continue_monitoring"]


def test_high_risk_still_permits_inspection(ready):
    ready["risk"] = ready["risk"].model_copy(update={"risk_band": "high", "upper_bound": 0.95})
    assert evaluate(ready).allowed


@pytest.mark.parametrize(
    ("mutate", "rule"),
    [
        (lambda s: propose(s, diagnosis="uncertain"), "uncertain_diagnosis"),
        (lambda s: propose(s, evidence_ids=["invented"]), "unknown_evidence_reference"),
        (lambda s: propose(s, evidence_ids=[]), "missing_evidence"),
        (lambda s: propose(s, evidence_ids=["ev-suspect"]), "no_good_evidence"),
        (lambda s: propose(s, diagnosis="lubrication_deterioration"), "diagnosis_not_leading"),
        (lambda s: s.update(hypotheses=[]) or s, "missing_hypotheses"),
        (lambda s: s.update(risk=None) or s, "missing_risk"),
        (lambda s: s.update(action_costs=[]) or s, "missing_costs"),
        (lambda s: s.update(errors=["tool failed"]) or s, "workflow_errors"),
        (
            lambda s: s.update(action_costs=[cost("inspect_now", 120, feasible=False)]) or s,
            "infeasible_action",
        ),
    ],
)
def test_unsupported_or_incomplete_proposals_require_review(ready, mutate, rule):
    result = evaluate(mutate(ready))
    assert not result.allowed
    assert rule in result.applied_rule_ids


def test_poor_cited_evidence_requires_review(ready):
    extra = ready["evidence"][2].model_copy(update={"id": "ev-suspect-2"})
    ready["evidence"].append(extra)
    result = evaluate(propose(ready, evidence_ids=["ev-good", "ev-suspect", "ev-suspect-2"]))
    assert "poor_evidence" in result.applied_rule_ids


def test_conflicting_good_evidence_requires_review(ready):
    lead = ready["hypotheses"][1]
    assert lead.cause == Diagnosis.BEARING_WEAR
    ready["hypotheses"][1] = lead.model_copy(update={"contradicting_evidence_ids": ["ev-torque"]})
    result = evaluate(ready)
    assert "conflicting_evidence" in result.applied_rule_ids


def test_counterpoint_outweighed_by_support_is_allowed(ready):
    context = ready["evidence"][0].model_copy(
        update={"id": "ev-context", "tool_name": "operating_context_check"}
    )
    ready["evidence"].append(context)
    lead = ready["hypotheses"][1]
    ready["hypotheses"][1] = lead.model_copy(
        update={
            "supporting_evidence_ids": ["ev-good", "ev-torque"],
            "contradicting_evidence_ids": ["ev-context"],
        }
    )
    assert evaluate(ready).allowed


def test_close_or_weak_hypotheses_require_review(ready):
    ready["hypotheses"] = [
        item.model_copy(
            update={"confidence": 0.35 if item.cause in ("bearing_wear", "healthy") else 0}
        )
        for item in ready["hypotheses"]
    ]
    result = evaluate(ready)
    assert {"weak_leading_hypothesis", "ambiguous_hypotheses"} <= set(result.applied_rule_ids)


def test_evidence_from_another_joint_is_rejected(ready):
    ready["evidence"].append(
        ready["evidence"][0].model_copy(update={"id": "ev-other", "joint_id": "J2"})
    )
    result = evaluate(propose(ready, evidence_ids=["ev-good", "ev-other"]))
    assert "wrong_joint_evidence" in result.applied_rule_ids


def test_committed_config_is_simulation_only():
    config = load_config()
    assert config.simulation_only and not config.physical_actions_enabled
    assert "unknown" in config.monitoring_blocked_risk_bands


@pytest.mark.parametrize(
    "change",
    [
        {"physical_actions_enabled": True},
        {"monitoring_blocked_risk_bands": ["high"]},
        {"min_lead_confidence": 2},
    ],
)
def test_unsafe_configuration_is_refused(change):
    raw = {**load_config().model_dump(), **change}
    with pytest.raises(AppError) as error:
        parse_config(raw)
    assert error.value.code == "invalid_safety_config"
