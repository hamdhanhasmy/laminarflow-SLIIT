"""Offline workflow tests with the real planner, investigator, and baseline."""

import asyncio
import json

import pytest

from app.core.contracts import (
    ActionCost,
    Budgets,
    Diagnosis,
    Evidence,
    Hypothesis,
    Recommendation,
    RiskEstimate,
    Selection,
    ToolResult,
    Usage,
)
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime
from app.core.tools import ROLE_TOOLS
from app.modules.investigation.checks import INITIAL_TOOLS
from app.modules.orchestration.runner import run_case

SELECTION = Selection(robot_id="R1", joint_id="J1", priority_score=0.7, rationale="Fixture joint")


def request_data(tool, reason="Inspect the simulated joint.", **parameters):
    return {
        "tool_name": tool,
        "robot_id": "R1",
        "joint_id": "J1",
        "reason": reason,
        "parameters": parameters,
    }


@pytest.fixture
def tools(monkeypatch):
    calls = []

    async def execute(request, context):
        calls.append(request.tool_name)
        signals = {
            "thermal_analysis": {"temperature_mean_c": 37.0},
            "vibration_analysis": {"vibration_rms_ms2": 0.13},
            "torque_analysis": {"torque_residual_mean_nm": 0.02},
            "sensor_quality_check": {"plausible": False, "quality_notes": ["temperature offset"]},
        }
        evidence = Evidence(
            tool_name=request.tool_name,
            robot_id=request.robot_id,
            joint_id=request.joint_id,
            metrics=signals.get(request.tool_name, {}),
            quality="good",
            summary=f"Fixture output for {request.tool_name}",
            source_window="t_s=0..59",
        )
        risk = None
        costs = []
        if request.tool_name == "forecast_risk":
            risk = RiskEstimate(
                horizon_s=request.parameters["horizon_s"],
                risk_band="medium",
                projected_degradation=None,
                lower_bound=None,
                upper_bound=None,
                method="fixture",
                assumptions=["Synthetic fixture"],
                evidence_ids=[context.state["evidence"][-1].id],
            )
        if request.tool_name == "compare_actions":
            assert context.state["risk"] is not None
            costs = [
                ActionCost(
                    action="inspect_now",
                    direct_cost=1,
                    downtime_cost=2,
                    expected_failure_loss=3,
                    total_expected_cost=6,
                    assumptions=["Synthetic fixture"],
                    feasible=True,
                ),
                ActionCost(
                    action="continue_monitoring",
                    direct_cost=1,
                    downtime_cost=0,
                    expected_failure_loss=4,
                    total_expected_cost=5,
                    assumptions=["Synthetic fixture"],
                    feasible=True,
                ),
            ]
        return ToolResult(evidence=evidence, risk=risk, action_costs=costs)

    monkeypatch.setattr("app.core.tools.execute", execute)
    return calls


@pytest.fixture
def companion_roles(monkeypatch):
    async def fleet(state, runtime):
        return {"selection": SELECTION}

    async def risk(state, runtime):
        result = await runtime.run_tool(
            request_dto("forecast_risk", horizon_s=600), state, role="risk"
        )
        return {"evidence": [result.evidence], "risk": result.risk}

    async def economics(state, runtime):
        result = await runtime.run_tool(request_dto("compare_actions"), state, role="economics")
        return {"evidence": [result.evidence], "action_costs": result.action_costs}

    async def decision(state, runtime):
        lead = max(state["hypotheses"], key=lambda item: item.confidence)
        return {
            "proposal": Recommendation(
                diagnosis=lead.cause,
                action="inspect_now",
                rationale="Review the contradictory temperature signal.",
                evidence_ids=lead.supporting_evidence_ids,
            )
        }

    for module, role in (
        ("fleet", fleet),
        ("risk", risk),
        ("economics", economics),
        ("decision", decision),
    ):
        monkeypatch.setattr(f"app.modules.{module}.agent.run", role)


def request_dto(tool, **parameters):
    from app.core.contracts import TestRequest

    return TestRequest.model_validate(request_data(tool, **parameters))


class ScriptedModel(ModelAdapter):
    def __init__(self, settings, script):
        super().__init__(settings)
        self.steps = iter(script)
        self.roles = []

    async def structured(self, role, instructions, input_json, output_model):
        self.ensure_ready()
        self.roles.append(role)
        expected, reply = next(self.steps)
        assert role == expected
        data = json.loads(input_json)
        assert {"scenario", "ground_truth", "config_snapshot"}.isdisjoint(data)
        return output_model.model_validate(reply(data)), Usage()


def initial_plan(data):
    assert set(data["allowed_tools"]) == set(INITIAL_TOOLS)
    return {"tests": [request_data(tool, data["allowed_tools"][tool]) for tool in INITIAL_TOOLS]}


