"""Freeze a reproducible dataset from the application's scenario simulator."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from app.core.contracts import CreateRunRequest, Diagnosis, Scenario, new_id, utc_now
from app.core.errors import AppError, ModuleNotImplemented
from app.modules.fleet import simulator
from evaluation.common import (
    ARTIFACTS,
    CONFIG,
    DatasetManifest,
    EvaluationConfig,
    ObservationCase,
    Split,
    TruthCase,
    cli_error,
    digest,
    environment_metadata,
    json_bytes,
    snapshot_configs,
    write_json,
)


def seed_plan(config: EvaluationConfig, split: Split) -> list[tuple[Scenario, list[int]]]:
    if split == "development":
        return [(scenario, config.development_seeds) for scenario in Scenario]
    size = config.cases_per_scenario
    start = config.held_out_seed_start
    return [
        (scenario, list(range(start + index * size, start + (index + 1) * size)))
        for index, scenario in enumerate(Scenario)
    ]


def diagnosis_label(scenario: Scenario, truth: dict) -> Diagnosis | None:
    if scenario == Scenario.MIXED or truth.get("ambiguous") is True:
        return None
    label = truth.get("diagnosis", scenario.value)
    if label is None or label == Diagnosis.UNCERTAIN:
        return None
    return Diagnosis(label)


def generate(output: Path, config_path: Path, split: Split, allow_partial: bool) -> DatasetManifest:
    if output.exists():
        raise ValueError(
            "Dataset directory already exists. Use a new directory to freeze another set."
        )
    snapshots = snapshot_configs(config_path.read_text(encoding="utf-8-sig"))
    design = EvaluationConfig.model_validate(yaml.safe_load(snapshots["evaluation.yaml"]))
    plan = seed_plan(design, split)
    observations, truth, unavailable = [], [], {}
    for scenario, seeds in plan:
        for seed in seeds:
            try:
                generated = simulator.create_run(CreateRunRequest(scenario=scenario, seed=seed))
            except ModuleNotImplemented:
                unavailable[scenario] = "scenario simulator is unimplemented"
                break
            if (
                generated.summary.fixture_only
                or generated.ground_truth.get("fixture_only")
                or (generated.ground_truth.get("eligible_for_benchmark") is False)
            ):
                unavailable[scenario] = "simulator returned an ineligible or fixture-only run"
                break
            case_id = new_id()
            raw = generated.observations
            observations.append(
                ObservationCase(
                    case_id=case_id,
                    run=generated.summary,
                    fleet=simulator.get_fleet(generated.summary.id, raw),
                    windows=raw["windows"],
                )
            )
            truth.append(
                TruthCase(
                    case_id=case_id,
                    scenario=scenario,
                    diagnosis=diagnosis_label(scenario, generated.ground_truth),
                    simulator_config=generated.config_snapshot,
                    simulator_truth=generated.ground_truth,
                )
            )

    if not observations or (unavailable and not allow_partial):
        reasons = ", ".join(f"{name.value} ({reason})" for name, reason in unavailable.items())
        raise ValueError(f"Cannot freeze the requested {split} dataset. Unavailable: {reasons}.")
    if snapshot_configs(snapshots["evaluation.yaml"]) != snapshots:
        raise ValueError("Active configuration changed during case generation.")

    # Both files use opaque stable case IDs. Public review order is shuffled independently.
    inputs = [row.model_dump(mode="json") for row in sorted(observations, key=lambda r: r.case_id)]
    labels = [row.model_dump(mode="json") for row in sorted(truth, key=lambda r: r.case_id)]
    manifest = DatasetManifest(
        format_version=1,
        dataset_id=new_id(),
        split=split,
        created_at=utc_now().isoformat(),
        case_count=len(inputs),
        requested_case_count=sum(len(seeds) for _, seeds in plan),
        observations_sha256=digest(json_bytes(inputs)),
        truth_sha256=digest(json_bytes(labels)),
        config_snapshots=snapshots,
        unavailable_scenarios=unavailable,
        environment=environment_metadata(),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as staging:
        staged = Path(staging) / "dataset"
        write_json(staged / "observations.json", inputs)
        write_json(staged / "private_truth.json", labels)
        write_json(staged / "manifest.json", manifest.model_dump(mode="json"))
        staged.rename(output)
    return manifest


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, help="New directory. Defaults to artifacts/evaluation/<split>."
    )
    parser.add_argument("--split", choices=["held_out", "development"], default="held_out")
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument(
        "--allow-partial", action="store_true", help="Save an explicitly incomplete eligible set."
    )
    args = parser.parse_args()
    output = args.output or ARTIFACTS / args.split
    try:
        result = generate(output, args.config, args.split, args.allow_partial)
    except (AppError, OSError, ValueError, yaml.YAMLError) as error:
        cli_error(parser, error)
    print(
        f"Frozen {result.case_count}/{result.requested_case_count} {result.split} cases in {output}."
    )


if __name__ == "__main__":
    main()
