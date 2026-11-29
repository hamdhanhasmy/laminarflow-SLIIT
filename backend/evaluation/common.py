"""Shared formats and filesystem helpers for the evaluation CLIs."""

import hashlib
import json
import platform
import re
from argparse import ArgumentParser
from importlib.metadata import PackageNotFoundError, version
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import yaml
from pydantic import Field, model_validator

from app.core.config import ROOT
from app.core.contracts import (
    DTO,
    Action,
    Diagnosis,
    FleetSnapshot,
    RunSummary,
    Scenario,
    SensorWindow,
)

ARTIFACTS = ROOT / "artifacts" / "evaluation"
CONFIG = ROOT / "config" / "evaluation.yaml"
Split = Literal["held_out", "development"]
SENSOR_METRICS = {
    "thermal_analysis": {"temperature_mean_c", "temperature_slope_c_per_s"},
    "vibration_analysis": {"vibration_rms_ms2", "peak_frequency_hz"},
    "torque_analysis": {"torque_residual_mean_nm", "torque_residual_std_nm"},
    "operating_context_check": {"payload_kg", "velocity_mean_rad_s", "acceleration_mean_rad_s2"},
    "sensor_quality_check": {"missing_fraction", "plausible"},
}


def numeric_metrics(values: dict, keys: set[str]) -> dict[str, int | float | bool | None]:
    metrics = {}
    for key in sorted(keys):
        value = values.get(key)
        valid = type(value) in (int, bool) or (type(value) is float and isfinite(value))
        metrics[key] = value if valid else None
    return metrics


class EvaluationConfig(DTO):
    schema_version: Literal["1.0"]
    development_seeds: list[int] = Field(min_length=1)
    held_out_seed_start: int = Field(ge=0)
    cases_per_scenario: int = Field(gt=0)
    human_review_subset_size: int = Field(gt=0)
    decision_loss_units: Literal["simulation_units"]
    decision_loss: dict[Scenario, dict[Action | Literal["no_decision"], float]]

    @model_validator(mode="after")
    def check_design(self) -> "EvaluationConfig":
        start = self.held_out_seed_start
        stop = start + self.cases_per_scenario * len(Scenario)
        seeds = self.development_seeds
        if (
            stop > 2**32
            or len(set(seeds)) != len(seeds)
            or any(not 0 <= seed < 2**32 or start <= seed < stop for seed in seeds)
        ):
            raise ValueError("Development and held-out seeds must be valid, unique and disjoint.")
        if set(self.decision_loss) != set(Scenario) or any(
            set(row) != {*Action, "no_decision"} or min(row.values()) < 0
            for row in self.decision_loss.values()
        ):
            raise ValueError(
                "A nonnegative decision-loss entry is required for each case and action."
            )
        return self


class ObservationCase(DTO):
    case_id: str
    run: RunSummary
    fleet: FleetSnapshot
    windows: dict[str, SensorWindow]

    @model_validator(mode="after")
    def check_observations(self) -> "ObservationCase":
        joints = {f"{joint.robot_id}/{joint.joint_id}" for joint in self.fleet.joints}
        if (
            self.run.fixture_only
            or self.fleet.fixture_only
            or self.run.id != self.fleet.run_id
            or not joints
            or set(self.windows) != joints
            or any(
                window.run_id != self.run.id or key != f"{window.robot_id}/{window.joint_id}"
                for key, window in self.windows.items()
            )
        ):
            raise ValueError("Only complete, matching non-fixture observations are eligible.")
        labels = {f"_{scenario.value}_" for scenario in Scenario}
        for item in [*self.fleet.joints, *self.windows.values()]:
            for flag in item.quality_flags:
                normalized = "_" + re.sub(r"[^a-z0-9]+", "_", flag.lower()).strip("_") + "_"
                if any(label in normalized for label in labels):
                    raise ValueError("Observation quality flags include a hidden scenario label.")
        return self

    def observations(self) -> dict:
        return self.model_dump(mode="json", include={"fleet", "windows"})


class TruthCase(DTO):
    case_id: str
    scenario: Scenario
    diagnosis: Diagnosis | None
    simulator_config: dict
    simulator_truth: dict