def diagnosis(data, *, resolved=False, bad_id=False):
    by_tool = {item["tool_name"]: item["id"] for item in data["evidence"]}
    if resolved:
        prior = max(data["previous_hypotheses"], key=lambda item: item["confidence"])
        assert prior["cause"] == "bearing_wear"
        lead = Diagnosis.SENSOR
        supporting = by_tool["sensor_quality_check"]
    else:
        lead = Diagnosis.BEARING_WEAR
        supporting = by_tool["thermal_analysis"]
    hypotheses = [
        Hypothesis(
            cause=cause,
            confidence=0.7 if cause == lead else 0.2,
            explanation="Fixture comparison of alternative causes.",
            supporting_evidence_ids=[("fabricated" if bad_id else supporting)]
            if cause == lead
            else [],
            contradicting_evidence_ids=[by_tool["torque_analysis"]]
            if cause == lead and not resolved
            else [],
        ).model_dump(mode="json")
        for cause in Diagnosis
    ]
    return {
        "hypotheses": hypotheses,
        "investigation_complete": resolved,
        "reasoning": "Quality evidence explained the disagreement."
        if resolved
        else "Heat and torque disagree.",
        "requested_tests": (
            [request_data("sensor_quality_check", "Check whether temperature is reliable.")]
            if not resolved and "sensor_quality_check" in data["available_checks"]
            else []
        ),
    }


def followup_plan(data):
    assert set(data["allowed_tools"]) == {"sensor_quality_check"}
    return {"tests": data["requested_checks"]}


async def test_multi_followup_revises_hypotheses_and_reaches_all_roles(
    settings, state, tools, companion_roles
):
    model = ScriptedModel(
        settings,
        [
            ("planner", initial_plan),
            ("investigator", diagnosis),
            ("planner", followup_plan),
            ("investigator", lambda data: diagnosis(data, resolved=True)),
        ],
    )
    saved = []
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, saved.append, model)
    result = await run_case(state, runtime)

    assert not result["errors"]
    assert result["investigation_round"] == 2
    assert tools == [*INITIAL_TOOLS, "sensor_quality_check", "forecast_risk", "compare_actions"]
    assert result["recommendation"].diagnosis == Diagnosis.SENSOR
    assert result["safety"].allowed
    assert result["usage"].model_requests == 4
    assert result["usage"].tool_calls == len(tools)
    assert result["events"] == saved
    assert [item.seq for item in saved] == list(range(1, len(saved) + 1))
    assert {item.agent for item in saved if item.event_type == "agent_started"} == {
        "fleet",
        "planner",
        "investigator",
        "risk",
        "economics",
        "decision",
    }
    assert [item.summary for item in saved if item.event_type == "assessment"] == [
        "Heat and torque disagree.",
        "Quality evidence explained the disagreement.",
    ]


@pytest.mark.parametrize("fault", ["citation", "malformed", "followup_limit"])
async def test_multi_stops_with_evidence_on_invalid_or_unresolved_assessment(
    settings, state, tools, companion_roles, fault
):
    if fault == "followup_limit":
        state["budgets"] = Budgets(max_followup_rounds=0)

    def reply(data):
        if fault == "malformed":
            return {"investigation_complete": True}
        return diagnosis(data, bad_id=fault == "citation")

    model = ScriptedModel(settings, [("planner", initial_plan), ("investigator", reply)])
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)
    result = await run_case(state, runtime)

    assert len(result["evidence"]) == 3
    assert tools == list(INITIAL_TOOLS)
    assert result["recommendation"].action == "urgent_human_review"
    expected = {
        "citation": "invalid_evidence_reference",
        "malformed": "invalid_workflow_output",
        "followup_limit": "insufficient_evidence",
    }
    assert expected[fault] in {item.event_type for item in result["events"]}
    if fault == "followup_limit":
        assert len(result["hypotheses"]) == len(Diagnosis)


@pytest.mark.parametrize("slip", ["repeated_check", "no_check_named", "premature_complete"])
async def test_investigator_slips_are_normalized_and_the_planner_chooses(
    settings, state, tools, companion_roles, slip
):
    """Live models make recoverable slips; each is logged and handed to the planner."""

    def first(data):
        output = diagnosis(data)
        if slip == "repeated_check":
            output["requested_tests"] = [request_data("thermal_analysis")]
        elif slip == "no_check_named":
            output["requested_tests"] = []
        else:
            # Claims completion although two causes are tied, so readiness is not met.
            output["investigation_complete"] = True
            output["requested_tests"] = []
            for item in output["hypotheses"]:
                if item["cause"] == "lubrication_deterioration":
                    item["confidence"] = 0.7
        return output

    def choose(data):
        offered = {item["tool_name"] for item in data["requested_checks"]}
        assert offered == {"operating_context_check", "sensor_quality_check"}
        return {"tests": [request_data("sensor_quality_check", "Check the temperature sensor.")]}

    model = ScriptedModel(
        settings,
        [
            ("planner", initial_plan),
            ("investigator", first),
            ("planner", choose),
            ("investigator", lambda data: diagnosis(data, resolved=True)),
        ],
    )
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)
    result = await run_case(state, runtime)

    assert not result["errors"]
    assert "sensor_quality_check" in tools
    assert any(e.event_type == "assessment_normalized" for e in result["events"])
    assert result["recommendation"].diagnosis == Diagnosis.SENSOR


