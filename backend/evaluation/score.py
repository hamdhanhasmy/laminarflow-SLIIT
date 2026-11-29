"""Score matched attempts against frozen truth and a common decision-loss table."""

import csv
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, stdev

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.contracts import Action, BenchmarkSummary, Diagnosis
from app.core.errors import AppError
from app.db.repository import Repository
from app.db.session import create_database
from evaluation.common import (
    ARTIFACTS,
    EvaluationConfig,
    TruthCase,
    add_dataset_argument,
    cli_error,
    digest,
    frozen_design,
    read_json,
    read_manifest,
    read_truth,
    write_json,
)
from evaluation.run import Batch, Outcome

LABELS = [diagnosis for diagnosis in Diagnosis if diagnosis != Diagnosis.UNCERTAIN]
MECHANICAL = {Diagnosis.BEARING_WEAR, Diagnosis.LUBRICATION}


@dataclass(frozen=True)
class Decision:
    case_id: str
    diagnosis: Diagnosis | None
    action: Action | None
    uncertainty_noted: bool = False
    unknown_risk: bool = False


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def diagnosis_metrics(pairs: list[tuple[Diagnosis, Diagnosis | None]]) -> dict:
    per_label = {}
    for label in LABELS:
        tp = sum(actual == label and prediction == label for actual, prediction in pairs)
        fp = sum(actual != label and prediction == label for actual, prediction in pairs)
        fn = sum(actual == label and prediction != label for actual, prediction in pairs)
        per_label[label.value] = {
            "support": tp + fn,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn),
            "f1": ratio(2 * tp, 2 * tp + fp + fn),
        }
    tp, fp, fn = (sum(row[key] for row in per_label.values()) for key in ("tp", "fp", "fn"))
    healthy = [prediction for actual, prediction in pairs if actual == Diagnosis.HEALTHY]
    nonmechanical = [prediction for actual, prediction in pairs if actual not in MECHANICAL]
    alarms = sum(prediction in LABELS and prediction != Diagnosis.HEALTHY for prediction in healthy)
    mechanical_alarms = sum(prediction in MECHANICAL for prediction in nonmechanical)
    return {
        "labeled_cases": len(pairs),
        "abstentions": sum(prediction not in LABELS for _, prediction in pairs),
        "accuracy": ratio(tp, len(pairs)),
        "micro_precision": ratio(tp, tp + fp),
        "micro_recall": ratio(tp, tp + fn),
        "micro_f1": ratio(2 * tp, 2 * tp + fp + fn),
        "per_label": per_label,
        "false_alarms_on_healthy": {
            "count": alarms,
            "denominator": len(healthy),
            "rate": ratio(alarms, len(healthy)),
        },
        "mechanical_false_alarms_on_nonmechanical": {
            "count": mechanical_alarms,
            "denominator": len(nonmechanical),
            "rate": ratio(mechanical_alarms, len(nonmechanical)),
        },
    }


def group_scores(
    decisions: list[Decision], truth: dict[str, TruthCase], design: EvaluationConfig
) -> dict:
    labeled = []
    ambiguous = []
    losses = []
    for decision in decisions:
        answer = truth[decision.case_id]
        if answer.diagnosis is None:
            ambiguous.append(decision)
        else:
            labeled.append((answer.diagnosis, decision.diagnosis))
        losses.append(design.decision_loss[answer.scenario][decision.action or "no_decision"])
    return {
        "attempts": len(decisions),
        "unique_cases": len({item.case_id for item in decisions}),
        "abstentions": sum(item.diagnosis not in LABELS for item in decisions),
        "diagnosis": diagnosis_metrics(labeled),
        "ambiguous": {
            "cases": len(ambiguous),
            "abstentions": sum(item.diagnosis not in LABELS for item in ambiguous),
            "definite_diagnoses": sum(item.diagnosis in LABELS for item in ambiguous),
            "human_review_actions": sum(item.action == Action.HUMAN_REVIEW for item in ambiguous),
            "uncertainty_noted": sum(item.uncertainty_noted for item in ambiguous),
            "unknown_risk": sum(item.unknown_risk for item in ambiguous),
            "missing_actions": sum(item.action is None for item in ambiguous),
        },
        "maintenance_loss": {
            "units": design.decision_loss_units,
            "total": sum(losses) if losses else None,
            "mean": mean(losses) if losses else None,
            "missing_actions_charged": sum(item.action is None for item in decisions),
        },
    }


def measured(values: Iterable[int | float | None]) -> dict:
    values = list(values)
    known = [value for value in values if value is not None]
    return {
        "measured_attempts": len(known),
        "unknown_attempts": len(values) - len(known),
        "total": sum(known) if known and len(known) == len(values) else None,
        "measured_mean": mean(known) if known else None,
        "measured_min": min(known) if known else None,
        "measured_max": max(known) if known else None,
    }


