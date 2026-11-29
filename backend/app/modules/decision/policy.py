"""Deterministic simulation safety policy applied outside every model.

The policy never trusts a proposal: it re-checks citations, evidence quality, hypothesis
ranking, risk and costs from the case state. Urgent human review is always permitted
because it is the safe fallback; any other action must pass every configured rule.
"""

from functools import lru_cache
from typing import Literal

import yaml
from pydantic import Field, model_validator

from app.core.config import ROOT
from app.core.contracts import DTO, Action, Diagnosis, Recommendation, SafetyDecision
from app.core.errors import AppError
from app.core.state import AgentState

RiskBand = Literal["low", "medium", "high", "unknown"]
SAFETY_PATH = ROOT / "config" / "safety.yaml"


class SafetyConfig(DTO):
    schema_version: Literal["1.0"]
    simulation_only: Literal[True]
    physical_actions_enabled: Literal[False]
    monitoring_blocked_risk_bands: list[RiskBand]
    actionable_blocked_risk_bands: list[RiskBand]
    critical_upper_bound: float = Field(gt=0, le=1)
    require_evidence: bool
    require_risk: bool
    require_action_comparison: bool
    require_feasible_action: bool
    require_good_cited_evidence: bool
    max_poor_cited_fraction: float = Field(ge=0, le=1)
    max_contradiction_ratio: float = Field(ge=0, le=1)
    require_hypotheses: bool
    min_lead_confidence: float = Field(ge=0, le=1)
    min_confidence_margin: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def unknown_risk_never_permits_monitoring(self) -> "SafetyConfig":
        if "unknown" not in self.monitoring_blocked_risk_bands:
            raise ValueError("Unknown risk must block continued-monitoring advice.")
        return self


def parse_config(raw: object) -> SafetyConfig:
    try:
        return SafetyConfig.model_validate(raw)
    except ValueError as error:
        raise AppError(
            "invalid_safety_config", "Simulation safety policy configuration is invalid.", 500
        ) from error


@lru_cache(maxsize=1)
def load_config() -> SafetyConfig:
    try:
        raw = yaml.safe_load(SAFETY_PATH.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise AppError(
            "invalid_safety_config", "Simulation safety policy configuration is unreadable.", 500
        ) from error
    return parse_config(raw)


def evaluate(state: AgentState, config: SafetyConfig | None = None) -> SafetyDecision:
    """Judge the stored proposal using only case state and the configured thresholds."""
    config = config or load_config()
    proposal = state["proposal"]
    reasons: list[str] = []
    rules: list[str] = []

    def block(rule: str, reason: str) -> None:
        rules.append(rule)
        reasons.append(reason)

    if proposal is None:
        block("missing_proposal", "No validated decision proposal is available.")
        return SafetyDecision(
            allowed=False, blocked_actions=[], reasons=reasons, applied_rule_ids=rules
        )

    evidence = {item.id: item for item in state["evidence"]}
    unique_ids = list(dict.fromkeys(proposal.evidence_ids))
    cited = [evidence[eid] for eid in unique_ids if eid in evidence]
    if len(cited) != len(unique_ids):
        block("unknown_evidence_reference", "The proposal cites evidence that was not collected.")

    if proposal.action != Action.HUMAN_REVIEW:
        actionable_checks(state, proposal, cited, config, block)

    return SafetyDecision(
        allowed=not reasons,
        blocked_actions=[proposal.action] if reasons else [],
        reasons=reasons,
        applied_rule_ids=rules,
    )


def actionable_checks(state, proposal: Recommendation, cited, config: SafetyConfig, block) -> None:
    if state["errors"]:
        block("workflow_errors", "The investigation recorded errors; advice must be reviewed.")
    if proposal.diagnosis == Diagnosis.UNCERTAIN:
        block("uncertain_diagnosis", "Unresolved diagnosis requires human review.")

    # Evidence support and quality.
    if config.require_evidence and not cited:
        block("missing_evidence", "An actionable recommendation requires cited evidence.")
    selection = state["selection"]
    if cited and (
        selection is None
        or any(
            (item.robot_id, item.joint_id) != (selection.robot_id, selection.joint_id)
            for item in cited
        )
    ):
        block("wrong_joint_evidence", "Cited evidence must belong to the selected joint.")
    if cited:
        poor = sum(item.quality != "good" for item in cited)
        if config.require_good_cited_evidence and poor == len(cited):
            block("no_good_evidence", "No cited evidence has good quality.")
        elif poor / len(cited) > config.max_poor_cited_fraction:
            block("poor_evidence", "Too much cited evidence is suspect or missing.")

    # Hypothesis ranking and contradictions.
    ranked = sorted(state["hypotheses"], key=lambda item: item.confidence, reverse=True)
    if config.require_hypotheses and not ranked:
        block("missing_hypotheses", "No compared hypotheses support the diagnosis.")
    if ranked:
        lead = ranked[0]
        margin = lead.confidence - (ranked[1].confidence if len(ranked) > 1 else 0.0)
        if proposal.diagnosis != lead.cause:
            block("diagnosis_not_leading", "The proposed diagnosis is not the leading hypothesis.")
        if lead.confidence < config.min_lead_confidence:
            block("weak_leading_hypothesis", "The leading hypothesis is below the ranking floor.")
        if margin < config.min_confidence_margin:
            block("ambiguous_hypotheses", "Competing hypotheses are too close to separate.")
        matching = next((item for item in ranked if item.cause == proposal.diagnosis), None)
        if matching is not None:
            known = {item.id: item for item in state["evidence"]}

            def good(ids: list[str]) -> int:
                return sum(known[eid].quality == "good" for eid in set(ids) if eid in known)

            contradictions = good(matching.contradicting_evidence_ids)
            support = good(matching.supporting_evidence_ids)
            # Counterpoints are normal; block when support does not clearly outweigh them.
            if contradictions > config.max_contradiction_ratio * support:
                block(
                    "conflicting_evidence",
                    "Good evidence contradicting the diagnosis is not outweighed by support.",
                )

    # Forecast risk.
    risk = state["risk"]
    if risk is None:
        if config.require_risk:
            block("missing_risk", "Risk is unavailable; advice cannot imply safe operation.")
    else:
        if risk.risk_band in config.actionable_blocked_risk_bands:
            block("unknown_risk", f"Forecast risk band '{risk.risk_band}' requires review.")
        if (
            proposal.action == Action.MONITOR
            and risk.risk_band in config.monitoring_blocked_risk_bands
        ):
            block(
                "high_risk_monitoring",
                f"Simulated {risk.risk_band} risk blocks continued-operation advice.",
            )
        if (
            proposal.action == Action.MONITOR
            and risk.upper_bound is not None
            and risk.upper_bound >= config.critical_upper_bound
        ):
            block(
                "critical_bound_monitoring",
                "The forecast's upper bound reaches the critical simulated threshold.",
            )

    # Numerical action comparison.
    costs = state["action_costs"]
    if not costs:
        if config.require_action_comparison:
            block("missing_costs", "No numerical action comparison is available.")
    elif config.require_feasible_action and not any(
        item.action == proposal.action and item.feasible for item in costs
    ):
        block("infeasible_action", "The proposed action is not feasible in the cost comparison.")


def human_review_recommendation(reasons: list[str]) -> Recommendation:
    return Recommendation(
        diagnosis=Diagnosis.UNCERTAIN,
        action=Action.HUMAN_REVIEW,
        rationale="A maintenance engineer must review this incomplete investigation.",
        uncertainty_notes=reasons,
    )
