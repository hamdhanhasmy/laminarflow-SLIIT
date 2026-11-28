"""Healthy wiring fixture only. Chathumini implements the scenario simulator here."""

from dataclasses import dataclass

import numpy as np

from app.core.contracts import (
    CreateRunRequest,
    FleetSnapshot,
    JointSummary,
    RunSummary,
    Scenario,
    SensorWindow,
    new_id,
    utc_now,
)
from app.core.errors import AppError, ModuleNotImplemented


@dataclass(frozen=True)
class GeneratedRun:
    summary: RunSummary
    observations: dict
    ground_truth: dict
    config_snapshot: dict


def create_run(request: CreateRunRequest) -> GeneratedRun:
    """Return a reproducible healthy fixture, never a simulated fault claim."""
    if request.scenario != Scenario.HEALTHY:
        raise ModuleNotImplemented("Chathumini", f"{request.scenario.value} scenario")
    rng = np.random.default_rng(request.seed)
    run = RunSummary(id=new_id(), seed=request.seed, created_at=utc_now(), fixture_only=True)
    joints, windows = [], {}
    t = np.arange(60, dtype=float)
    vt = np.arange(256, dtype=float) / 128
    for robot in range(1, 4):
        for joint in range(1, 4):
            robot_id, joint_id = f"R{robot}", f"J{joint}"
            expected = 3 + 0.3 * np.sin(t / 10)
            measured = expected + rng.normal(0, 0.01, len(t))
            temperature = 35 + rng.normal(0, 0.05, len(t))
            vibration = 0.1 * np.sin(2 * np.pi * 20 * vt)
            window = SensorWindow(
                run_id=run.id,
                robot_id=robot_id,
                joint_id=joint_id,
                t_s=t.tolist(),
                position_rad=np.sin(t / 10).tolist(),
                velocity_rad_s=(0.1 * np.cos(t / 10)).tolist(),
                acceleration_rad_s2=(-0.01 * np.sin(t / 10)).tolist(),
                payload_kg=[2.0] * len(t),
                expected_torque_nm=expected.tolist(),
                measured_torque_nm=measured.tolist(),
                motor_current_a=(measured / 2).tolist(),
                temperature_c=temperature.tolist(),
                vibration_t_s=vt.tolist(),
                vibration_ms2=vibration.tolist(),
                quality_flags=["foundation_fixture"],
            )
            windows[f"{robot_id}/{joint_id}"] = window.model_dump(mode="json")
            joints.append(
                JointSummary(
                    robot_id=robot_id,
                    joint_id=joint_id,
                    temperature_mean_c=float(temperature.mean()),
                    vibration_rms_ms2=float(np.sqrt(np.mean(vibration**2))),
                    torque_residual_mean_nm=float((measured - expected).mean()),
                    payload_kg=2,
                    production_priority=0.5,
                    quality_flags=["foundation_fixture"],
                )
            )
    fleet = FleetSnapshot(
        run_id=run.id, observed_at=run.created_at, joints=joints, fixture_only=True
    )
    return GeneratedRun(
        run,
        {"fleet": fleet.model_dump(mode="json"), "windows": windows},
        {"fixture_only": True, "eligible_for_benchmark": False},
        {"generator": "foundation_fixture_v1", "seed": request.seed},
    )


def get_fleet(run_id: str, observations: dict) -> FleetSnapshot:
    fleet = FleetSnapshot.model_validate(observations["fleet"])
    if fleet.run_id != run_id:
        raise AppError("run_mismatch", "Observation run does not match requested run", 409)
    return fleet


def get_sensor_window(
    run_id: str, observations: dict, robot_id: str, joint_id: str
) -> SensorWindow:
    raw = observations["windows"].get(f"{robot_id}/{joint_id}")
    if raw is None:
        raise AppError("not_found", "Joint not found", 404)
    window = SensorWindow.model_validate(raw)
    if window.run_id != run_id:
        raise AppError("run_mismatch", "Sensor run does not match requested run", 409)
    return window