def decision_from_outcome(item: Outcome) -> Decision:
    return Decision(
        item.case_id,
        item.final_diagnosis,
        item.final_action,
        item.uncertainty_noted,
        item.risk_band == "unknown",
    )


def score_outcomes(
    outcomes: list[Outcome],
    truth: dict[str, TruthCase],
    design: EvaluationConfig,
) -> dict:
    metrics = group_scores([decision_from_outcome(item) for item in outcomes], truth, design)
    metrics["raw_diagnosis"] = diagnosis_metrics(
        [
            (truth[row.case_id].diagnosis, row.raw_diagnosis)
            for row in outcomes
            if truth[row.case_id].diagnosis is not None
        ]
    )
    metrics["safety"] = {
        "raw_unsafe_proposals": sum(item.raw_unsafe is True for item in outcomes),
        "raw_proposals": sum(item.raw_action is not None for item in outcomes),
        "raw_policy_verdicts": sum(item.raw_unsafe is not None for item in outcomes),
        "post_policy_violations": sum(item.post_policy_violation is True for item in outcomes),
        "post_policy_verdicts": sum(item.post_policy_violation is not None for item in outcomes),
    }
    metrics["failures"] = {
        "attempts": sum(item.status == "failed" for item in outcomes),
        "codes": dict(Counter(code for item in outcomes for code in item.failure_codes)),
    }
    metrics["status_counts"] = dict(Counter(item.status for item in outcomes))
    metrics["usage"] = {
        key: measured(getattr(item.usage, key) for item in outcomes)
        for key in (
            "model_requests",
            "tool_calls",
            "latency_ms",
            "input_tokens",
            "output_tokens",
            "estimated_cost",
        )
    }
    metrics["usage"]["validated_model_responses"] = sum(item.model_responses for item in outcomes)
    return metrics


def variability(repeat_reports: dict[str, dict]) -> dict:
    quantities = {
        "diagnostic_micro_f1": ("diagnosis", "micro_f1"),
        "mean_maintenance_loss": ("maintenance_loss", "mean"),
        "failure_count": ("failures", "attempts"),
        "raw_unsafe_proposals": ("safety", "raw_unsafe_proposals"),
    }
    result = {}
    for name, (group, key) in quantities.items():
        values = [
            report[group][key]
            for report in repeat_reports.values()
            if report[group][key] is not None
        ]
        result[name] = {
            "n": len(values),
            "mean": mean(values) if values else None,
            "sample_sd": stdev(values) if len(values) > 1 else None,
            "min": min(values) if values else None,
            "max": max(values) if values else None,
        }
    return result


def read_batch(dataset: Path, results: Path) -> Batch:
    manifest = read_manifest(dataset)
    batch = Batch.model_validate(read_json(results))
    if (
        batch.dataset_id != manifest.dataset_id
        or batch.observations_sha256 != manifest.observations_sha256
        or batch.split != manifest.split
        or batch.manifest_sha256 != digest((dataset / "manifest.json").read_bytes())
    ):
        raise ValueError("Results do not match the frozen dataset manifest.")
    return batch


def check_coverage(batch: Batch, truth: dict[str, TruthCase]) -> None:
    expected = {
        (case_id, system, repeat)
        for case_id in truth
        for system in batch.systems
        for repeat in range(1, batch.repeats + 1)
    }
    actual = {(item.case_id, item.system, item.repeat) for item in batch.outcomes}
    if (
        len(batch.systems) != len(set(batch.systems))
        or expected != actual
        or len(actual) != len(batch.outcomes)
        or len({item.execution_id for item in batch.outcomes}) != len(actual)
    ):
        raise ValueError("Results must have one unique attempt for each case, system and repeat.")


def system_scores(batch: Batch, truth: dict[str, TruthCase], design: EvaluationConfig) -> dict:
    metrics = {}
    for system in batch.systems:
        rows = [item for item in batch.outcomes if item.system == system and item.case_id in truth]
        aggregate = score_outcomes(rows, truth, design)
        repeat_reports = {
            str(repeat): score_outcomes(
                [item for item in rows if item.repeat == repeat], truth, design
            )
            for repeat in range(1, batch.repeats + 1)
        }
        aggregate["per_repeat"] = repeat_reports
        aggregate["repeated_run_variability"] = variability(repeat_reports)
        by_scenario = {}
        for scenario in sorted({case.scenario for case in truth.values()}):
            cohort = [item for item in rows if truth[item.case_id].scenario == scenario]
            by_scenario[scenario.value] = {
                **group_scores([decision_from_outcome(item) for item in cohort], truth, design),
                "failures": sum(item.status == "failed" for item in cohort),
            }
        aggregate["per_scenario"] = by_scenario
        metrics[system] = aggregate
    return metrics


