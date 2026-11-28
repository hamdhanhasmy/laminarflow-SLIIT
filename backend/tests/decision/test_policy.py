from app.core.contracts import Recommendation
from app.modules.decision.policy import evaluate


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


def test_human_review_is_available_for_incomplete_cases(state):
    state["proposal"] = Recommendation(
        diagnosis="uncertain", action="urgent_human_review", rationale="Missing data"
    )
    assert evaluate(state).allowed
