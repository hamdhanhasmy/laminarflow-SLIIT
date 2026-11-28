"""Typed shared workflow state. Agents return patches, not replacement records."""

from typing import Annotated

from typing_extensions import TypedDict

from app.core.contracts import (
    ActionCost,
    AgentEvent,
    Budgets,
    Evidence,
    FleetSnapshot,
    Hypothesis,
    Mode,
    Recommendation,
    RiskEstimate,
    SafetyDecision,
    Selection,
    System,
    TestRequest,
    Usage,
)


def append_evidence(existing: list[Evidence], new: list[Evidence]) -> list[Evidence]:
    known = {item.id for item in existing}
    result = list(existing)
    for item in new:
        if item.id not in known:
            result.append(item)
            known.add(item.id)
    return result


def append_events(existing: list[AgentEvent], new: list[AgentEvent]) -> list[AgentEvent]:
    by_seq = {item.seq: item for item in existing}
    for item in new:
        if item.seq in by_seq and by_seq[item.seq] != item:
            raise ValueError("An event sequence cannot be overwritten")
        by_seq[item.seq] = item
    return sorted(by_seq.values(), key=lambda item: item.seq)


class AgentState(TypedDict):
    case_id: str
    run_id: str
    system: System
    llm_mode: Mode
    fleet: FleetSnapshot
    selection: Selection | None
    evidence: Annotated[list[Evidence], append_evidence]
    hypotheses: list[Hypothesis]
    requested_tests: list[TestRequest]
    investigation_complete: bool
    risk: RiskEstimate | None
    action_costs: list[ActionCost]
    proposal: Recommendation | None
    recommendation: Recommendation | None
    safety: SafetyDecision | None
    events: Annotated[list[AgentEvent], append_events]
    investigation_round: int
    budgets: Budgets
    usage: Usage
    errors: list[str]


class NodeUpdate(TypedDict, total=False):
    selection: Selection | None
    evidence: list[Evidence]
    hypotheses: list[Hypothesis]
    requested_tests: list[TestRequest]
    investigation_complete: bool
    risk: RiskEstimate | None
    action_costs: list[ActionCost]
    proposal: Recommendation | None
    recommendation: Recommendation | None
    safety: SafetyDecision | None
    events: list[AgentEvent]
    investigation_round: int
    errors: list[str]
