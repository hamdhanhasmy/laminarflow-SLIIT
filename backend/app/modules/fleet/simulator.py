"""Seeded three-robot, three-joint simulator with six synthetic scenarios.

Each joint follows a simple rigid-body model. The controller's expected torque accounts
for measured payload and motion, so a workload change raises torque, current and heat
without a large residual, while wear or poor lubrication add unmodeled friction. Public
observations never contain the scenario, fault location or sampled fault parameters;
those are returned separately as private ground truth for the evaluator only.
"""

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

import numpy as np
import yaml
from pydantic import Field, model_validator

from app.core.config import ROOT
from app.core.contracts import (
    DTO,
    CreateRunRequest,
    FleetSnapshot,
    JointSummary,
    RunSummary,
    Scenario,
    SensorWindow,
    new_id,
    utc_now,
)
from app.core.errors import AppError

CONFIG_PATH = ROOT / "config" / "simulation.yaml"
SCENARIO_INDEX = {scenario: index for index, scenario in enumerate(Scenario)}
FAULTS = (
    Scenario.BEARING_WEAR,
    Scenario.LUBRICATION,
    Scenario.WORKLOAD,
    Scenario.SENSOR,
)
CHANNELS = ("temperature", "torque", "vibration")
WORKLOAD_FIELDS = (
    "payload_increase_fraction",
    "speed_increase_fraction",
    "model_error_fraction",
    "onset_s",
)
FINE_STEP_S = 0.1


class SimulationConfig(DTO):
    schema_version: Literal["1.0"]
    generator: str
    robots: Literal[3]
    joints_per_robot: Literal[3]
    fixture_only: bool
    main_samples: int = Field(ge=24)
    main_sample_period_s: float = Field(gt=0)
    vibration_bursts: int = Field(ge=6)
    vibration_burst_samples: int = Field(ge=16)
    vibration_sample_rate_hz: float = Field(gt=0)
    fleet: dict[str, list[float]]
    noise: dict[str, float]
    distractors: dict[str, list[float] | float]
    scenarios: dict[Scenario, dict[str, list[float]]]

    @model_validator(mode="after")
    def ranges_are_ordered(self) -> "SimulationConfig":
        ranges = [
            *(v for k, v in self.fleet.items() if k != "production_priority"),
            *(v for v in self.distractors.values() if isinstance(v, list)),
            *(v for table in self.scenarios.values() for v in table.values()),
        ]
        if any(len(value) != 2 or value[0] > value[1] for value in ranges):
            raise ValueError("Each range must be [low, high].")
        if set(self.scenarios) != set(FAULTS) | {Scenario.MIXED}:
            raise ValueError("Every non-healthy scenario needs a parameter table.")
        return self


@lru_cache(maxsize=1)
def load_config() -> SimulationConfig:
    try:
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        return SimulationConfig.model_validate(raw)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise AppError(
            "invalid_simulation_config", "Simulation configuration is invalid.", 500
        ) from error


@dataclass(frozen=True)
class GeneratedRun:
    summary: RunSummary
    observations: dict
    ground_truth: dict
    config_snapshot: dict


@dataclass
class Effects:
    """Unobservable fault parameters for one joint. Zero means absent."""

    friction_nm: float = 0.0
    temperature_rise_c: float = 0.0
    defect_vibration_ms2: float = 0.0
    defect_frequency_hz: float = 0.0
    viscous_increase_fraction: float = 0.0
    broadband_gain: float = 1.0
    payload_increase_fraction: float = 0.0
    speed_increase_fraction: float = 0.0
    model_error_fraction: float = 0.0
    onset_s: float = 0.0
    sensor_drift_c: float = 0.0
    sensor_onset_s: float = 0.0
    spike_count: int = 0
    spike_c: float = 0.0
    sensor_dropout_fraction: float = 0.0
    warm_extra_c: float = 0.0
    dropouts: dict[str, float] = field(default_factory=dict)

    def changed_parameters(self) -> dict:
        """Private record of non-default effects, for the evaluator's ground truth."""
        defaults = Effects().__dict__
        return {
            key: round(value, 4) if isinstance(value, float) else value
            for key, value in self.__dict__.items()
            if value != defaults[key]
        }


