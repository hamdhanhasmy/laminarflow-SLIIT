"""Full API cases on real simulated data with a rule-based stand-in for the model.

Simulator, fleet screen, numerical tools, graph, risk, economics, decision and policy all
run for real. Only model replies are replaced by fixed rules reading tool metrics. This
proves the integrated workflow and the follow-up loop; it says nothing about LLM quality.
"""

import json

import pytest

from app.core.contracts import Usage
from app.core.llm import ModelAdapter

OTHERS = 0.05


def find(evidence, tool):
    return next((item for item in evidence if item["tool_name"] == tool), None)


def assess(data):
    evidence = data["evidence"]
    quality = find(evidence, "sensor_quality_check")
    torque = find(evidence, "torque_analysis")
    context = find(evidence, "operating_context_check")
    thermal = find(evidence, "thermal_analysis")
    available = data["available_checks"]
    request = None
    if quality and quality["metrics"]["plausible"] is False:
        lead, support = "temperature_sensor_fault", quality
    elif context and context["metrics"]["operating_demand_changed"]:
        lead, support = "workload_change", context
    elif (
        torque["metrics"]["comparable_workload"] is False and "operating_context_check" in available
    ):
        lead, support, request = "uncertain", torque, "operating_context_check"
    elif thermal["quality"] != "good" and "sensor_quality_check" in available:
        lead, support, request = "uncertain", torque, "sensor_quality_check"
    elif torque["metrics"]["unexplained_excess_torque"]:
        lubricated = (torque["metrics"]["residual_speed_correlation"] or 0) > 0.5
        lead, support = ("lubrication_deterioration" if lubricated else "bearing_wear"), torque
    else:
        lead, support = "healthy", torque
    hypotheses = [
        {
            "cause": cause,
            "confidence": 0.75 if cause == lead else OTHERS,
            "supporting_evidence_ids": [support["id"]] if cause == lead else [],
            "contradicting_evidence_ids": [],
            "explanation": "Rule-based test double.",
        }
        for cause in (
            "healthy",
            "bearing_wear",
            "lubrication_deterioration",
            "workload_change",
            "temperature_sensor_fault",
            "uncertain",
        )
    ]
    return {
        "hypotheses": hypotheses,
        "investigation_complete": request is None,
        "requested_tests": [
            {
                "tool_name": request,
                "robot_id": support["robot_id"],
                "joint_id": support["joint_id"],
                "reason": "Resolve the competing explanation.",
            }
        ]
        if request
        else [],
        "reasoning": f"Rule double favours {lead}.",
    }


ACTIONS = {
    "healthy": "continue_monitoring",
    "workload_change": "continue_monitoring",
    "temperature_sensor_fault": "inspect_now",
    "bearing_wear": "schedule_maintenance",
    "lubrication_deterioration": "schedule_maintenance",
}


def decide(data):
    lead = data["ranked_hypotheses"][0]
    return {
        "diagnosis": lead["cause"],
        "action": ACTIONS[lead["cause"]],
        "rationale": "Rule-based test double.",
        "evidence_ids": lead["supporting_evidence_ids"],
    }


@pytest.fixture
def rule_model(monkeypatch):
    replies = {
        "fleet": lambda d: {
            **{k: d["candidates"][0][k] for k in ("robot_id", "joint_id")},
            "rationale": "Top of the transparent screen.",
        },
        "planner": lambda d: {
            "tests": [
                {
                    "tool_name": tool,
                    "robot_id": d["selection"]["robot_id"],
                    "joint_id": d["selection"]["joint_id"],
                    "reason": "Collect evidence.",
                }
                for tool in sorted(d["allowed_tools"])
            ]
        },
        "investigator": assess,
        "risk": lambda _: {"horizon_s": 30, "purpose": "short_monitoring_window"},
        "risk_interpretation": lambda _: {"focus": "bounds"},
        "economics": lambda d: {
            "action_to_highlight": next(i["action"] for i in d["action_costs"] if i["feasible"]),
            "tradeoff": "downtime",
        },
        "decision": decide,
    }

    async def structured(self, role, instructions, input_json, output_model):
        return output_model.model_validate(replies[role](json.loads(input_json))), Usage()

    monkeypatch.setattr(ModelAdapter, "structured", structured)


def investigate(client, scenario, seed=1):
    run = client.post("/api/v1/runs", json={"scenario": scenario, "seed": seed}).json()
    created = client.post("/api/v1/cases", json={"run_id": run["id"], "system": "multi"}).json()
    case = client.get(f"/api/v1/cases/{created['id']}").json()
    events = client.get(f"/api/v1/cases/{created['id']}/events").json()
    return case, events


def tools_run(case):
    return [item["tool_name"] for item in case["evidence"]]


def test_wear_case_runs_end_to_end_on_real_data(client, rule_model):
    case, events = investigate(client, "bearing_wear")
    assert case["errors"] == []
    assert tools_run(case)[:3] == ["thermal_analysis", "torque_analysis", "vibration_analysis"]
    assert case["proposal"]["diagnosis"] == "bearing_wear"
    assert case["proposal"]["action"] == "schedule_maintenance"
    expected = case["proposal"] if case["safety"]["allowed"] else None
    if expected:
        assert case["recommendation"] == expected and case["status"] == "completed"
    else:
        assert case["recommendation"]["action"] == "urgent_human_review"
    assert events[-1]["event_type"] == "case_finished"


def test_workload_case_triggers_context_check_and_avoids_repair(client, rule_model):
    case, events = investigate(client, "workload_change")
    assert case["errors"] == []
    assert "operating_context_check" in tools_run(case)
    assessments = [e["summary"] for e in events if e["event_type"] == "assessment"]
    assert assessments == ["Rule double favours uncertain.", "Rule double favours workload_change."]
    assert case["proposal"]["diagnosis"] == "workload_change"
    assert case["recommendation"]["action"] in {"continue_monitoring", "urgent_human_review"}


def test_sensor_fault_case_is_not_mistaken_for_overheating(client, rule_model):
    case, _ = investigate(client, "temperature_sensor_fault")
    assert "sensor_quality_check" in tools_run(case)
    assert case["proposal"]["diagnosis"] == "temperature_sensor_fault"
    assert case["recommendation"]["action"] in {"inspect_now", "urgent_human_review"}
