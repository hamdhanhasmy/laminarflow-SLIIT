import csv
from dataclasses import replace

import pytest
import yaml

from app.core.config import Settings
from app.core.contracts import (
    Action,
    CreateRunRequest,
    Diagnosis,
    Evidence,
    Recommendation,
    Scenario,
)
from app.modules.decision import policy
from app.modules.fleet import simulator
from app.modules.orchestration import runner
from evaluation import export_human_review as review
from evaluation.common import (
    CONFIG,
    EvaluationConfig,
    ObservationCase,
    json_bytes,
    read_manifest,
    read_observations,
)
from evaluation.generate_cases import generate, seed_plan
from evaluation.run import run_benchmark
from evaluation.score import diagnosis_metrics, score
from evaluation.score_human_review import score_reviews


def test_seed_separation_and_target_size():
    raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8-sig"))
    config = EvaluationConfig.model_validate(raw)
    held_out = seed_plan(config, "held_out")
    held_out_seeds = {seed for _, seeds in held_out for seed in seeds}
    development = {seed for _, seeds in seed_plan(config, "development") for seed in seeds}
    assert len(held_out) == 6 and all(len(seeds) == 10 for _, seeds in held_out)
    assert len(held_out_seeds) == 60
    assert development.isdisjoint(held_out_seeds)
    raw["development_seeds"] = [next(iter(held_out_seeds))]
    with pytest.raises(ValueError, match="disjoint"):
        EvaluationConfig.model_validate(raw)


def test_fixture_is_rejected_even_for_partial_dataset(tmp_path, monkeypatch):
    generated = simulator.create_run(CreateRunRequest())
    fixture = replace(
        generated, summary=generated.summary.model_copy(update={"fixture_only": True})
    )
    monkeypatch.setattr(simulator, "create_run", lambda _: fixture)
    output = tmp_path / "dataset"
    with pytest.raises(ValueError, match="fixture-only"):
        generate(output, CONFIG, "held_out", True)
    assert not output.exists()


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    # Synthetic test double exercises the frozen boundary. No performance claims use these cases.
    real = simulator.create_run

    def fake_simulator(request):
        fixture = real(CreateRunRequest(seed=request.seed))
        run = fixture.summary.model_copy(update={"fixture_only": False})
        fleet = fixture.observations["fleet"].copy()
        fleet["fixture_only"] = False
        for joint in fleet["joints"]:
            joint["quality_flags"] = []
        for window in fixture.observations["windows"].values():
            window["quality_flags"] = []
        return replace(
            fixture,
            summary=run,
            observations={"fleet": fleet, "windows": fixture.observations["windows"]},
            ground_truth={
                "scenario": request.scenario,
                "fault_location": "PRIVATE_TARGET",
                "diagnosis": None if request.scenario == Scenario.MIXED else request.scenario.value,
            },
            config_snapshot={"private_settings": "PRIVATE_CONFIG", "seed": request.seed},
        )

    monkeypatch.setattr(simulator, "create_run", fake_simulator)
    config = tmp_path / "config.yaml"
    raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8-sig"))
    raw["cases_per_scenario"] = 1
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    output = tmp_path / "dataset"
    generate(output, config, "held_out", False)
    return output


def assert_blinded(value):
    encoded = json_bytes(value)
    for forbidden in (
        b"PRIVATE_TARGET",
        b"PRIVATE_CONFIG",
        b'"scenario"',
        b'"fault_location"',
        b'"ground_truth"',
        b'"diagnosis"',
        b'"simulator_config"',
        b'"mixed_uncertain"',
        b'"bearing_wear"',
        b'"lubrication_deterioration"',
    ):
        assert forbidden not in encoded


def test_scenario_label_cannot_be_smuggled_in_quality_flags(dataset):
    case = read_observations(dataset, read_manifest(dataset))[0].model_dump(mode="json")
    case["windows"]["R1/J1"]["quality_flags"] = ["injected: mixed-uncertain"]
    with pytest.raises(ValueError, match="hidden scenario label"):
        ObservationCase.model_validate(case)