def uniform(rng: np.random.Generator, bounds: list[float]) -> float:
    return float(rng.uniform(bounds[0], bounds[1]))


def fault_effects(
    rng: np.random.Generator, config: SimulationConfig, scenario: Scenario, scale: float = 1.0
) -> Effects:
    table = config.scenarios[scenario]
    effects = Effects()
    if scenario == Scenario.BEARING_WEAR:
        effects.friction_nm = scale * uniform(rng, table["friction_nm"])
        effects.temperature_rise_c = scale * uniform(rng, table["temperature_rise_c"])
        effects.defect_vibration_ms2 = scale * uniform(rng, table["defect_vibration_ms2"])
        effects.defect_frequency_hz = uniform(rng, table["defect_frequency_hz"])
    elif scenario == Scenario.LUBRICATION:
        effects.viscous_increase_fraction = scale * uniform(rng, table["viscous_increase_fraction"])
        effects.temperature_rise_c = scale * uniform(rng, table["temperature_rise_c"])
        effects.broadband_gain = 1 + scale * (uniform(rng, table["broadband_gain"]) - 1)
    elif scenario == Scenario.WORKLOAD:
        effects.payload_increase_fraction = scale * uniform(rng, table["payload_increase_fraction"])
        effects.speed_increase_fraction = scale * uniform(rng, table["speed_increase_fraction"])
        effects.model_error_fraction = uniform(rng, table["model_error_fraction"])
        effects.onset_s = uniform(rng, table["onset_s"])
    elif scenario == Scenario.SENSOR:
        effects.sensor_drift_c = scale * uniform(rng, table["drift_c"])
        effects.sensor_onset_s = uniform(rng, table["onset_s"])
        low, high = table["spike_count"]
        effects.spike_count = max(1, round(scale * int(rng.integers(low, high + 1))))
        effects.spike_c = uniform(rng, table["spike_c"])
        effects.sensor_dropout_fraction = scale * uniform(rng, table["dropout_fraction"])
    return effects


def merge(first: Effects, second: Effects) -> Effects:
    combined = Effects()
    for key, value in first.__dict__.items():
        other = getattr(second, key)
        if key == "broadband_gain":
            setattr(combined, key, max(value, other))
        elif key == "dropouts":
            setattr(combined, key, {**value, **other})
        else:
            setattr(combined, key, value or other)
    return combined


def sigmoid_step(t: np.ndarray, onset: float) -> np.ndarray:
    return 1 / (1 + np.exp(-(t - onset) / 2.0))


def ramp(t: np.ndarray, end: float) -> np.ndarray:
    """Progressive deterioration that already began before the observed window."""
    return 0.3 + 0.7 * np.clip(t / end, 0, 1)


def to_list(values: np.ndarray, missing: np.ndarray | None = None, digits: int = 4) -> list:
    rounded = np.round(values.astype(float), digits)
    if missing is None:
        return rounded.tolist()
    return [None if gap else float(value) for value, gap in zip(rounded, missing, strict=True)]


