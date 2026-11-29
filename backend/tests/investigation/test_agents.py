import pytest

from app.core.contracts import Budgets, Selection, Usage
from app.core.errors import AppError
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime
from app.modules.investigation.planner import run


@pytest.mark.parametrize(
    ("test_overrides", "error_code"),
    [
        ({"joint_id": "J2"}, "invalid_test_joint"),
        ({"parameters": {"window": "unknown"}}, "invalid_test_parameters"),
        ({"tool_name": "compare_actions"}, "tool_not_allowed"),
        ({"reason": "  "}, "missing_test_reason"),
    ],
)
async def test_planner_rejects_invalid_requests(settings, state, test_overrides, error_code):
    state["selection"] = Selection(
        robot_id="R1", joint_id="J1", priority_score=0.5, rationale="Fixture joint"
    )
    state["budgets"] = Budgets(max_tool_calls=1)
    request = {
        "tool_name": "thermal_analysis",
        "robot_id": "R1",
        "joint_id": "J1",
        "reason": "Check reported temperature.",
        **test_overrides,
    }
    fixture = ModelAdapter(settings, fixtures={"planner": {"tests": [request]}})
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None, model=fixture)

    with pytest.raises(AppError) as error:
        await run(state, runtime)

    assert error.value.code == error_code
    assert runtime.usage.model_requests == 1
    assert runtime.usage.tool_calls == 0


async def test_planner_at_exhausted_tool_budget_skips_model(settings, state):
    state["selection"] = Selection(
        robot_id="R1", joint_id="J1", priority_score=0.5, rationale="Fixture joint"
    )
    state["budgets"] = Budgets(max_tool_calls=1)
    runtime = AgentRuntime(settings, state["case_id"], lambda *_: None)
    runtime.usage = Usage(tool_calls=1)

    with pytest.raises(AppError, match="tool-call budget"):
        await run(state, runtime)

    assert runtime.usage.model_requests == 0