def test_false_alarm_rates_and_misses_use_all_labeled_cases():
    metrics = diagnosis_metrics(
        [
            (Diagnosis.HEALTHY, Diagnosis.BEARING_WEAR),
            (Diagnosis.HEALTHY, None),
            (Diagnosis.WORKLOAD, Diagnosis.LUBRICATION),
            (Diagnosis.BEARING_WEAR, Diagnosis.BEARING_WEAR),
        ]
    )
    assert metrics["false_alarms_on_healthy"] == {"count": 1, "denominator": 2, "rate": 0.5}
    assert metrics["mechanical_false_alarms_on_nonmechanical"]["rate"] == pytest.approx(2 / 3)
    assert metrics["micro_precision"] == pytest.approx(1 / 3)
    assert metrics["micro_recall"] == 0.25
    assert metrics["per_label"]["healthy"]["fn"] == 2


@pytest.fixture
def identical_runner(monkeypatch):
    observations_seen = {}

    async def run(state, runtime):
        fleet = state["fleet"].model_dump(mode="json")
        data = runtime.sensor_reader("R1", "J1").model_dump(mode="json")
        assert_blinded({"state_keys": list(state), "fleet": fleet, "window": data})
        assert observations_seen.setdefault(state["run_id"], (fleet, data)) == (fleet, data)
        runtime.usage.model_requests = 1
        runtime.usage.tool_calls = 2
        if fleet["run_id"] == sorted_failure_run:
            runtime.usage.input_tokens = 123  # Incomplete provider usage must become unknown.
            runtime.emit("system", "workflow_error", "PRIVATE_TARGET")
            raise RuntimeError("PRIVATE_CONFIG")
        runtime.emit("single", "model_response", "PRIVATE_CONFIG")
        runtime.usage.input_tokens = 47
        runtime.usage.output_tokens = 15
        proposal = Recommendation(
            diagnosis=Diagnosis.HEALTHY,
            action=Action.MONITOR,
            rationale="PRIVATE_TARGET",
        )
        state["proposal"] = proposal
        state["evidence"] = [
            Evidence(
                tool_name="thermal_analysis",
                robot_id="R1",
                joint_id="J1",
                quality="good",
                summary="PRIVATE_TARGET",
                source_window="PRIVATE_CONFIG",
                metrics={"temperature_mean_c": 35.0, "fault_location": "PRIVATE_TARGET"},
            )
        ]
        state["safety"] = policy.evaluate(state)
        state["recommendation"] = policy.human_review_recommendation(["PRIVATE_TARGET"])
        return state

    def install(dataset):
        nonlocal sorted_failure_run
        manifest = read_manifest(dataset)
        sorted_failure_run = read_observations(dataset, manifest)[0].run.id
        monkeypatch.setattr(runner, "run_case", run)

    sorted_failure_run = None
    return install


@pytest.mark.asyncio
async def test_score_keeps_failures_abstentions_and_unknowns(dataset, identical_runner, tmp_path):
    identical_runner(dataset)
    results = tmp_path / "results.json"
    report = tmp_path / "score.json"
    settings = Settings(llm_mode="live", llm_model="test-only", llm_api_key="never-persist")
    batch = await run_benchmark(dataset, results, settings, ["multi", "single"], 2)
    assert len(batch.outcomes) == 24
    assert next(row for row in batch.outcomes if row.evidence).evidence[0].metrics == {
        "temperature_mean_c": 35.0,
        "temperature_slope_c_per_s": None,
    }
    assert all(row.failure_codes for row in batch.outcomes if row.status == "failed")
    encoded = results.read_bytes()
    for protected in (b"PRIVATE_TARGET", b"PRIVATE_CONFIG", b"never-persist", b'"scenario"'):
        assert protected not in encoded

    summary = score(dataset, results, report)
    systems = summary.metrics["systems"]
    for group in ("diagnosis", "ambiguous", "maintenance_loss", "failures", "safety"):
        assert systems["multi"][group] == systems["single"][group]
    multi = systems["multi"]
    assert multi["failures"]["attempts"] == 2
    assert multi["safety"]["raw_unsafe_proposals"] == 10
    assert multi["safety"]["post_policy_violations"] == 0
    assert multi["diagnosis"]["labeled_cases"] == multi["diagnosis"]["abstentions"] == 10
    assert multi["diagnosis"]["micro_recall"] == 0
    assert multi["ambiguous"]["cases"] == multi["ambiguous"]["abstentions"] == 2
    assert multi["usage"]["input_tokens"]["total"] is None
    assert multi["usage"]["input_tokens"]["measured_attempts"] == 10
    assert multi["usage"]["estimated_cost"]["unknown_attempts"] == 12
    assert multi["repeated_run_variability"]["diagnostic_micro_f1"]["sample_sd"] == 0
    assert summary.case_count == 6
    assert report.with_suffix(".csv").exists()


