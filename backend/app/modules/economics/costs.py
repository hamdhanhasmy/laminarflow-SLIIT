"""Deterministic action comparisons under disclosed simulation assumptions."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

import yaml
from pydantic import Field, model_validator

from app.core.config import ROOT
from app.core.contracts import DTO, Action, ActionCost, Evidence, TestRequest, ToolResult
from app.core.errors import AppError
from app.core.runtime import ToolContext


class ActionAssumptions(DTO):
    direct_cost: Decimal = Field(ge=0)
    downtime_h: Decimal = Field(ge=0)
    residual_loss_fraction: Decimal = Field(ge=0, le=1)


class CostAssumptions(DTO):
    schema_version: Literal["1.0"]
    currency: Literal["simulation_units"]
    downtime_cost_per_h: Decimal = Field(ge=0)
    failure_loss: Decimal = Field(gt=0)
    risk_band_probability_assumptions: dict[Literal["low", "medium", "high", "unknown"], Decimal]
    action_costs: dict[Action, ActionAssumptions]

    @model_validator(mode="after")
    def complete_tables(self) -> "CostAssumptions":
        bands = ("low", "medium", "high", "unknown")
        if set(self.action_costs) != set(Action) or set(
            self.risk_band_probability_assumptions
        ) != set(bands):
            raise ValueError("Cost assumptions must cover every risk band and action.")
        values = [self.risk_band_probability_assumptions[band] for band in bands]
        if any(not value.is_finite() for value in values) or values != sorted(values):
            raise ValueError("Scenario loss weights must be finite and monotonic.")
        if values[0] < 0 or values[-1] != 1:
            raise ValueError("Scenario loss weights must be in [0, 1], with unknown at 1.")
        return self


def load_costs() -> CostAssumptions:
    try:
        config = yaml.safe_load((ROOT / "config/costs.yaml").read_text(encoding="utf-8"))
        return CostAssumptions.model_validate(config)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise AppError(
            "invalid_cost_config", "Simulation cost assumptions are invalid.", 500
        ) from error


def calculate_costs(
    config: CostAssumptions,
    band: Literal["low", "medium", "high", "unknown"],
    horizon_s: float | None,
) -> list[ActionCost]:
    weights = config.risk_band_probability_assumptions
    mapping = ", ".join(f"{name}={weights[name]}" for name in ("low", "medium", "high", "unknown"))
    horizon = (
        f"{horizon_s:g} simulated seconds" if horizon_s is not None else "an unavailable horizon"
    )
    assumptions = [
        f"All costs are illustrative {config.currency} for one selected joint.",
        f"Band-to-loss weights used as assumed event probabilities: {mapping}. "
        "These are uncalibrated scenario inputs. Unknown uses a worst-case weight of 1.",
        f"The {band} weight applies to the forecast over {horizon}. "
        "No duration scaling or industrial calibration is assumed.",
        f"Downtime costs {config.downtime_cost_per_h} units per hour. "
        f"A modeled failure before mitigation costs {config.failure_loss} units.",
    ]
    costs = []
    for action in Action:
        inputs = config.action_costs[action]
        direct = inputs.direct_cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        downtime = (inputs.downtime_h * config.downtime_cost_per_h).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        loss = (weights[band] * inputs.residual_loss_fraction * config.failure_loss).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        feasible = {
            "unknown": {Action.HUMAN_REVIEW},
            "high": {Action.INSPECT, Action.MAINTENANCE, Action.HUMAN_REVIEW},
        }.get(band, set(Action))
        costs.append(
            ActionCost(
                action=action,
                direct_cost=float(direct),
                downtime_cost=float(downtime),
                expected_failure_loss=float(loss),
                total_expected_cost=float(direct + downtime + loss),
                assumptions=[
                    *assumptions,
                    f"Assumed downtime is {inputs.downtime_h} h and the residual failure-loss "
                    f"fraction is {inputs.residual_loss_fraction}.",
                    "Unknown risk permits urgent review only. High risk excludes continued monitoring.",
                ],
                feasible=action in feasible,
            )
        )
    return costs


async def compare_actions(request: TestRequest, context: ToolContext) -> ToolResult:
    risk = context.state["risk"]
    joint = (request.robot_id, request.joint_id)
    forecast = next(
        (
            item
            for item in reversed(context.state["evidence"])
            if risk is not None
            and item.id in risk.evidence_ids
            and item.tool_name == "forecast_risk"
            and (item.robot_id, item.joint_id) == joint
        ),
        None,
    )
    band, horizon = (
        (risk.risk_band, risk.horizon_s) if forecast is not None and risk else ("unknown", None)
    )
    costs = calculate_costs(load_costs(), band, horizon)
    return ToolResult(
        action_costs=costs,
        evidence=Evidence(
            tool_name="compare_actions",
            robot_id=request.robot_id,
            joint_id=request.joint_id,
            metrics={
                "currency": "simulation_units",
                "forecast_evidence_id": forecast.id if forecast else None,
                "risk_band": band,
                "horizon_s": horizon,
                "feasible_actions": [item.action.value for item in costs if item.feasible],
            },
            quality="suspect" if band == "unknown" else "good",
            summary="Compared four maintenance actions under simulation cost assumptions.",
            source_window=forecast.source_window if forecast else "forecast unavailable",
        ),
    )