async def test_evidence_cited_on_both_sides_stops_counting_as_support(
    settings, state, tools, companion_roles
):
    def both_sides(data):
        output = diagnosis(data, resolved=False)
        lead = next(h for h in output["hypotheses"] if h["cause"] == "bearing_wear")
        lead["contradicting_evidence_ids"] = list(lead["supporting_evidence_ids"])
        return output

    model = ScriptedModel(
        settings,
        [("planner", initial_plan), ("investigator", both_sides)],
    )
    state["budgets"] = Budgets(max_followup_rounds=0)
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)
    result = await run_case(state, runtime)

    lead = next(h for h in result["hypotheses"] if h.cause == Diagnosis.BEARING_WEAR)
    assert lead.supporting_evidence_ids == []
    assert lead.contradicting_evidence_ids
    assert result["recommendation"].action == "urgent_human_review"


def single_initial(data):
    assert (
        set(data["tools"]) == ROLE_TOOLS["planner"] | ROLE_TOOLS["risk"] | ROLE_TOOLS["economics"]
    )
    assert data["selection"] is None
    return {"selection": SELECTION, "tests": [request_data(tool) for tool in INITIAL_TOOLS]}


@pytest.mark.parametrize(("mode", "high_risk"), [("stub", False), ("live", False), ("stub", True)])
async def test_single_uses_same_tools_and_external_policy(
    settings, state, tools, monkeypatch, mode, high_risk
):
    state["system"] = "single"
    state["llm_mode"] = mode
    state["budgets"] = Budgets(max_followup_rounds=0, max_tool_calls=5, max_llm_calls=3)
    if mode == "live":
        from pydantic import SecretStr

        settings = settings.model_copy(
            update={
                "llm_mode": "live",
                "llm_model": "fixture-model",
                "llm_api_key": SecretStr("fake"),
            }
        )

    if high_risk:
        from app.core.tools import execute

        async def high_risk_tool(request, context):
            result = await execute(request, context)
            if result.risk is not None:
                risk = result.risk.model_copy(update={"risk_band": "high"})
                return result.model_copy(update={"risk": risk})
            return result

        monkeypatch.setattr("app.core.tools.execute", high_risk_tool)

    def propose(data):
        assert data["risk"]["horizon_s"] == 600
        assert data["action_costs"][0]["total_expected_cost"] == 6
        evidence_id = next(
            item["id"] for item in data["evidence"] if item["tool_name"] == "torque_analysis"
        )
        return {
            "hypotheses": [
                Hypothesis(
                    cause=cause,
                    confidence=0.8 if cause == Diagnosis.HEALTHY else 0.1,
                    supporting_evidence_ids=[evidence_id] if cause == Diagnosis.HEALTHY else [],
                    explanation="Fixture comparison.",
                ).model_dump(mode="json")
                for cause in Diagnosis
            ],
            "proposal": Recommendation(
                diagnosis="healthy",
                action="continue_monitoring",
                rationale="The fixture torque is near expected.",
                evidence_ids=[evidence_id],
            ),
        }

    model = ScriptedModel(
        settings,
        [
            ("single", single_initial),
            (
                "single",
                lambda _: {
                    "tests": [
                        request_data("forecast_risk", horizon_s=600),
                        request_data("compare_actions"),
                    ]
                },
            ),
            ("single", propose),
        ],
    )
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)
    result = await run_case(state, runtime)

    assert not result["errors"]
    assert result["llm_mode"] == mode
    assert result["usage"].model == ("fixture-model" if mode == "live" else None)
    assert tools == [*INITIAL_TOOLS, "forecast_risk", "compare_actions"]
    assert model.roles == ["single"] * 3
    assert result["safety"].allowed is not high_risk
    assert result["proposal"].action == "continue_monitoring"
    assert result["recommendation"].action == (
        "urgent_human_review" if high_risk else "continue_monitoring"
    )
    assert sum(event.event_type == "safety_reviewed" for event in result["events"]) == 1


