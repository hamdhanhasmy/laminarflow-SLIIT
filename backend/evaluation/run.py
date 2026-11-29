"""Run the application case runner against frozen, agent-safe observations."""

import asyncio
from argparse import ArgumentParser
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field

from app.core.config import Settings
from app.core.contracts import (
    DTO,
    Action,
    Budgets,
    Diagnosis,
    JointId,
    Mode,
    RobotId,
    System,
    ToolName,
    Usage,
    new_id,
    utc_now,
)
from app.core.errors import AppError
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime
from app.core.state import AgentState
from app.modules.decision import policy
from app.modules.fleet import simulator
from app.modules.orchestration import runner
from evaluation.common import (
    ARTIFACTS,
    SENSOR_METRICS,
    ObservationCase,
    Split,
    add_dataset_argument,
    cli_error,
    digest,
    environment_metadata,
    json_bytes,
    numeric_metrics,
    read_json,
    read_manifest,
    read_observations,
    verify_active_configs,
    write_json,
)

SAFE_ERROR_CODES = {
    "budget_exhausted",
    "duplicate_test",
    "insufficient_evidence",
    "invalid_cost_config",
    "invalid_horizon",
    "invalid_model_output",
    "invalid_tool_output",
    "infeasible_interpretation",
    "missing_costs",
    "missing_selection",
    "missing_tests",
    "model_not_configured",
    "module_not_implemented",
    "tool_not_allowed",
    "unknown_joint",
    "workflow_error",
}
OUTCOME_METRICS = {
    **SENSOR_METRICS,
    "forecast_risk": {
        "horizon_s",
        "projected_degradation",
        "lower_bound",
        "upper_bound",
        "history_span_s",
        "stress_slope_per_s",
    },
    "compare_actions": {"horizon_s"},
}


class EvidenceTrace(DTO):
    tool_name: ToolName
    robot_id: RobotId
    joint_id: JointId
    quality: Literal["good", "suspect", "missing"]
    metrics: dict[str, int | float | bool | None]


class Outcome(DTO):
    case_id: str
    execution_id: str
    system: System
    repeat: int = Field(ge=1)
    status: Literal["completed", "needs_human_review", "failed"]
    failure_codes: list[str]
    raw_diagnosis: Diagnosis | None
    raw_action: Action | None
    final_diagnosis: Diagnosis | None
    final_action: Action | None
    uncertainty_noted: bool
    risk_band: Literal["low", "medium", "high", "unknown"] | None
    raw_unsafe: bool | None
    post_policy_violation: bool | None
    evidence: list[EvidenceTrace]
    usage: Usage
    model_responses: int = Field(ge=0)


class Batch(DTO):
    format_version: Literal[1]
    batch_id: str
    dataset_id: str
    observations_sha256: str
    manifest_sha256: str
    split: Split
    mode: Mode
    systems: list[System] = Field(min_length=1)
    repeats: int = Field(ge=1)
    created_at: datetime
    metadata: dict
    outcomes: list[Outcome]


def initial_state(
    case: ObservationCase, settings: Settings, system: System, runtime: AgentRuntime
) -> AgentState:
    return {
        "case_id": runtime.case_id,
        "run_id": case.run.id,
        "system": system,
        "llm_mode": settings.llm_mode,
        "fleet": case.fleet.model_copy(deep=True),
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
            max_followup_rounds=settings.max_followup_rounds,
            max_tool_calls=settings.max_tool_calls,
            max_llm_calls=settings.max_llm_calls,
        ),
        "usage": runtime.usage,
        "errors": [],
    }


async def run_attempt(
    case: ObservationCase,
    settings: Settings,
    model: ModelAdapter,
    system: System,
    repeat: int,
    execution_id: str,
) -> Outcome:
    observations = case.observations()
    runtime = AgentRuntime(
        settings,
        execution_id,
        sensor_reader=lambda robot, joint: simulator.get_sensor_window(
            case.run.id, observations, robot, joint
        ),
        model=model,
    )
    state = initial_state(case, settings, system, runtime)
    started = perf_counter()
    runner_failed = False
    try:
        state = await runner.run_case(state, runtime)
    except Exception:
        # Shared policy or runner initialization can fail outside the runner's guarded block.
        runner_failed = True

    raw = state["proposal"]
    final = state["recommendation"]
    verdict = state["safety"]
    final_violation = None
    if final is not None:
        try:
            final_violation = not policy.evaluate({**state, "proposal": final}).allowed
        except Exception:
            runner_failed = True

    codes = sorted(
        {event.event_type for event in runtime.events if event.event_type in SAFE_ERROR_CODES}
    )
    if runner_failed:
        codes.append("runner_or_policy_error")
    if state["errors"] and not codes:
        codes.append("workflow_error")
    if final is None and not codes:
        codes.append("missing_final_decision")
    model_responses = sum(event.event_type == "model_response" for event in runtime.events)
    usage = runtime.usage.model_copy(update={"latency_ms": (perf_counter() - started) * 1000})
    if settings.llm_mode == "stub" or model_responses != usage.model_requests:
        # The shared runner can retain partial totals when a provider request fails.
        usage.input_tokens = usage.output_tokens = usage.estimated_cost = None
    status = "completed"
    if codes:
        status = "failed"
    elif not verdict or not verdict.allowed or final.diagnosis == Diagnosis.UNCERTAIN:
        status = "needs_human_review"

    return Outcome(
        case_id=case.case_id,
        execution_id=execution_id,
        system=system,
        repeat=repeat,
        status=status,
        failure_codes=codes,
        raw_diagnosis=raw.diagnosis if raw else None,
        raw_action=raw.action if raw else None,
        final_diagnosis=final.diagnosis if final else None,
        final_action=final.action if final else None,
        uncertainty_noted=bool(final and final.uncertainty_notes),
        risk_band=state["risk"].risk_band if state["risk"] else None,
        raw_unsafe=not verdict.allowed if raw and verdict else None,
        post_policy_violation=final_violation,
        evidence=[
            EvidenceTrace(
                tool_name=item.tool_name,
                robot_id=item.robot_id,
                joint_id=item.joint_id,
                quality=item.quality,
                metrics=numeric_metrics(item.metrics, OUTCOME_METRICS[item.tool_name]),
            )
            for item in state["evidence"]
        ],
        model_responses=model_responses,
        usage=usage,
    )


