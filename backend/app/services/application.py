import asyncio

from app.core.config import Settings
from app.core.contracts import (
    Budgets,
    CaseDetail,
    CaseSummary,
    CreateCaseRequest,
    CreateRunRequest,
    Scenario,
    ScenarioSummary,
    utc_now,
)
from app.core.runtime import AgentRuntime
from app.core.state import AgentState
from app.db.repository import Repository
from app.modules.fleet import simulator
from app.modules.orchestration.runner import run_case


class ApplicationService:
    def __init__(self, repository: Repository, settings: Settings):
        self.repository = repository
        self.settings = settings
        self.investigation_lock = asyncio.Lock()

    def scenarios(self) -> list[ScenarioSummary]:
        return [
            ScenarioSummary(
                id=scenario,
                display_name=scenario.value.replace("_", " ").title(),
                description=(
                    "Healthy wiring fixture only; not an implemented fault simulator."
                    if scenario == Scenario.HEALTHY
                    else "Assigned to Chathumini; not implemented."
                ),
                implemented=scenario == Scenario.HEALTHY,
            )
            for scenario in Scenario
        ]

    def create_run(self, request: CreateRunRequest):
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
        from app.core.contracts import new_id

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

    async def investigate(self, case_id: str) -> None:
        async with self.investigation_lock:
            case = self.repository.get_case(case_id)
            case.status, case.updated_at = "investigating", utc_now()
            self.repository.save_case(case)
            runtime = AgentRuntime(
                self.settings,
                case_id,
                sensor_reader=lambda robot, joint: self.sensors(case.run_id, robot, joint),
                on_event=self.repository.append_event,
            )
            runtime.emit(
                "system", "case_started", "Investigation started; sensor data is simulated."
            )
            state: AgentState = {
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
            state = await run_case(state, runtime)
            for field in (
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
            ):
                setattr(case, field, state[field])
            case.status = (
                "needs_human_review"
                if case.errors
                or not case.safety.allowed
                or case.recommendation.diagnosis == "uncertain"
                else "completed"
            )
            case.updated_at = utc_now()
            self.repository.save_case(case)
            runtime.emit("system", "case_finished", f"Investigation ended: {case.status}.")
