"""Numerical tools: frozen signatures, agreed metric names, and honest quality grading."""

import json
from types import SimpleNamespace

import pytest

from app.core.contracts import CreateRunRequest, SensorWindow, ToolResult
from app.core.contracts import TestRequest as ToolRequest
from app.core.errors import AppError
from app.core.tools import SENSOR_TOOLS
from app.modules.fleet import analysis
from app.modules.fleet.simulator import create_run, get_sensor_window
from evaluation.common import SENSOR_METRICS


def tool_context(run):
    reader = lambda r, j: get_sensor_window(run.summary.id, run.observations, r, j)  # noqa: E731
    return SimpleNamespace(sensor_reader=reader, state={})


async def call(tool, run, robot="R1", joint="J1", context=None):
    request = ToolRequest(tool_name=tool, robot_id=robot, joint_id=joint, reason="test")
    result = await getattr(analysis, tool)(request, context or tool_context(run))
    return ToolResult.model_validate(result).evidence


def target(scenario, seed=1):
    run = create_run(CreateRunRequest(scenario=scenario, seed=seed))
    loc = run.ground_truth["fault_location"]
    return run, loc["robot_id"], loc["joint_id"]


@pytest.mark.parametrize("tool", sorted(SENSOR_TOOLS))
async def test_tools_return_agreed_metrics_and_json_safe_evidence(tool):
    run = create_run(CreateRunRequest(scenario="healthy", seed=2))
    item = await call(tool, run)
    assert SENSOR_METRICS[tool] <= set(item.metrics)
    assert (item.tool_name, item.robot_id, item.joint_id) == (tool, "R1", "J1")
    assert item.quality == "good"
    assert item.source_window == "t_s=0..59"
    json.dumps(item.metrics, allow_nan=False)
    for label in ("bearing", "lubrication", "workload_change", "sensor_fault", "diagnosis"):
        assert label not in json.dumps(item.model_dump(mode="json"))


async def test_wear_shows_excess_torque_under_comparable_workload():
    run, robot, joint = target("bearing_wear")
    torque = await call("torque_analysis", run, robot, joint)
    vibration = await call("vibration_analysis", run, robot, joint)
    assert torque.metrics["comparable_workload"] is True
    assert torque.metrics["unexplained_excess_torque"] is True
    assert torque.metrics["torque_residual_late_nm"] > 0.3
    assert vibration.metrics["late_peak_frequency_hz"] > 25
    assert (
        vibration.metrics["vibration_rms_late_ms2"] > vibration.metrics["vibration_rms_early_ms2"]
    )


async def test_lubrication_friction_scales_with_speed():
    run, robot, joint = target("lubrication_deterioration")
    torque = await call("torque_analysis", run, robot, joint)
    thermal = await call("thermal_analysis", run, robot, joint)
    assert torque.metrics["residual_speed_correlation"] > 0.5
    assert thermal.metrics["temperature_rise_c"] > 3


async def test_workload_change_is_not_attributed_to_extra_torque():
    run, robot, joint = target("workload_change")
    torque = await call("torque_analysis", run, robot, joint)
    context = await call("operating_context_check", run, robot, joint)
    quality = await call("sensor_quality_check", run, robot, joint)
    assert context.metrics["operating_demand_changed"] is True
    assert context.metrics["payload_change_fraction"] > 0.15
    assert torque.metrics["comparable_workload"] is False
    assert torque.metrics["unexplained_excess_torque"] is False
    assert quality.metrics["plausible"] is True


@pytest.mark.parametrize("seed", range(5))
async def test_faulty_temperature_sensor_is_detected(seed):
    run, robot, joint = target("temperature_sensor_fault", seed)
    quality = await call("sensor_quality_check", run, robot, joint)
    thermal = await call("thermal_analysis", run, robot, joint)
    assert quality.metrics["plausible"] is False
    assert "temperature_c" in quality.metrics["implausible_channels"]
    assert thermal.quality == "suspect"


@pytest.mark.parametrize("seed", range(5))
async def test_healthy_joints_are_plausible(seed):
    run = create_run(CreateRunRequest(scenario="healthy", seed=seed))
    for joint in ("J1", "J2", "J3"):
        assert (await call("sensor_quality_check", run, "R2", joint)).metrics["plausible"] is True


def corrupted(run, **changes):
    raw = run.observations["windows"]["R1/J1"]
    window = SensorWindow.model_validate({**raw, **changes})
    return SimpleNamespace(sensor_reader=lambda r, j: window, state={})


async def test_missing_data_is_reported_and_graded():
    run = create_run(CreateRunRequest(scenario="healthy", seed=1))
    temps = run.observations["windows"]["R1/J1"]["temperature_c"]
    context = corrupted(run, temperature_c=[None] * 40 + temps[40:])
    thermal = await call("thermal_analysis", run, context=context)
    quality = await call("sensor_quality_check", run, context=context)
    assert thermal.quality == "missing"
    assert quality.metrics["missing_fraction_by_channel"]["temperature_c"] == pytest.approx(
        0.667, abs=0.01
    )
    assert any("missing" in note for note in quality.metrics["quality_notes"])


async def test_short_or_flat_data_is_flagged():
    run = create_run(CreateRunRequest(scenario="healthy", seed=1))
    raw = run.observations["windows"]["R1/J1"]
    context = corrupted(run, temperature_c=[36.0] * len(raw["t_s"]))
    quality = await call("sensor_quality_check", run, context=context)
    assert quality.metrics["plausible"] is False
    assert any("identical" in note for note in quality.metrics["quality_notes"])


async def test_unavailable_window_returns_missing_evidence():
    def missing(robot, joint):
        raise AppError("not_found", "Joint not found", 404)

    context = SimpleNamespace(sensor_reader=missing, state={})
    item = await call("vibration_analysis", None, context=context)
    assert item.quality == "missing"
    assert item.metrics == {"vibration_rms_ms2": None, "peak_frequency_hz": None}