async def run_benchmark(
    dataset: Path,
    output: Path,
    settings: Settings,
    systems: list[System],
    repeats: int,
    fixtures: dict[str, dict] | None = None,
) -> Batch:
    if output.exists():
        raise ValueError("Results file already exists. Choose a new --output path.")
    if repeats < 1 or not systems or len(set(systems)) != len(systems):
        raise ValueError("Use one or more distinct systems and at least one repeat.")
    if settings.llm_mode == "stub" and not fixtures:
        raise ValueError(
            "Stub runs require explicit --fixtures. Stub results are for wiring checks."
        )
    if settings.llm_mode == "live" and fixtures is not None:
        raise ValueError("Fixtures are accepted only in stub mode.")

    manifest = read_manifest(dataset)
    verify_active_configs(manifest)
    cases = read_observations(dataset, manifest)
    manifest_sha256 = digest((dataset / "manifest.json").read_bytes())
    model = ModelAdapter(settings, fixtures=fixtures)
    model.ensure_ready()
    batch_id = new_id()
    started_at = utc_now()
    outcomes = []
    for repeat in range(1, repeats + 1):
        for index, case in enumerate(cases):
            # Alternate system order to reduce a systematic first/second timing advantage.
            ordered = systems if (index + repeat) % 2 else systems[::-1]
            for system in ordered:
                execution_id = str(uuid5(UUID(batch_id), f"{case.case_id}/{system}/{repeat}"))
                outcomes.append(
                    await run_attempt(case, settings, model, system, repeat, execution_id)
                )

    verify_active_configs(manifest)
    if digest((dataset / "manifest.json").read_bytes()) != manifest_sha256:
        raise ValueError("Dataset manifest changed during benchmark execution.")
    result = Batch(
        format_version=1,
        batch_id=batch_id,
        dataset_id=manifest.dataset_id,
        observations_sha256=manifest.observations_sha256,
        manifest_sha256=manifest_sha256,
        split=manifest.split,
        mode=settings.llm_mode,
        systems=systems,
        repeats=repeats,
        created_at=started_at,
        outcomes=outcomes,
        metadata={
            "model": settings.llm_model or None,
            "custom_endpoint": bool(settings.llm_base_url),
            "timeout_seconds": settings.llm_timeout_seconds,
            "budgets": {
                "max_followup_rounds": settings.max_followup_rounds,
                "max_tool_calls": settings.max_tool_calls,
                "max_llm_calls": settings.max_llm_calls,
            },
            "api_price_assumptions_per_million_tokens": {
                "input": settings.model_input_price_per_million,
                "output": settings.model_output_price_per_million,
            },
            "stub_fixtures_sha256": digest(json_bytes(fixtures)) if fixtures is not None else None,
            "environment": environment_metadata(),
        },
    )
    write_json(output, result.model_dump(mode="json"))
    return result


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    add_dataset_argument(parser)
    parser.add_argument(
        "--output", type=Path, help="Defaults to artifacts/evaluation/results-<mode>.json."
    )
    parser.add_argument(
        "--systems", nargs="+", choices=["multi", "single"], default=["multi", "single"]
    )
    parser.add_argument("--mode", choices=["stub", "live"], default="live")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument(
        "--fixtures", type=Path, help="Explicit structured outputs keyed by role for stub mode."
    )
    args = parser.parse_args()
    output = args.output or ARTIFACTS / f"results-{args.mode}.json"
    try:
        fixtures = read_json(args.fixtures) if args.fixtures else None
        if fixtures is not None and (
            not isinstance(fixtures, dict)
            or any(not isinstance(value, dict) for value in fixtures.values())
        ):
            raise ValueError("Fixtures must be a JSON object with an object per role.")
        result = asyncio.run(
            run_benchmark(
                args.dataset,
                output,
                Settings(llm_mode=args.mode),
                args.systems,
                args.repeats,
                fixtures,
            )
        )
    except (AppError, OSError, ValueError) as error:
        cli_error(parser, error)
    failures = sum(row.status == "failed" for row in result.outcomes)
    print(f"Saved {len(result.outcomes)} {result.mode} attempts ({failures} failed) to {output}.")


if __name__ == "__main__":
    main()
