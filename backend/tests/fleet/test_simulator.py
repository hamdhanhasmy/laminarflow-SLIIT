"""Simulator reproducibility, structure, and separation of private answers."""

import json

import numpy as np
import pytest

from app.core.contracts import CreateRunRequest, Scenario, SensorWindow
from app.modules.fleet.simulator import create_run, get_fleet, get_sensor_window, load_config
from evaluation.common import ObservationCase


def window(run, robot="R1", joint="J1") -> SensorWindow:
    return get_sensor_window(run.summary.id, run.observations, robot, joint)


@pytest.mark.parametrize("scenario", list(Scenario))
def test_runs_reproduce_from_seed_with_nine_valid_joints(scenario):
    first = create_run(CreateRunRequest(scenario=scenario, seed=7))
    second = create_run(CreateRunRequest(scenario=scenario, seed=7))
    other = create_run(CreateRunRequest(scenario=scenario, seed=8))
    fleet = get_fleet(first.summary.id, first.observations)
    assert len(fleet.joints) == 9 and len(first.observations["windows"]) == 9
    assert not first.summary.fixture_only and not fleet.fixture_only
    strip = lambda run: {k: {**w, "run_id": None} for k, w in run.observations["windows"].items()}  # noqa: E731
    assert strip(first) == strip(second)
    assert strip(first) != strip(other)
    assert first.ground_truth == second.ground_truth
    for key in first.observations["windows"]:
        robot, joint = key.split("/")
        SensorWindow.model_validate(first.observations["windows"][key])
        assert window(first, robot, joint).run_id == first.summary.id


def test_ground_truth_matches_the_evaluation_format():
    for scenario in Scenario:
        truth = create_run(CreateRunRequest(scenario=scenario, seed=3)).ground_truth
        assert truth["eligible_for_benchmark"] is True and truth["fixture_only"] is False
        assert truth["scenario"] == scenario.value
        if scenario == Scenario.MIXED:
            assert truth["diagnosis"] is None and truth["ambiguous"] is True
            assert len(truth["components"]) == 2
        else:
            assert truth["diagnosis"] == scenario.value and truth["ambiguous"] is False
        assert (truth["fault_location"] is None) == (scenario == Scenario.HEALTHY)


@pytest.mark.parametrize("scenario", list(Scenario))
def test_observations_never_reveal_scenario_or_answers(scenario):
    run = create_run(CreateRunRequest(scenario=scenario, seed=11))
    encoded = json.dumps(run.observations)
    for forbidden in ('"scenario"', '"diagnosis"', '"fault_location"', '"ground_truth"'):
        assert forbidden not in encoded
    for label in Scenario:
        if label != Scenario.HEALTHY:
            assert label.value not in encoded
    # The evaluator's own blinding validator must accept every generated run.
    ObservationCase(
        case_id="x",
        run=run.summary,
        fleet=get_fleet(run.summary.id, run.observations),
        windows=run.observations["windows"],
    )


def test_fault_locations_vary_across_seeds():
    locations = {
        tuple(
            create_run(CreateRunRequest(scenario="bearing_wear", seed=seed))
            .ground_truth["fault_location"]
            .values()
        )
        for seed in range(20)
    }
    assert len(locations) >= 5


def test_expected_torque_accounts_for_workload_change():
    for seed in range(5):
        run = create_run(CreateRunRequest(scenario="workload_change", seed=seed))
        loc = run.ground_truth["fault_location"]
        data = window(run, loc["robot_id"], loc["joint_id"])
        payload = np.array(data.payload_kg)
        assert payload[-15:].mean() > 1.5 * payload[:5].mean()
        measured = np.array(data.measured_torque_nm, dtype=float)
        expected = np.array(data.expected_torque_nm, dtype=float)
        residual = np.nanmean(np.abs(measured - expected))
        # Torque rises with load but the payload-aware model explains most of it.
        assert residual < 0.12
        assert len(run.ground_truth["affected_joints"]) == 3


def test_deterioration_effects_are_coherent():
    for seed in range(5):
        wear = create_run(CreateRunRequest(scenario="bearing_wear", seed=seed))
        loc = wear.ground_truth["fault_location"]
        joints = {
            (j.robot_id, j.joint_id): j
            for j in get_fleet(wear.summary.id, wear.observations).joints
        }
        target = joints[(loc["robot_id"], loc["joint_id"])]
        others = [j for key, j in joints.items() if key != (loc["robot_id"], loc["joint_id"])]
        assert target.torque_residual_mean_nm > 3 * max(j.torque_residual_mean_nm for j in others)
        assert target.vibration_rms_ms2 > max(j.vibration_rms_ms2 for j in others)


def test_sensor_fault_corrupts_temperature_only():
    run = create_run(CreateRunRequest(scenario="temperature_sensor_fault", seed=4))
    loc = run.ground_truth["fault_location"]
    data = window(run, loc["robot_id"], loc["joint_id"])
    temperature = np.array([np.nan if v is None else v for v in data.temperature_c])
    assert np.isnan(temperature).any()
    assert np.nanmax(np.abs(np.diff(temperature[~np.isnan(temperature)]))) > 20
    residual = np.nanmean(
        np.abs(np.array(data.measured_torque_nm, float) - np.array(data.expected_torque_nm, float))
    )
    assert residual < 0.06


def test_quality_flags_mark_heavily_missing_channels_without_labels():
    threshold = load_config().distractors["flag_missing_fraction"]
    for seed in range(15):
        run = create_run(CreateRunRequest(scenario="temperature_sensor_fault", seed=seed))
        for key, raw in run.observations["windows"].items():
            missing = sum(v is None for v in raw["temperature_c"]) / len(raw["temperature_c"])
            assert ("temperature_samples_missing" in raw["quality_flags"]) == (missing >= threshold)