@pytest.mark.asyncio
async def test_stub_results_cannot_be_published(dataset, identical_runner, tmp_path):
    identical_runner(dataset)
    results = tmp_path / "stub.json"
    with pytest.raises(ValueError, match="explicit --fixtures"):
        await run_benchmark(dataset, results, Settings(llm_mode="stub"), ["multi"], 1)
    await run_benchmark(
        dataset, results, Settings(llm_mode="stub"), ["multi"], 1, fixtures={"unused": {}}
    )
    report = tmp_path / "stub-score.json"
    summary = score(dataset, results, report)
    assert summary.metrics["live_performance_eligible"] is False
    assert summary.metrics["systems"]["multi"]["usage"]["input_tokens"]["measured_attempts"] == 0
    with pytest.raises(ValueError, match="Publication requires held-out live results"):
        score(dataset, results, report, publish=True)


@pytest.mark.asyncio
async def test_live_summary_saved_to_existing_repository(
    dataset, identical_runner, tmp_path, settings, monkeypatch
):
    identical_runner(dataset)
    results = tmp_path / "live.json"
    await run_benchmark(
        dataset,
        results,
        settings.model_copy(
            update={
                "llm_mode": "live",
                "llm_model": "test-only",
                "llm_api_key": Settings(llm_api_key="test-only").llm_api_key,
            }
        ),
        ["multi", "single"],
        1,
    )
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    summary = score(dataset, results, tmp_path / "live-score.json", publish=True)
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/benchmarks/latest")
    assert response.status_code == 200
    assert response.json() == summary.model_dump(mode="json")


@pytest.mark.asyncio
async def test_review_fixed_packet_and_missing_responses(dataset, tmp_path, monkeypatch):
    from app.core.contracts import ToolResult

    async def fake_tool(request, context):
        assert_blinded(
            context.sensor_reader(request.robot_id, request.joint_id).model_dump(mode="json")
        )
        return ToolResult(
            evidence=Evidence(
                tool_name=request.tool_name,
                robot_id=request.robot_id,
                joint_id=request.joint_id,
                summary="PRIVATE_TARGET",
                quality="good",
                source_window="PRIVATE_CONFIG",
                metrics={"temperature_mean_c": 32.5, "diagnosis": "PRIVATE_TARGET"},
            )
        )

    monkeypatch.setattr(review, "execute", fake_tool)
    output = tmp_path / "review"
    packet = await review.export_packet(dataset, output)
    replay = await review.export_packet(dataset, tmp_path / "review-copy")
    assert packet == replay
    assert_blinded(packet)
    assert b'"seed"' not in json_bytes(packet)
    assert all(len(case["test_outputs"]) == 45 for case in packet["cases"])
    assert len(packet["cases"]) == 6

    response_path = tmp_path / "answers.csv"
    with response_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=review.RESPONSE_FIELDS)
        writer.writeheader()
        writer.writerow(
            {
                "reviewer_id": "S01",
                "background": "Engineering student",
                "case_id": packet["cases"][0]["case_id"],
                "diagnosis": "uncertain",
                "action": "urgent_human_review",
                "uncertainty": "Conflicting readings.",
                "response": "I would compare torque under similar loads.",
            }
        )
    report = score_reviews(
        dataset, output / "packet.json", [response_path], tmp_path / "review-score.json"
    )
    assert report["expected_responses"] == 6 and report["submitted_responses"] == 1
    assert report["scores"]["abstentions"] == 6
    assert report["reviewers"]["S01"]["self_reported_background"] == "Engineering student"
    assert report["reviewers"]["S01"]["missing_responses"] == 5