class DatasetManifest(DTO):
    format_version: Literal[1]
    dataset_id: str
    split: Split
    created_at: str
    case_count: int = Field(gt=0)
    requested_case_count: int = Field(gt=0)
    observations_sha256: str
    truth_sha256: str
    config_snapshots: dict[str, str]
    unavailable_scenarios: dict[Scenario, str]
    environment: dict


def json_bytes(value: object) -> bytes:
    return (
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    ).encode("utf-8")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temporary = Path(temp.name)
        try:
            temp.write(json_bytes(value))
            temp.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict | list:
    return json.loads(path.read_bytes())


def read_manifest(directory: Path) -> DatasetManifest:
    try:
        data = (directory / "manifest.json").read_bytes()
    except FileNotFoundError as error:
        raise ValueError(
            "No frozen dataset found. Generate eligible cases with python -m evaluation.generate_cases."
        ) from error
    return DatasetManifest.model_validate_json(data)


def read_rows(path: Path, expected_digest: str) -> list:
    data = path.read_bytes()
    if digest(data) != expected_digest:
        raise ValueError(f"{path.name} does not match its frozen manifest.")
    return json.loads(data)


def read_observations(directory: Path, manifest: DatasetManifest) -> list[ObservationCase]:
    rows = [
        ObservationCase.model_validate(item)
        for item in read_rows(directory / "observations.json", manifest.observations_sha256)
    ]
    if len(rows) != manifest.case_count or len({item.case_id for item in rows}) != len(rows):
        raise ValueError("Observation case count or IDs are inconsistent.")
    return rows


def read_truth(directory: Path, manifest: DatasetManifest) -> dict[str, TruthCase]:
    rows = [
        TruthCase.model_validate(item)
        for item in read_rows(directory / "private_truth.json", manifest.truth_sha256)
    ]
    if len(rows) != manifest.case_count or len({item.case_id for item in rows}) != len(rows):
        raise ValueError("Truth case count or IDs are inconsistent.")
    return {row.case_id: row for row in rows}


def frozen_design(manifest: DatasetManifest) -> EvaluationConfig:
    return EvaluationConfig.model_validate(
        yaml.safe_load(manifest.config_snapshots["evaluation.yaml"])
    )


def snapshot_configs(evaluation_config: str) -> dict[str, str]:
    return {
        "evaluation.yaml": evaluation_config,
        **{
            name: (ROOT / "config" / name).read_text(encoding="utf-8-sig")
            for name in ("simulation.yaml", "costs.yaml", "safety.yaml")
        },
    }


def verify_active_configs(manifest: DatasetManifest) -> None:
    if snapshot_configs(manifest.config_snapshots["evaluation.yaml"]) != manifest.config_snapshots:
        raise ValueError(
            "Simulation, costs or safety configuration differs from the frozen dataset."
        )


def environment_metadata() -> dict:
    packages = {}
    for name in (
        "numpy",
        "scipy",
        "pydantic",
        "pydantic-settings",
        "langgraph",
        "langchain-openai",
        "openai",
        "SQLAlchemy",
        "PyYAML",
    ):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    roots = [ROOT / "backend" / folder for folder in ("app", "evaluation")]
    hashes = {
        path.relative_to(ROOT).as_posix(): digest(path.read_bytes())
        for root in roots
        for path in sorted(root.rglob("*.py"))
    }
    return {
        "python": platform.python_version(),
        "packages": packages,
        "source_sha256": digest(json_bytes(hashes)),
        "requirements_sha256": digest((ROOT / "backend/requirements.txt").read_bytes()),
    }


def add_dataset_argument(parser: ArgumentParser) -> None:
    parser.add_argument("--dataset", type=Path, default=ARTIFACTS / "held_out")


def cli_error(parser: ArgumentParser, error: Exception) -> None:
    from app.core.errors import AppError

    if isinstance(error, AppError):
        message = error.message
    elif type(error) is ValueError:
        message = str(error)
    else:
        message = "Could not read, validate or write evaluation artifacts."
    parser.exit(2, f"{message}\n")