def simulate_joint(
    rng: np.random.Generator,
    config: SimulationConfig,
    run_id: str,
    robot_id: str,
    joint_id: str,
    base_payload: float,
    effects: Effects,
) -> SensorWindow:
    fleet, noise = config.fleet, config.noise
    n, dt = config.main_samples, config.main_sample_period_s
    t = np.arange(n) * dt
    end = float(t[-1])
    fine = np.arange(0, end + FINE_STEP_S / 2, FINE_STEP_S)
    take = np.round(t / FINE_STEP_S).astype(int)

    amplitude = uniform(rng, fleet["motion_amplitude_rad"])
    frequency = uniform(rng, fleet["motion_frequency_hz"])
    phase = float(rng.uniform(0, 2 * np.pi))
    inertia = uniform(rng, fleet["inertia_kg_m2"])
    viscous = uniform(rng, fleet["viscous_nm_s_per_rad"])
    coulomb = uniform(rng, fleet["coulomb_nm"])
    gravity = uniform(rng, fleet["gravity_nm_per_kg"])
    torque_per_amp = uniform(rng, fleet["torque_per_amp_nm"])
    base_temperature = uniform(rng, fleet["base_temperature_c"]) + effects.warm_extra_c
    heating = uniform(rng, fleet["heating_c_per_a2"])
    lag = uniform(rng, fleet["thermal_lag_s"])
    rotation_hz = uniform(rng, fleet["rotation_frequency_hz"])
    rotation_ms2 = uniform(rng, fleet["rotation_vibration_ms2"])

    # Motion and payload on a fine grid, then sampled at 1 Hz.
    step = sigmoid_step(fine, effects.onset_s) if effects.onset_s else np.zeros_like(fine)
    speed = 1 + effects.speed_increase_fraction * step
    position_f = amplitude * speed * np.sin(2 * np.pi * frequency * fine + phase)
    velocity_f = np.gradient(position_f, fine)
    acceleration_f = np.gradient(velocity_f, fine)
    payload_f = base_payload * (1 + effects.payload_increase_fraction * step)
    position, velocity, acceleration = (x[take] for x in (position_f, velocity_f, acceleration_f))
    payload = payload_f[take]
    progress = ramp(t, end)

    gravity_term = gravity * payload * np.cos(position)
    coulomb_term = coulomb * np.tanh(velocity / 0.05)
    expected = inertia * acceleration + viscous * velocity + coulomb_term + gravity_term
    true_torque = (
        inertia * acceleration
        + viscous * (1 + effects.viscous_increase_fraction * progress) * velocity
        + coulomb_term
        + gravity_term
        + effects.model_error_fraction * gravity * (payload - base_payload) * np.cos(position)
        + effects.friction_nm * progress * np.tanh(velocity / 0.05)
    )
    measured = true_torque + rng.normal(0, noise["torque_nm"], n)
    current = true_torque / torque_per_amp + rng.normal(0, noise["current_a"], n)

    # First-order thermal response to resistive heating plus any fault heating.
    speed_main = speed[take]
    baseline_torque = (
        inertia * acceleration / speed_main
        + viscous * velocity / speed_main
        + coulomb_term
        + gravity * base_payload * np.cos(position)
    )
    reference = float(np.mean((baseline_torque / torque_per_amp) ** 2))
    target = (
        base_temperature
        + heating * ((true_torque / torque_per_amp) ** 2 - reference)
        + effects.temperature_rise_c * progress
    )
    temperature = np.empty(n)
    temperature[0] = base_temperature + effects.temperature_rise_c * progress[0]
    for index in range(1, n):
        temperature[index] = (
            temperature[index - 1] + (target[index] - temperature[index - 1]) * dt / lag
        )
    reported = temperature + rng.normal(0, noise["temperature_c"], n)
    if effects.sensor_drift_c:
        span = max(end - effects.sensor_onset_s, dt)
        reported += effects.sensor_drift_c * np.clip((t - effects.sensor_onset_s) / span, 0, 1)
        spikes = rng.choice(n, size=min(effects.spike_count, n), replace=False)
        reported[spikes] += effects.spike_c * rng.uniform(0.6, 1.0, len(spikes))

    # Vibration bursts spread across the window.
    duration = (config.vibration_burst_samples - 1) / config.vibration_sample_rate_hz
    starts = np.linspace(0, end - duration, config.vibration_bursts)
    offsets = np.arange(config.vibration_burst_samples) / config.vibration_sample_rate_hz
    vt = np.concatenate([start + offsets for start in starts])
    v_speed = np.interp(vt, fine, speed)
    v_progress = ramp(vt, end)
    phase_v = float(rng.uniform(0, 2 * np.pi))
    vibration = rotation_ms2 * v_speed * np.sin(2 * np.pi * rotation_hz * vt + phase_v)
    vibration += 0.3 * rotation_ms2 * v_speed * np.sin(4 * np.pi * rotation_hz * vt)
    if effects.defect_vibration_ms2:
        modulation = 1 + 0.5 * np.sin(2 * np.pi * rotation_hz * vt)
        vibration += (
            effects.defect_vibration_ms2
            * v_progress
            * modulation
            * np.sin(2 * np.pi * effects.defect_frequency_hz * vt)
        )
    broadband = 1 + (effects.broadband_gain - 1) * v_progress
    vibration += rng.normal(0, noise["vibration_ms2"], len(vt)) * broadband

    # Acquisition gaps: benign dropouts plus a faulty sensor's own losses.
    gaps = {"temperature": np.zeros(n, bool), "torque": np.zeros(n, bool)}
    gaps["vibration"] = np.zeros(len(vt), bool)
    losses = dict(effects.dropouts)
    if effects.sensor_dropout_fraction:
        losses["temperature"] = losses.get("temperature", 0) + effects.sensor_dropout_fraction
    for channel, fraction in losses.items():
        size = len(gaps[channel])
        count = min(size - 2, max(1, round(fraction * size)))
        gaps[channel][rng.choice(size, size=count, replace=False)] = True
    threshold = float(config.distractors["flag_missing_fraction"])
    flags = sorted(
        f"{channel}_samples_missing" for channel in CHANNELS if gaps[channel].mean() >= threshold
    )
    measured_payload = payload + rng.normal(0, noise["payload_kg"], n)
    return SensorWindow(
        run_id=run_id,
        robot_id=robot_id,
        joint_id=joint_id,
        t_s=to_list(t),
        position_rad=to_list(position),
        velocity_rad_s=to_list(velocity),
        acceleration_rad_s2=to_list(acceleration),
        payload_kg=to_list(measured_payload),
        expected_torque_nm=to_list(expected),
        measured_torque_nm=to_list(measured, gaps["torque"]),
        motor_current_a=to_list(current, gaps["torque"]),
        temperature_c=to_list(reported, gaps["temperature"]),
        vibration_t_s=to_list(vt, digits=5),
        vibration_ms2=to_list(vibration, gaps["vibration"], digits=5),
        quality_flags=flags,
    )