@pytest.mark.parametrize("stop", ["duplicate", "model_budget", "tool_budget"])
async def test_single_limits_preserve_accepted_evidence(settings, state, tools, stop):
    state["system"] = "single"
    state["budgets"] = Budgets(
        max_llm_calls=1 if stop == "model_budget" else 12,
        max_tool_calls=3 if stop == "tool_budget" else 12,
    )
    next_tool = "thermal_analysis" if stop == "duplicate" else "sensor_quality_check"
    repeat = ("single", lambda _: {"tests": [request_data(next_tool)]})
    # A repeated check gets one grace turn; a second repeat ends the case.
    script = [("single", single_initial), repeat] + ([repeat] if stop == "duplicate" else [])
    model = ScriptedModel(settings, script)
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)
    result = await run_case(state, runtime)

    assert tools == list(INITIAL_TOOLS)
    assert len(result["evidence"]) == 3
    requests = {"model_budget": 1, "tool_budget": 2, "duplicate": 3}
    assert result["usage"].model_requests == requests[stop]
    assert result["recommendation"].action == "urgent_human_review"
    expected = "duplicate_test" if stop == "duplicate" else "budget_exhausted"
    assert expected in {event.event_type for event in result["events"]}


@pytest.mark.parametrize("system", ["multi", "single"])
async def test_tool_timeout_retries_once_and_preserves_partial_batch(
    settings, state, companion_roles, monkeypatch, system
):
    state["system"] = system
    settings = settings.model_copy(update={"llm_timeout_seconds": 0.02})
    attempted = []

    async def execute(request, context):
        attempted.append(request.tool_name)
        if request.tool_name == "vibration_analysis":
            await asyncio.sleep(10)
        return ToolResult(
            evidence=Evidence(
                tool_name=request.tool_name,
                robot_id="R1",
                joint_id="J1",
                quality="good",
                summary="Accepted fixture result",
                source_window="t_s=0..59",
            )
        )

    monkeypatch.setattr("app.core.tools.execute", execute)
    first = ("single", single_initial) if system == "single" else ("planner", initial_plan)
    model = ScriptedModel(settings, [first])
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)

    result = await asyncio.wait_for(run_case(state, runtime), timeout=3)

    assert attempted == ["thermal_analysis", "vibration_analysis", "vibration_analysis"]
    assert [item.tool_name for item in result["evidence"]] == ["thermal_analysis"]
    assert result["usage"].tool_calls == 3
    assert result["recommendation"].action == "urgent_human_review"
    kinds = [event.event_type for event in result["events"]]
    assert kinds.count("request_retry") == 1
    assert "request_failed" in kinds


@pytest.mark.parametrize("cap", [1, 2])
async def test_model_retry_uses_case_budget(settings, state, tools, companion_roles, cap):
    state["budgets"] = Budgets(max_llm_calls=cap)

    def transient(_):
        raise TimeoutError("private provider diagnostics")

    model = ScriptedModel(settings, [("planner", transient), ("planner", initial_plan)])
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)
    result = await run_case(state, runtime)

    assert model.roles == ["planner"] * cap
    assert result["usage"].model_requests == cap
    assert tools == (list(INITIAL_TOOLS) if cap == 2 else [])
    assert result["recommendation"].action == "urgent_human_review"
    assert "private provider diagnostics" not in str(result["errors"])
    assert sum(event.event_type == "request_retry" for event in result["events"]) == cap - 1
    assert any(event.event_type == "budget_exhausted" for event in result["events"])


async def test_single_baseline_normalizes_live_model_slips(settings, state, tools):
    state["system"] = "single"

    def messy_first(data):
        tests = [request_data(tool) for tool in INITIAL_TOOLS]
        tests[0]["parameters"] = {"window": "last_30s"}
        return {
            "selection": SELECTION,
            "tests": tests,
            "proposal": {"diagnosis": "healthy", "action": "continue_monitoring", "rationale": "x"},
        }

    def repeat_and_extend(data):
        return {"tests": [request_data("thermal_analysis"), request_data("sensor_quality_check")]}

    def propose(data):
        ref = next(
            item["ref"] for item in data["evidence"] if item["tool_name"] == "torque_analysis"
        )
        return {
            "hypotheses": [
                {
                    "cause": cause,
                    "confidence": 0.8 if cause == "healthy" else 0.05,
                    "supporting_evidence_ids": [ref] if cause == "healthy" else [],
                    "explanation": "Fixture comparison.",
                }
                for cause in Diagnosis
            ],
            "proposal": {
                "diagnosis": "healthy",
                "action": "urgent_human_review",
                "rationale": "Fixture proposal citing a short ref.",
                "evidence_ids": [ref],
            },
        }

    model = ScriptedModel(
        settings, [("single", messy_first), ("single", repeat_and_extend), ("single", propose)]
    )
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)
    result = await run_case(state, runtime)

    assert not result["errors"]
    assert tools == [*INITIAL_TOOLS, "sensor_quality_check"]
    assert result["proposal"].evidence_ids[0] in {item.id for item in result["evidence"]}
    assert sum(e.event_type == "step_normalized" for e in result["events"]) == 2