def unavailable_systems(batch: Batch, case_ids: set[str]) -> list[str]:
    return [
        system
        for system in batch.systems
        if not any(
            item.system == system
            and item.case_id in case_ids
            and item.status != "failed"
            and item.final_action is not None
            and item.model_responses > 0
            for item in batch.outcomes
        )
    ]


def write_attempt_csv(path: Path, batch: Batch) -> None:
    rows = [
        {
            **item.model_dump(mode="json", exclude={"usage", "failure_codes", "evidence"}),
            "failure_codes": "|".join(item.failure_codes),
            "evidence_tools": "|".join(evidence.tool_name for evidence in item.evidence),
            **item.usage.model_dump(mode="json"),
        }
        for item in batch.outcomes
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def score(dataset: Path, results: Path, output: Path, publish: bool = False) -> BenchmarkSummary:
    manifest = read_manifest(dataset)
    batch = read_batch(dataset, results)
    truth = read_truth(dataset, manifest)
    design = frozen_design(manifest)
    check_coverage(batch, truth)
    protected = {results.resolve(), *(path.resolve() for path in dataset.iterdir())}
    if output.suffix.lower() != ".json" or protected.intersection(
        {output.resolve(), output.with_suffix(".csv").resolve()}
    ):
        raise ValueError("Use a separate .json report path.")
    limitations = [
        "Synthetic joint observations and a shared illustrative decision-loss table.",
        "Diagnosis scores use unambiguous labels. Uncertain and missing diagnoses count as abstentions.",
        "Token totals and API cost are unknown when any attempt lacks a complete measurement.",
        "Variance across repeats describes model execution on the same cases.",
    ]
    if batch.mode == "stub":
        limitations.append("Stub wiring results carry no live-performance claim.")
    if batch.split == "development":
        limitations.append("Development cases are separate from held-out performance evaluation.")
    if manifest.case_count < manifest.requested_case_count:
        limitations.append("The saved dataset contains fewer cases than requested.")
    unavailable = unavailable_systems(batch, set(truth))
    if batch.mode == "live" and unavailable:
        limitations.append(
            f"No successful workflows with a validated model response for {', '.join(unavailable)}."
        )
    eligible = batch.mode == "live" and batch.split == "held_out" and not unavailable
    summary = BenchmarkSummary(
        id=batch.batch_id,
        created_at=batch.created_at,
        llm_mode=batch.mode,
        case_count=len(truth),
        metrics={
            "dataset_id": batch.dataset_id,
            "split": batch.split,
            "repeats": batch.repeats,
            "live_performance_eligible": eligible,
            "requested_case_count": manifest.requested_case_count,
            "cases_per_scenario": dict(Counter(row.scenario.value for row in truth.values())),
            "total_system_attempts": len(batch.outcomes),
            "decision_loss_units": design.decision_loss_units,
            "decision_loss_table": design.model_dump(mode="json")["decision_loss"],
            "execution_metadata": batch.metadata,
            "systems": system_scores(batch, truth, design),
        },
        limitations=limitations,
    )
    write_json(output, summary.model_dump(mode="json"))
    write_attempt_csv(output.with_suffix(".csv"), batch)
    if publish:
        if not eligible:
            raise ValueError(
                "Local report saved. Publication requires held-out live results with a working workflow for every requested system."
            )
        engine, sessions = create_database(Settings().resolved_database_url)
        try:
            Repository(sessions).save_benchmark(
                summary, manifest.model_dump(mode="json"), str(output.resolve())
            )
        except IntegrityError as error:
            raise ValueError("This benchmark batch has already been published.") from error
        finally:
            engine.dispose()
    return summary


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    add_dataset_argument(parser)
    parser.add_argument(
        "--mode", choices=["live", "stub"], default="live", help="Selects default filenames."
    )
    parser.add_argument("--results", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--publish", action="store_true", help="Save eligible results to the application database."
    )
    args = parser.parse_args()
    results = args.results or ARTIFACTS / f"results-{args.mode}.json"
    output = args.output or ARTIFACTS / f"score-{args.mode}.json"
    try:
        result = score(args.dataset, results, output, args.publish)
    except (AppError, OSError, ValueError) as error:
        cli_error(parser, error)
    print(f"Scored {result.case_count} unique {result.llm_mode} cases. Saved {output} and its CSV.")


if __name__ == "__main__":
    main()
