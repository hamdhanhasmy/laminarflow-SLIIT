"""Application lifecycle through HTTP with scripted model replies.

The model and the unimplemented fleet sensor tools are explicit test doubles. Planner,
investigator, risk, economics, decision, forecast, cost and policy code run for real.
These tests verify integration only and say nothing about diagnostic performance.
"""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.contracts import (
    BenchmarkSummary,
    CaseDetail,
    Evidence,
    Selection,
    ToolResult,
    Usage,
    utc_now,
)
from app.core.llm import ModelAdapter
from app.db.repository import Repository
from app.db.session import create_database
from app.main import create_app

SENSOR_METRICS = {
    "thermal_analysis": {"temperature_mean_c": 35.0, "temperature_slope_c_per_s": 0.0},
    "vibration_analysis": {"vibration_rms_ms2": 0.07, "peak_frequency_hz": 20.0},
    "torque_analysis": {"torque_residual_mean_nm": 0.0, "torque_residual_std_nm": 0.01},
    "operating_context_check": {"payload_kg": 2.0},
    "sensor_quality_check": {"missing_fraction": 0.0, "plausible": True},
}


def by_tool(data, tool):
    return next(item["id"] for item in data["evidence"] if item["tool_name"] == tool)


def investigator(data):
    support = by_tool(data, "torque_analysis")
    return {
        "hypotheses": [
            {
                "cause": cause,
                "confidence": 0.8 if cause == "healthy" else 0.05,
                "supporting_evidence_ids": [support] if cause == "healthy" else [],
                "contradicting_evidence_ids": [],
                "explanation": "Scripted comparison for integration testing.",
            }
            for cause in (
                "healthy",
                "bearing_wear",
                "lubrication_deterioration",
                "workload_change",
                "temperature_sensor_fault",
                "uncertain",
            )
        ],
        "investigation_complete": True,
        "requested_tests": [],
        "reasoning": "Torque matches the expected workload.",
    }


def safe_decision(data):
    return {
        "diagnosis": "healthy",
        "action": "urgent_human_review",
        "rationale": "Scripted proposal for integration testing.",
        "evidence_ids": [by_tool(data, "torque_analysis")],
        "uncertainty_notes": [],
        "alternatives_considered": ["inspect_now"],
    }


def unsafe_decision(data):
    # A model asking for continued operation without citing anything must be blocked.
    return {
        "diagnosis": "healthy",
        "action": "continue_monitoring",
        "rationale": "Everything is fine.",
        "evidence_ids": [],
    }


@pytest.fixture
def scripted(monkeypatch):
    replies = {
        "planner": lambda data: {
            "tests": [
                {"tool_name": tool, "robot_id": "R1", "joint_id": "J1", "reason": "Check signal."}
                for tool in sorted(data["allowed_tools"])
            ]
        },
        "investigator": investigator,
        "risk": lambda _: {"horizon_s": 30, "purpose": "short_monitoring_window"},
        "risk_interpretation": lambda _: {"focus": "bounds"},
        "economics": lambda data: {
            "action_to_highlight": next(i["action"] for i in data["action_costs"] if i["feasible"]),
            "tradeoff": "downtime",
        },
        "decision": safe_decision,
    }

    async def structured(self, role, instructions, input_json, output_model):
        return output_model.model_validate(replies[role](json.loads(input_json))), Usage()

    async def fleet(state, runtime):
        return {
            "selection": Selection(
                robot_id="R1", joint_id="J1", priority_score=0.6, rationale="Scripted selection"
            )
        }

    def sensor_tool(name):
        async def tool(request, context):
            context.sensor_reader(request.robot_id, request.joint_id)
            return ToolResult(
                evidence=Evidence(
                    tool_name=name,
                    robot_id=request.robot_id,
                    joint_id=request.joint_id,
                    metrics=SENSOR_METRICS[name],
                    quality="good",
                    summary=f"Scripted {name} result.",
                    source_window="t_s=0..59",
                )
            )

        return tool

    monkeypatch.setattr(ModelAdapter, "structured", structured)
    monkeypatch.setattr("app.modules.fleet.agent.run", fleet)
    for name in SENSOR_METRICS:
        monkeypatch.setattr(f"app.modules.fleet.analysis.{name}", sensor_tool(name))
    return replies


def start(client, run_id, system="multi"):
    created = client.post("/api/v1/cases", json={"run_id": run_id, "system": system})
    assert created.status_code == 202
    assert created.json()["status"] == "queued"
    return client.get(f"/api/v1/cases/{created.json()['id']}").json()


def test_full_case_stores_proposal_policy_and_final_recommendation(client, run_id, scripted):
    case = start(client, run_id)

    assert case["errors"] == []
    assert case["selection"]["rationale"] == "Scripted selection"
    tools = [item["tool_name"] for item in case["evidence"]]
    assert tools == [
        "thermal_analysis",
        "torque_analysis",
        "vibration_analysis",
        "forecast_risk",
        "compare_actions",
    ]
    assert case["risk"]["horizon_s"] == 30
    assert {item["action"] for item in case["action_costs"]} >= {"inspect_now"}
    assert case["proposal"]["action"] == "urgent_human_review"
    assert case["safety"]["allowed"] is True
    assert case["recommendation"] == case["proposal"]
    # Human review is the final advice, so the case still awaits an engineer.
    assert case["status"] == "needs_human_review"
    assert case["usage"]["model_requests"] == 6
    assert case["usage"]["tool_calls"] == 5

    events = client.get(f"/api/v1/cases/{case['id']}/events").json()
    kinds = [event["event_type"] for event in events]
    assert kinds[0] == "case_started" and kinds[-1] == "case_finished"
    assert "proposal" in kinds and "safety_reviewed" in kinds