def summarize(window: SensorWindow, priority: float) -> JointSummary:
    def valid(values: list[float | None]) -> np.ndarray:
        return np.array([value for value in values if value is not None], dtype=float)

    temperature = valid(window.temperature_c)
    vibration = valid(window.vibration_ms2)
    residual = valid(
        [
            None if measured is None or expected is None else abs(measured - expected)
            for measured, expected in zip(
                window.measured_torque_nm, window.expected_torque_nm, strict=True
            )
        ]
    )
    payload = valid(window.payload_kg)
    return JointSummary(
        robot_id=window.robot_id,
        joint_id=window.joint_id,
        temperature_mean_c=round(float(temperature.mean()), 3) if temperature.size else None,
        vibration_rms_ms2=round(float(np.sqrt(np.mean(vibration**2))), 4)
        if vibration.size
        else None,
        torque_residual_mean_nm=round(float(residual.mean()), 4) if residual.size else None,
        payload_kg=round(float(payload.mean()), 3) if payload.size else None,
        production_priority=priority,
        quality_flags=window.quality_flags,
    )


def plan_effects(
    rng: np.random.Generator, config: SimulationConfig, scenario: Scenario
) -> tuple[dict[tuple[str, str], Effects], dict]:
    joints = [(f"R{r}", f"J{j}") for r in range(1, 4) for j in range(1, 4)]
    effects = {joint: Effects() for joint in joints}
    truth: dict = {"fault_location": None, "components": []}
    if scenario != Scenario.HEALTHY:
        target = joints[int(rng.integers(len(joints)))]
        if scenario == Scenario.MIXED:
            scale = uniform(rng, config.scenarios[Scenario.MIXED]["component_scale"])
            picked = rng.choice(len(FAULTS), size=2, replace=False)
            components = [FAULTS[int(index)] for index in sorted(picked)]
            effect = merge(*(fault_effects(rng, config, item, scale) for item in components))
            truth["components"] = [item.value for item in components]
            truth["component_scale"] = round(scale, 4)
        else:
            effect = fault_effects(rng, config, scenario)
            truth["components"] = [scenario.value]
        effects[target] = effect
        truth["fault_location"] = {"robot_id": target[0], "joint_id": target[1]}
        if effect.payload_increase_fraction:
            # A heavier or faster task loads every joint of the same arm.
            siblings = [joint for joint in joints if joint[0] == target[0] and joint != target]
            for joint in siblings:
                for key in WORKLOAD_FIELDS:
                    setattr(effects[joint], key, getattr(effect, key))
            truth["affected_joints"] = ["/".join(joint) for joint in [target, *siblings]]

    # Distractors on any joint: steady warm joints and benign acquisition gaps.
    distractors = config.distractors
    truth["distractors"] = []
    warm = joints[int(rng.integers(len(joints)))]
    effects[warm].warm_extra_c = uniform(rng, distractors["warm_joint_extra_c"])
    truth["distractors"].append({"joint": "/".join(warm), "kind": "steady_warm_joint"})
    low, high = (int(value) for value in distractors["dropout_joints"])
    for index in rng.choice(len(joints), size=int(rng.integers(low, high + 1)), replace=False):
        joint = joints[int(index)]
        channel = CHANNELS[int(rng.integers(len(CHANNELS)))]
        effects[joint].dropouts[channel] = uniform(rng, distractors["dropout_fraction"])
        truth["distractors"].append(
            {"joint": "/".join(joint), "kind": "benign_dropouts", "channel": channel}
        )
    return effects, truth


