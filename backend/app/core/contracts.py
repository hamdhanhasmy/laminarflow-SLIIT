"""Version 1 public DTOs and agent outputs. This is the contract source of truth."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid4())


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Scenario(StrEnum):
    HEALTHY = "healthy"
    BEARING_WEAR = "bearing_wear"
    LUBRICATION = "lubrication_deterioration"
    WORKLOAD = "workload_change"
    SENSOR = "temperature_sensor_fault"
    MIXED = "mixed_uncertain"


class Diagnosis(StrEnum):
    HEALTHY = "healthy"
    BEARING_WEAR = "bearing_wear"
    LUBRICATION = "lubrication_deterioration"
    WORKLOAD = "workload_change"
    SENSOR = "temperature_sensor_fault"
    UNCERTAIN = "uncertain"


class Action(StrEnum):
    MONITOR = "continue_monitoring"
    INSPECT = "inspect_now"
    MAINTENANCE = "schedule_maintenance"
    HUMAN_REVIEW = "urgent_human_review"


RobotId = Annotated[str, Field(pattern=r"^R[1-3]$")]
JointId = Annotated[str, Field(pattern=r"^J[1-3]$")]
System = Literal["multi", "single"]
Mode = Literal["stub", "live"]
CaseStatus = Literal["queued", "investigating", "completed", "needs_human_review", "failed"]
ReviewStatus = Literal["awaiting_review", "approved", "deferred", "rejected"]
ToolName = Literal[
    "thermal_analysis",
    "vibration_analysis",
    "torque_analysis",
    "operating_context_check",
    "sensor_quality_check",
    "forecast_risk",
    "compare_actions",
]


class ScenarioSummary(DTO):
    id: Scenario
    display_name: str
    description: str
    implemented: bool = False


class CreateRunRequest(DTO):
    scenario: Scenario = Scenario.HEALTHY
    seed: int = Field(default=42, ge=0, le=2**32 - 1)


class RunSummary(DTO):
    schema_version: Literal["1.0"] = "1.0"
    id: str
    seed: int
    status: Literal["ready"] = "ready"
    created_at: datetime
    fixture_only: bool


class JointSummary(DTO):
    robot_id: RobotId
    joint_id: JointId
    temperature_mean_c: float | None
    vibration_rms_ms2: float | None
    torque_residual_mean_nm: float | None
    payload_kg: float | None
    production_priority: float = Field(ge=0, le=1)
    quality_flags: list[str] = Field(default_factory=list)


class FleetSnapshot(DTO):
    run_id: str
    observed_at: datetime
    joints: list[JointSummary]
    fixture_only: bool


class SensorWindow(DTO):
    run_id: str
    robot_id: RobotId
    joint_id: JointId
    t_s: list[float]
    position_rad: list[float | None]
    velocity_rad_s: list[float | None]
    acceleration_rad_s2: list[float | None]
    payload_kg: list[float | None]
    expected_torque_nm: list[float | None]
    measured_torque_nm: list[float | None]
    motor_current_a: list[float | None]
    temperature_c: list[float | None]
    vibration_t_s: list[float]
    vibration_ms2: list[float | None]
    quality_flags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_series(self) -> "SensorWindow":
        fields = (
            "position_rad",
            "velocity_rad_s",
            "acceleration_rad_s2",
            "payload_kg",
            "expected_torque_nm",
            "measured_torque_nm",
            "motor_current_a",
            "temperature_c",
        )
        if any(len(getattr(self, field)) != len(self.t_s) for field in fields):
            raise ValueError("Main sensor arrays must match t_s length")
        if len(self.vibration_t_s) != len(self.vibration_ms2):
            raise ValueError("Vibration arrays must share a time base")
        for times in (self.t_s, self.vibration_t_s):
            if any(b <= a for a, b in zip(times, times[1:])):
                raise ValueError("Time bases must be strictly increasing")
        return self


class Selection(DTO):
    robot_id: RobotId
    joint_id: JointId
    priority_score: float = Field(ge=0, le=1)
    rationale: str
    supporting_metrics: dict[str, float | None] = Field(default_factory=dict)


class TestRequest(DTO):
    tool_name: ToolName
    robot_id: RobotId
    joint_id: JointId
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    reason: str = Field(min_length=1)


class Evidence(DTO):
    id: str = Field(default_factory=new_id)
    tool_name: ToolName
    robot_id: RobotId
    joint_id: JointId
    metrics: dict[str, JsonValue] = Field(default_factory=dict)
    quality: Literal["good", "suspect", "missing"]
    summary: str
    source_window: str


class Hypothesis(DTO):
    cause: Diagnosis
    confidence: float = Field(ge=0, le=1)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    explanation: str


class RiskEstimate(DTO):
    horizon_s: float = Field(gt=0)
    risk_band: Literal["low", "medium", "high", "unknown"]
    projected_degradation: float | None
    lower_bound: float | None
    upper_bound: float | None
    method: str
    assumptions: list[str]
    evidence_ids: list[str]

    @model_validator(mode="after")
    def ordered_bounds(self) -> "RiskEstimate":
        if self.lower_bound is not None and self.upper_bound is not None:
            if self.lower_bound > self.upper_bound:
                raise ValueError("lower_bound must not exceed upper_bound")
        return self


class ActionCost(DTO):
    action: Action
    direct_cost: float = Field(ge=0)
    downtime_cost: float = Field(ge=0)
    expected_failure_loss: float = Field(ge=0)
    total_expected_cost: float = Field(ge=0)
    assumptions: list[str]
    feasible: bool

    @model_validator(mode="after")
    def consistent_total(self) -> "ActionCost":
        total = self.direct_cost + self.downtime_cost + self.expected_failure_loss
        if abs(total - self.total_expected_cost) > 0.01:
            raise ValueError("Total must equal direct + downtime + failure loss")
        return self


class ToolResult(DTO):
    evidence: Evidence
    risk: RiskEstimate | None = None
    action_costs: list[ActionCost] = Field(default_factory=list)


class Recommendation(DTO):
    diagnosis: Diagnosis
    action: Action
    rationale: str
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainty_notes: list[str] = Field(default_factory=list)
    alternatives_considered: list[Action] = Field(default_factory=list)


class SafetyDecision(DTO):
    allowed: bool
    blocked_actions: list[Action]
    reasons: list[str]
    applied_rule_ids: list[str]


class AgentEvent(DTO):
    case_id: str
    seq: int = Field(ge=1)
    timestamp: datetime = Field(default_factory=utc_now)
    agent: str
    event_type: str
    summary: str
    evidence_ids: list[str] = Field(default_factory=list)
    payload: dict[str, JsonValue] = Field(default_factory=dict)


class Usage(DTO):
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost: float | None = None
    latency_ms: float = 0
    tool_calls: int = 0
    model_requests: int = 0


class Budgets(DTO):
    max_followup_rounds: int = Field(default=2, ge=0, le=2)
    max_tool_calls: int = Field(default=12, ge=1, le=12)
    max_llm_calls: int = Field(default=12, ge=1, le=12)


class CreateCaseRequest(DTO):
    run_id: str
    system: System = "multi"


class CaseSummary(DTO):
    schema_version: Literal["1.0"] = "1.0"
    id: str
    run_id: str
    system: System
    llm_mode: Mode
    status: CaseStatus
    review_status: ReviewStatus
    fixture_only: bool
    created_at: datetime
    updated_at: datetime


class CaseDetail(CaseSummary):
    selection: Selection | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    risk: RiskEstimate | None = None
    action_costs: list[ActionCost] = Field(default_factory=list)
    proposal: Recommendation | None = None
    recommendation: Recommendation | None = None
    safety: SafetyDecision | None = None
    usage: Usage = Field(default_factory=Usage)
    errors: list[str] = Field(default_factory=list)


class ReviewRequest(DTO):
    decision: Literal["approve", "defer", "reject"]
    reason: str = Field(min_length=1, max_length=2000)
    reviewer_name: str = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def no_blank_fields(self) -> "ReviewRequest":
        if not self.reason.strip() or not self.reviewer_name.strip():
            raise ValueError("Reviewer and reason must not be blank")
        return self


class Review(ReviewRequest):
    id: str
    case_id: str
    created_at: datetime


class BenchmarkSummary(DTO):
    id: str
    created_at: datetime
    llm_mode: Mode
    case_count: int = Field(ge=0)
    metrics: dict[str, JsonValue]
    limitations: list[str]


class ErrorResponse(DTO):
    code: str
    message: str
    details: list[dict[str, JsonValue]] = Field(default_factory=list)


class HealthResponse(DTO):
    status: Literal["ok"] = "ok"
    schema_version: Literal["1.0"] = "1.0"
    llm_mode: Mode
    foundation_only: bool = True
