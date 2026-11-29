"""Score returned blinded reviewer forms on the fixed held-out subset."""

import csv
from argparse import ArgumentParser
from pathlib import Path

from app.core.contracts import Action, Diagnosis
from app.core.errors import AppError
from evaluation.common import (
    ARTIFACTS,
    add_dataset_argument,
    cli_error,
    digest,
    frozen_design,
    read_json,
    read_manifest,
    read_truth,
    write_json,
)
from evaluation.export_human_review import RESPONSE_FIELDS, subset_ids
from evaluation.score import (
    Decision,
    check_coverage,
    group_scores,
    read_batch,
    system_scores,
    unavailable_systems,
)


def import_reviews(
    paths: list[Path], case_ids: list[str]
) -> tuple[dict[str, str], dict[str, dict[str, Decision]], int]:
    backgrounds: dict[str, str] = {}
    responses: dict[str, dict[str, Decision]] = {}
    valid_cases = set(case_ids)
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if len(reader.fieldnames or ()) != len(RESPONSE_FIELDS) or set(
                reader.fieldnames or ()
            ) != set(RESPONSE_FIELDS):
                raise ValueError("A reviewer CSV must use the exported template headers.")
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"Malformed review CSV row {reader.line_num}.")
                reviewer, background, case_id = [
                    row[key].strip() for key in ("reviewer_id", "background", "case_id")
                ]
                if not any(row[key].strip() for key in RESPONSE_FIELDS if key != "case_id"):
                    continue
                if not reviewer or not background or case_id not in valid_cases:
                    raise ValueError(
                        f"Invalid reviewer background or case ID at row {reader.line_num}."
                    )
                if reviewer in backgrounds and backgrounds[reviewer] != background:
                    raise ValueError(
                        "A reviewer ID must have one consistent self-reported background."
                    )
                backgrounds[reviewer] = background
                by_case = responses.setdefault(reviewer, {})
                if case_id in by_case:
                    raise ValueError("A reviewer submitted multiple responses for one case.")
                diagnosis, action = row["diagnosis"].strip(), row["action"].strip()
                uncertainty, response = row["uncertainty"].strip(), row["response"].strip()
                if not any((diagnosis, action, uncertainty, response)):
                    continue
                try:
                    by_case[case_id] = Decision(
                        case_id,
                        Diagnosis(diagnosis) if diagnosis else None,
                        Action(action) if action else None,
                        bool(uncertainty),
                    )
                except ValueError as error:
                    raise ValueError(
                        f"Unknown diagnosis or action at row {reader.line_num}."
                    ) from error
    count = sum(map(len, responses.values()))
    if not count:
        raise ValueError("No completed reviewer responses were supplied.")
    return backgrounds, responses, count


def score_reviews(
    dataset: Path,
    packet_path: Path,
    response_paths: list[Path],
    output: Path,
    results: Path | None = None,
) -> dict:
    protected = [packet_path, *response_paths, *dataset.iterdir()]
    if results is not None:
        protected.append(results)
    if output.resolve() in {path.resolve() for path in protected}:
        raise ValueError("Use a separate path for the human-review report.")
    manifest = read_manifest(dataset)
    truth = read_truth(dataset, manifest)
    design = frozen_design(manifest)
    packet = read_json(packet_path)
    if (
        not isinstance(packet, dict)
        or packet.get("format_version") != 1
        or (packet.get("dataset_id") != manifest.dataset_id or manifest.split != "held_out")
    ):
        raise ValueError("The review packet does not belong to this held-out dataset.")
    case_ids = subset_ids(truth, design.human_review_subset_size, manifest.dataset_id)
    packet_cases = packet.get("cases")
    if not isinstance(packet_cases, list) or any(not isinstance(row, dict) for row in packet_cases):
        raise ValueError("The packet is missing its fixed case list.")
    if [row.get("case_id") for row in packet_cases] != case_ids:
        raise ValueError("The review packet must contain the original fixed case order.")
    backgrounds, responses, count = import_reviews(response_paths, case_ids)
    per_reviewer = {}
    decisions = []
    for reviewer, cases in responses.items():
        review = [cases.get(case_id, Decision(case_id, None, None)) for case_id in case_ids]
        decisions.extend(review)
        per_reviewer[reviewer] = {
            "self_reported_background": backgrounds[reviewer],
            "submitted_responses": len(cases),
            "missing_responses": len(case_ids) - len(cases),
            "scores": group_scores(review, truth, design),
        }
    report = {
        "dataset_id": manifest.dataset_id,
        "packet_sha256": digest(packet_path.read_bytes()),
        "reviewer_count": len(responses),
        "case_count": len(case_ids),
        "expected_responses": len(responses) * len(case_ids),
        "submitted_responses": count,
        "scores": group_scores(decisions, truth, design),
        "reviewers": per_reviewer,
        "decision_loss_table": design.model_dump(mode="json")["decision_loss"],
        "limitations": [
            "Reviewers' backgrounds are self-reported. Each reviewer received the same fixed packet.",
            "Missing responses count as abstentions and use the no-decision loss.",
            "Reviewers can see the fixed numerical sensor tests across the fleet. Assistant runners "
            "select tests subject to their request budgets.",
            "Free-text responses and uncertainty notes are retained in the submitted forms.",
        ],
    }
    if results is not None:
        batch = read_batch(dataset, results)
        check_coverage(batch, truth)
        report["assistant_comparison"] = {
            "batch_id": batch.batch_id,
            "mode": batch.mode,
            "live_performance_eligible": batch.mode == "live"
            and not unavailable_systems(batch, set(case_ids)),
            "systems": system_scores(batch, {key: truth[key] for key in case_ids}, design),
        }
        if batch.mode == "stub":
            report["limitations"].append("Assistant stub results are wiring checks only.")
    write_json(output, report)
    return report


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    add_dataset_argument(parser)
    parser.add_argument("--packet", type=Path, default=ARTIFACTS / "human-review" / "packet.json")
    parser.add_argument("--responses", type=Path, nargs="+", required=True)
    parser.add_argument(
        "--results", type=Path, help="Optional assistant results scored on the same subset."
    )
    parser.add_argument("--output", type=Path, default=ARTIFACTS / "human-review-score.json")
    args = parser.parse_args()
    try:
        report = score_reviews(args.dataset, args.packet, args.responses, args.output, args.results)
    except (AppError, OSError, ValueError) as error:
        cli_error(parser, error)
    print(
        f"Scored {report['submitted_responses']}/{report['expected_responses']} reviewer responses in {args.output}."
    )


if __name__ == "__main__":
    main()