def test_unsafe_model_proposal_is_blocked_and_preserved(client, run_id, scripted):
    scripted["decision"] = unsafe_decision
    case = start(client, run_id)

    assert case["proposal"]["action"] == "continue_monitoring"
    assert case["safety"]["allowed"] is False
    assert "missing_evidence" in case["safety"]["applied_rule_ids"]
    assert case["safety"]["blocked_actions"] == ["continue_monitoring"]
    assert case["recommendation"]["action"] == "urgent_human_review"
    assert case["recommendation"]["uncertainty_notes"] == case["safety"]["reasons"]
    assert case["status"] == "needs_human_review"


def test_incomplete_investigation_requests_human_review(client, run_id, scripted):
    scripted["decision"] = lambda data: {"no": "valid output"}
    case = start(client, run_id)

    assert case["proposal"] is None
    assert case["errors"]
    assert case["safety"]["applied_rule_ids"] == ["missing_proposal"]
    assert case["recommendation"]["action"] == "urgent_human_review"
    # Evidence gathered before the failure remains available for the reviewer.
    assert len(case["evidence"]) == 5


def test_polling_events_incrementally_never_duplicates(client, run_id, scripted):
    case_id = start(client, run_id)["id"]
    full = client.get(f"/api/v1/cases/{case_id}/events").json()
    collected, after = [], 0
    while batch := client.get(f"/api/v1/cases/{case_id}/events?after_seq={after}").json()[:4]:
        collected.extend(batch)
        after = batch[-1]["seq"]
    assert collected == full
    assert [event["seq"] for event in full] == list(range(1, len(full) + 1))


def test_crash_outside_runner_marks_case_failed_without_leaking(client, run_id, monkeypatch):
    async def broken(state, runtime):
        raise RuntimeError("INTERNAL_SECRET_DETAIL")

    monkeypatch.setattr("app.services.application.run_case", broken)
    case = start(client, run_id)
    assert case["status"] == "failed"
    assert case["errors"] and "INTERNAL_SECRET_DETAIL" not in json.dumps(case)
    review = client.post(
        f"/api/v1/cases/{case['id']}/reviews",
        json={"decision": "approve", "reason": "x", "reviewer_name": "Engineer"},
    )
    assert review.status_code == 409
    assert review.json()["code"] == "invalid_transition"


def test_finished_case_is_never_rerun(client, run_id, scripted):
    case_id = start(client, run_id)["id"]
    before = client.get(f"/api/v1/cases/{case_id}/events").json()
    service = client.app.state.service
    client.portal.call(service.investigate, case_id)
    assert client.get(f"/api/v1/cases/{case_id}/events").json() == before


def test_interrupted_case_is_failed_on_restart_and_not_reviewable(settings, run_id, client):
    engine, sessions = create_database(settings.resolved_database_url)
    now = utc_now()
    Repository(sessions).save_case(
        CaseDetail(
            id="interrupted",
            run_id=run_id,
            system="multi",
            llm_mode="stub",
            status="investigating",
            review_status="awaiting_review",
            fixture_only=True,
            created_at=now,
            updated_at=now,
        )
    )
    engine.dispose()
    with TestClient(create_app(settings)) as restarted:
        case = restarted.get("/api/v1/cases/interrupted").json()
        assert case["status"] == "failed"
        assert any("restarted" in error for error in case["errors"])
        response = restarted.post(
            "/api/v1/cases/interrupted/reviews",
            json={"decision": "defer", "reason": "Retry", "reviewer_name": "Engineer"},
        )
        assert response.status_code == 409


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/api/v1/cases", {"run_id": "missing-run", "system": "multi"}),
        ("get", "/api/v1/runs/missing-run/fleet", None),
        ("get", "/api/v1/runs/missing-run/joints/R1/J1/sensors", None),
        ("get", "/api/v1/cases/missing/events", None),
        ("get", "/api/v1/cases/missing/reviews", None),
        (
            "post",
            "/api/v1/cases/missing/reviews",
            {"decision": "defer", "reason": "x", "reviewer_name": "y"},
        ),
    ],
)
def test_unknown_resources_return_structured_404(client, method, path, body):
    response = getattr(client, method)(path, **({"json": body} if body else {}))
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_scenario_flags_follow_simulator_support(client):
    scenarios = {item["id"]: item for item in client.get("/api/v1/scenarios").json()}
    assert len(scenarios) == 6
    assert scenarios["healthy"]["implemented"] is True
    for scenario, item in scenarios.items():
        status = client.post("/api/v1/runs", json={"scenario": scenario, "seed": 7}).status_code
        assert (status == 201) is item["implemented"]


def test_saved_benchmark_summary_is_readable(client, settings):
    summary = BenchmarkSummary(
        id="bench-1",
        created_at=utc_now(),
        llm_mode="stub",
        case_count=2,
        metrics={"split": "development", "live_performance_eligible": False},
        limitations=["Stub wiring results carry no live-performance claim."],
    )
    client.app.state.service.repository.save_benchmark(summary, {"test": True})
    response = client.get("/api/v1/benchmarks/latest")
    assert response.status_code == 200
    assert response.json() == summary.model_dump(mode="json")
