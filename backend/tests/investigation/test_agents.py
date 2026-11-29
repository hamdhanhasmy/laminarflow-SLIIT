import pytest

from app.core.contracts import Budgets, Evidence, Selection, Usage
from app.core.contracts import TestRequest as ToolRequest
from app.core.errors import AppError
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime
from app.modules.investigation.planner import run

INVALID_ITEMS = [
    {"joint_id": "J2"},
    {"parameters": {"window": "unknown"}},
    {"tool_name": "compare_actions"},
    {"reason": "  "},
]


def planner_state(state, max_tool_calls=1):
    state["selection"] = Selection(
        robot_id="R1", joint_id="J1", priority_score=0.5, rationale="Fixture joint"
    )
    state["budgets"] = Budgets(max_tool_calls=max_tool_calls)
    return state


def item(**overrides):
    return {
        "tool_name": "thermal_analysis",
        "robot_id": "R1",
        "joint_id": "J1",
        "reason": "Check reported temperature.",
        **overrides,
    }


@pytest.mark.parametrize("overrides", INVALID_ITEMS)
async def test_initial_plan_drops_invalid_items_and_keeps_core_coverage(settings, state, overrides):
    state = planner_state(state)
    fixture = ModelAdapter(settings, fixtures={"planner": {"tests": [item(**overrides)]}})
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=fixture)

    patch = await run(state, runtime)

    [test] = patch["requested_tests"]
    assert (test.robot_id, test.joint_id, test.parameters) == ("R1", "J1", {})
    assert test.tool_name == "thermal_analysis"
    assert test.reason.strip()
    assert "plan_normalized" in [event.event_type for event in runtime.events]
    assert runtime.usage.model_requests == 1
    assert runtime.usage.tool_calls == 0


@pytest.mark.parametrize(
    "overrides", [overrides for overrides in INVALID_ITEMS if "parameters" not in overrides]
)
async def test_followup_plan_with_no_valid_item_is_rejected(settings, state, overrides):
    state = planner_state(state, max_tool_calls=12)
    state["investigation_round"] = 1
    state["evidence"] = [
        Evidence(
            tool_name=name,
            robot_id="R1",
            joint_id="J1",
            quality="good",
            summary="Earlier check",
            source_window="t_s=0..59",
        )
        for name in ("thermal_analysis", "vibration_analysis", "torque_analysis")
    ]
    state["requested_tests"] = [
        ToolRequest.model_validate(item(tool_name="sensor_quality_check", reason="Verify sensor."))
    ]
    bad = item(**{"tool_name": "sensor_quality_check", **overrides})
    fixture = ModelAdapter(settings, fixtures={"planner": {"tests": [bad]}})
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=fixture)

    with pytest.raises(AppError) as error:
        await run(state, runtime)

    assert error.value.code == "invalid_test_plan"
    assert runtime.usage.tool_calls == 0


async def test_planner_at_exhausted_tool_budget_skips_model(settings, state):
    state = planner_state(state)
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None)
    runtime.usage = Usage(tool_calls=1)

    with pytest.raises(AppError, match="tool-call budget"):
        await run(state, runtime)

    assert runtime.usage.model_requests == 0


def test_citations_resolve_refs_ids_and_unique_prefixes():
    from app.modules.investigation.checks import cite_view, resolve_citation

    evidence = [
        Evidence(
            id=identifier,
            tool_name="thermal_analysis",
            robot_id="R1",
            joint_id="J1",
            quality="good",
            summary="x",
            source_window="t_s=0..59",
        )
        for identifier in ("aaaa1111-0000", "aaaa2222-0000", "bbbb3333-0000")
    ]
    assert [item["ref"] for item in cite_view(evidence)] == ["E1", "E2", "E3"]
    assert resolve_citation("E2", evidence) == "aaaa2222-0000"
    assert resolve_citation(" e3 ", evidence) == "bbbb3333-0000"
    assert resolve_citation("aaaa1111-0000", evidence) == "aaaa1111-0000"
    assert resolve_citation("bbbb33", evidence) == "bbbb3333-0000"
    for invalid in ("aaaa", "aaaa1", "E9", "fabricated", "cccc3333"):
        assert resolve_citation(invalid, evidence) is None
