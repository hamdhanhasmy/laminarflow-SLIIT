"""Connects HTTP routes to simulation, the frozen case runner, and persistence.

One backend process serializes investigations with an asyncio lock. Each repository call
is a short transaction, so no database transaction is open while a model is awaited.
"""

import asyncio
import logging

from app.core.config import Settings
from app.core.contracts import (
    Action,
    Budgets,
    CaseDetail,
    CaseSummary,
    CreateCaseRequest,
    CreateRunRequest,
    Diagnosis,
    RunSummary,
    Scenario,
    ScenarioSummary,
    new_id,
    utc_now,
)
from app.core.errors import AppError, ModuleNotImplemented
from app.core.runtime import AgentRuntime
from app.core.state import AgentState
from app.db.repository import Repository
from app.modules.fleet import simulator
from app.modules.orchestration.runner import run_case

logger = logging.getLogger(__name__)

SCENARIO_DESCRIPTIONS = {
    Scenario.HEALTHY: "All joints operate normally.",
    Scenario.BEARING_WEAR: "Progressive mechanical wear in one joint.",
    Scenario.LUBRICATION: "Rising friction and heat from degrading lubrication.",
    Scenario.WORKLOAD: "Higher payload or motion demand without a fault.",
    Scenario.SENSOR: "A temperature sensor reports implausible readings.",
    Scenario.MIXED: "Overlapping signals without one clear cause.",
}
CASE_FIELDS = (
    "selection",
    "evidence",
    "hypotheses",
    "risk",
    "action_costs",
    "proposal",
    "recommendation",
    "safety",
    "usage",
    "errors",
)


class ApplicationService:
    def __init__(self, repository: Repository, settings: Settings):
        self.repository = repository
        self.settings = settings
        self.investigation_lock = asyncio.Lock()
        self._scenarios: list[ScenarioSummary] | None = None

    def scenarios(self) -> list[ScenarioSummary]:
        """Report each scenario as implemented only if the simulator can generate it."""
        if self._scenarios is None:
            self._scenarios = [self._probe(scenario) for scenario in Scenario]
        return self._scenarios

    def _probe(self, scenario: Scenario) -> ScenarioSummary:
        description = SCENARIO_DESCRIPTIONS[scenario]
        try:
            generated = simulator.create_run(CreateRunRequest(scenario=scenario, seed=0))
        except ModuleNotImplemented:
            return ScenarioSummary(
                id=scenario,
                display_name=scenario.value.replace("_", " ").title(),
                description=f"{description} Simulator support is not implemented yet.",
                implemented=False,
            )
        if generated.summary.fixture_only:
            description = "Healthy wiring fixture only; excluded from benchmark claims."
        return ScenarioSummary(
            id=scenario,
            display_name=scenario.value.replace("_", " ").title(),
            description=description,
            implemented=True,
        )

    def create_run(self, request: CreateRunRequest) -> RunSummary:
        generated = simulator.create_run(request)
        self.repository.save_run(
            generated.summary,
            request.scenario.value,
            generated.observations,
            generated.ground_truth,
            generated.config_snapshot,
        )
        return generated.summary

    def fleet(self, run_id: str):
        return simulator.get_fleet(run_id, self.repository.get_observations(run_id))

    def sensors(self, run_id: str, robot_id: str, joint_id: str):
        return simulator.get_sensor_window(
            run_id, self.repository.get_observations(run_id), robot_id, joint_id
        )

    def create_case(self, request: CreateCaseRequest) -> CaseSummary:
        run = self.repository.get_run(request.run_id)
        now = utc_now()
        case = CaseDetail(
            id=new_id(),
            run_id=run.id,
            system=request.system,
            llm_mode=self.settings.llm_mode,
            status="queued",
            review_status="awaiting_review",
            fixture_only=run.fixture_only,
            created_at=now,
            updated_at=now,
        )
        self.repository.save_case(case)
        return CaseSummary.model_validate(case.model_dump(include=CaseSummary.model_fields.keys()))

    def initial_state(self, case: CaseDetail, runtime: AgentRuntime) -> AgentState:
        return {
            "case_id": case.id,
            "run_id": case.run_id,
            "system": case.system,
            "llm_mode": case.llm_mode,
            "fleet": self.fleet(case.run_id),
            "selection": None,
            "evidence": [],
            "hypotheses": [],
            "requested_tests": [],
            "investigation_complete": False,
            "risk": None,
            "action_costs": [],
            "proposal": None,
            "recommendation": None,
            "safety": None,
            "events": [],
            "investigation_round": 0,
            "budgets": Budgets(
                max_followup_rounds=self.settings.max_followup_rounds,
                max_tool_calls=self.settings.max_tool_calls,
                max_llm_calls=self.settings.max_llm_calls,
            ),
            "usage": runtime.usage,
            "errors": [],
        }

    async def investigate(self, case_id: str) -> None:
        """Background task: run the case once and persist its final state and events."""
        async with self.investigation_lock:
            case = self.repository.get_case(case_id)
            if case.status != "queued":
                # A restart or earlier attempt already finished this case; never rerun it.
                return
            case.status, case.updated_at = "investigating", utc_now()
            self.repository.save_case(case)
            runtime = AgentRuntime(
                self.settings,
                case_id,
                sensor_reader=lambda robot, joint: self.sensors(case.run_id, robot, joint),
                on_event=self.repository.append_event,
            )
            try:
                runtime.emit(
                    "system", "case_started", "Investigation started; sensor data is simulated."
                )
                state = await run_case(self.initial_state(case, runtime), runtime)
                for field in CASE_FIELDS:
                    setattr(case, field, state[field])
                case.status = self.final_status(case)
            except Exception as error:
                # The runner already converts workflow failures to human review. Reaching
                # here means setup or persistence failed, so the case must not stay running.
                logger.exception("Case %s failed outside the workflow runner", case_id)
                message = (
                    error.message
                    if isinstance(error, AppError)
                    else "The investigation could not be completed. Create a new case to retry."
                )
                case.status = "failed"
                case.errors = [*case.errors, message]
                case.usage = runtime.usage
            case.updated_at = utc_now()
            self.repository.save_case(case)
            try:
                runtime.emit("system", "case_finished", f"Investigation ended: {case.status}.")
            except Exception:
                logger.exception("Could not record the final event for case %s", case_id)

    @staticmethod
    def final_status(case: CaseDetail) -> str:
        recommendation = case.recommendation
        if (
            case.errors
            or case.safety is None
            or not case.safety.allowed
            or recommendation is None
            or recommendation.diagnosis == Diagnosis.UNCERTAIN
            or recommendation.action == Action.HUMAN_REVIEW
        ):
            return "needs_human_review"
        return "completed"
