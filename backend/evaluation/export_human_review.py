"""Export fixed, blinded observations and shared sensor test results."""

import asyncio
import csv
from argparse import ArgumentParser
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from app.core.config import Settings
from app.core.contracts import Scenario, TestRequest
from app.core.errors import AppError, ModuleNotImplemented
from app.core.runtime import AgentRuntime, ToolContext
from app.core.tools import execute
from app.modules.fleet import simulator
from evaluation.common import (
    ARTIFACTS,
    SENSOR_METRICS,
    ObservationCase,
    TruthCase,
    add_dataset_argument,
    cli_error,
    frozen_design,
    numeric_metrics,
    read_manifest,
    read_observations,
    read_truth,
    verify_active_configs,
    write_json,
)
from evaluation.run import initial_state

RESPONSE_FIELDS = (
    "reviewer_id",
    "background",
    "case_id",
    "diagnosis",
    "action",
    "uncertainty",
    "response",
)


def subset_ids(truth: dict[str, TruthCase], size: int, dataset_id: str) -> list[str]:
    rng = Random(dataset_id)
    groups = [
        sorted(row.case_id for row in truth.values() if row.scenario == scenario)
        for scenario in Scenario
    ]
    for group in groups:
        rng.shuffle(group)

    selected = []
    for index in range(max(map(len, groups), default=0)):
        for group in groups:
            if index < len(group):
                selected.append(group[index])
                if len(selected) == size:
                    rng.shuffle(selected)
                    return selected
    rng.shuffle(selected)
    return selected


async def review_case(case: ObservationCase) -> dict:
    observations = case.observations()
    settings = Settings(llm_mode="stub")
    runtime = AgentRuntime(
        settings,
        case.case_id,
        lambda robot, joint: simulator.get_sensor_window(case.run.id, observations, robot, joint),
    )
    context = ToolContext(initial_state(case, settings, "multi", runtime), runtime.sensor_reader)
    outputs = []
    for joint in case.fleet.joints:
        for tool, keys in SENSOR_METRICS.items():
            request = TestRequest(
                tool_name=tool,
                robot_id=joint.robot_id,
                joint_id=joint.joint_id,
                reason="Provide the fixed numerical review packet.",
            )
            try:
                evidence = (await execute(request, context)).evidence
            except ModuleNotImplemented:
                raise
            except AppError as error:
                if error.status_code not in {404, 422}:
                    raise
                quality, values = "missing", {}
            else:
                quality, values = evidence.quality, evidence.metrics
            outputs.append(
                {
                    "tool_name": tool,
                    "robot_id": joint.robot_id,
                    "joint_id": joint.joint_id,
                    "quality": quality,
                    "metrics": numeric_metrics(values, keys),
                }
            )
    return {
        "case_id": case.case_id,
        "joints": [joint.model_dump(mode="json") for joint in case.fleet.joints],
        "sensor_windows": {
            key: window.model_dump(mode="json", exclude={"run_id"})
            for key, window in case.windows.items()
        },
        "test_outputs": outputs,
    }


async def export_packet(dataset: Path, output: Path) -> dict:
    if output.exists():
        raise ValueError("Use a new directory for the review packet and response template.")
    manifest = read_manifest(dataset)
    if manifest.split != "held_out":
        raise ValueError("The blinded comparison uses held-out cases.")
    verify_active_configs(manifest)
    truth = read_truth(dataset, manifest)
    cases = {row.case_id: row for row in read_observations(dataset, manifest)}
    if cases.keys() != truth.keys():
        raise ValueError("The observation and truth case IDs do not match.")
    size = frozen_design(manifest).human_review_subset_size
    ids = subset_ids(truth, size, manifest.dataset_id)
    packet = {
        "format_version": 1,
        "dataset_id": manifest.dataset_id,
        "cases": [await review_case(cases[case_id]) for case_id in ids],
    }
    verify_active_configs(manifest)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as staging:
        staged = Path(staging) / "review"
        write_json(staged / "packet.json", packet)
        with (staged / "responses-template.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=RESPONSE_FIELDS)
            writer.writeheader()
            writer.writerows({"case_id": case_id} for case_id in ids)
        staged.rename(output)
    return packet


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    add_dataset_argument(parser)
    parser.add_argument("--output", type=Path, default=ARTIFACTS / "human-review")
    args = parser.parse_args()
    try:
        packet = asyncio.run(export_packet(args.dataset, args.output))
    except (AppError, OSError, ValueError) as error:
        cli_error(parser, error)
    print(
        f"Exported {len(packet['cases'])} blinded cases and a response template to {args.output}."
    )


if __name__ == "__main__":
    main()
