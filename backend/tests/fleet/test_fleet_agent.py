"""Agent 1 with explicit offline fixtures; this proves wiring, not model quality."""

import pytest

from app.core.contracts import CreateRunRequest
from app.core.errors import AppError, ModuleNotImplemented
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime
from app.modules.fleet.agent import run, screen
from app.modules.fleet.simulator import create_run, get_fleet


def fleet_state(state, scenario, seed=1):
    generated = create_run(CreateRunRequest(scenario=scenario, seed=seed))
    state["run_id"] = generated.summary.id
    state["fleet"] = get_fleet(generated.summary.id, generated.observations)
    return state, generated.ground_truth


def runtime_for(settings, state, choice):
    model = ModelAdapter(settings, fixtures={"fleet": choice} if choice else {})
    return AgentRuntime(settings, state["case_id"], lambda *_: None, model=model)


@pytest.mark.parametrize(
    "scenario", ["bearing_wear", "lubrication_deterioration", "temperature_sensor_fault"]
)
def test_screen_ranks_the_deteriorating_joint_first(state, scenario):
    for seed in range(5):
        state, truth = fleet_state(state, scenario, seed)
        top = screen(state)[0]
        assert (top["robot_id"], top["joint_id"]) == tuple(truth["fault_location"].values())


def test_screen_shortlists_an_arm_with_changed_workload(state):
    for seed in range(5):
        state, truth = fleet_state(state, "workload_change", seed)
        shortlist = {f"{item['robot_id']}/{item['joint_id']}" for item in screen(state)[:3]}
        assert shortlist & set(truth["affected_joints"])


async def test_selection_uses_screen_score_and_supporting_metrics(settings, state):
    state, truth = fleet_state(state, "bearing_wear")
    top = screen(state)[0]
    choice = {
        "robot_id": top["robot_id"],
        "joint_id": top["joint_id"],
        "rationale": "Highest torque deviation.",
    }
    runtime = runtime_for(settings, state, choice)
    patch = await run(state, runtime)
    selection = patch["selection"]
    assert set(patch) == {"selection"}
    assert selection.priority_score == top["priority_score"]
    assert selection.rationale == "Highest torque deviation."
    assert (
        selection.supporting_metrics["torque_residual_mean_nm"]
        == top["metrics"]["torque_residual_mean_nm"]
    )
    assert selection.supporting_metrics["anomaly_score"] == top["anomaly_score"]
    assert runtime.usage.model_requests == 1
    assert runtime.events[-1].event_type == "selection"


async def test_model_cannot_choose_outside_the_shortlist(settings, state):
    state, _ = fleet_state(state, "bearing_wear")
    last = screen(state)[-1]
    choice = {"robot_id": last["robot_id"], "joint_id": last["joint_id"], "rationale": "Arbitrary."}
    with pytest.raises(AppError) as error:
        await run(state, runtime_for(settings, state, choice))
    assert error.value.code == "invalid_selection"


async def test_stub_mode_requires_an_explicit_fixture(settings, state):
    state, _ = fleet_state(state, "healthy")
    with pytest.raises(ModuleNotImplemented):
        await run(state, runtime_for(settings, state, None))


def test_missing_metrics_raise_screen_priority(state):
    state, _ = fleet_state(state, "healthy")
    joints = list(state["fleet"].joints)
    joints[4] = joints[4].model_copy(update={"temperature_mean_c": None})
    state["fleet"] = state["fleet"].model_copy(update={"joints": joints})
    ranked = screen(state)
    flagged = next(item for item in ranked if (item["robot_id"], item["joint_id"]) == ("R2", "J2"))
    assert flagged["deviation_z"]["temperature_mean_c"] is None
    assert flagged["anomaly_score"] >= 1.0
