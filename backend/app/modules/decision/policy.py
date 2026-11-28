"""Minimal foundation safeguards; Pubudini adds configured simulation constraints."""

from app.core.contracts import Action, Diagnosis, Recommendation, SafetyDecision
from app.core.state import AgentState


def evaluate(state: AgentState) -> SafetyDecision:
    proposal = state["proposal"]
    reasons, rules = [], []
    if proposal is None:
        reasons.append("No validated decision proposal is available.")
        rules.append("missing_proposal")
    elif proposal.action != Action.HUMAN_REVIEW:
        if not state["evidence"] or not proposal.evidence_ids:
            reasons.append("An actionable recommendation requires supporting evidence.")
            rules.append("missing_evidence")
        if not state["risk"] or state["risk"].risk_band == "unknown":
            reasons.append("Risk is unavailable or uncertain.")
            rules.append("unknown_risk")
        if not state["action_costs"]:
            reasons.append("No numerical action comparison is available.")
            rules.append("missing_costs")
        if proposal.diagnosis == Diagnosis.UNCERTAIN:
            reasons.append("Unresolved diagnosis requires human review.")
            rules.append("uncertain_diagnosis")
        if (
            state["risk"]
            and state["risk"].risk_band == "high"
            and proposal.action == Action.MONITOR
        ):
            reasons.append("High simulated risk blocks continued-operation advice.")
            rules.append("high_risk_monitoring")
    return SafetyDecision(
        allowed=not reasons,
        blocked_actions=[proposal.action] if proposal and reasons else [],
        reasons=reasons,
        applied_rule_ids=rules,
    )


def human_review_recommendation(reasons: list[str]) -> Recommendation:
    return Recommendation(
        diagnosis=Diagnosis.UNCERTAIN,
        action=Action.HUMAN_REVIEW,
        rationale="A maintenance engineer must review this incomplete investigation.",
        uncertainty_notes=reasons,
    )