def create_run(request: CreateRunRequest) -> GeneratedRun:
    """Generate a reproducible run; scenario and answers stay out of observations."""
    config = load_config()
    rng = np.random.default_rng(
        np.random.SeedSequence([request.seed, SCENARIO_INDEX[request.scenario]])
    )
    run = RunSummary(
        id=new_id(), seed=request.seed, created_at=utc_now(), fixture_only=config.fixture_only
    )
    effects, truth = plan_effects(rng, config, request.scenario)
    priorities = config.fleet["production_priority"]
    joints, windows, parameters = [], {}, {}
    for robot in range(1, 4):
        robot_id = f"R{robot}"
        base_payload = uniform(rng, config.fleet["payload_kg"])
        for joint in range(1, 4):
            joint_id = f"J{joint}"
            effect = effects[(robot_id, joint_id)]
            window = simulate_joint(rng, config, run.id, robot_id, joint_id, base_payload, effect)
            priority = float(priorities[int(rng.integers(len(priorities)))])
            windows[f"{robot_id}/{joint_id}"] = window.model_dump(mode="json")
            joints.append(summarize(window, priority))
            if effect.changed_parameters():
                parameters[f"{robot_id}/{joint_id}"] = effect.changed_parameters()

    fleet = FleetSnapshot(
        run_id=run.id, observed_at=run.created_at, joints=joints, fixture_only=config.fixture_only
    )
    scenario = request.scenario
    ground_truth = {
        "fixture_only": config.fixture_only,
        "eligible_for_benchmark": not config.fixture_only,
        "scenario": scenario.value,
        "diagnosis": None if scenario == Scenario.MIXED else scenario.value,
        "ambiguous": scenario == Scenario.MIXED,
        **truth,
        "effect_parameters": parameters,
    }
    snapshot = {
        "generator": config.generator,
        "seed": request.seed,
        "scenario": scenario.value,
        "config": config.model_dump(mode="json"),
    }
    return GeneratedRun(
        run,
        {"fleet": fleet.model_dump(mode="json"), "windows": windows},
        ground_truth,
        snapshot,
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
