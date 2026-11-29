"""Forecast an observable stress index from the selected joint's sensor history."""

from dataclasses import dataclass
from math import isfinite
from sys import float_info

import numpy as np

from app.core.contracts import Evidence, RiskEstimate, SensorWindow, TestRequest, ToolResult
from app.core.errors import AppError
from app.core.runtime import ToolContext

HORIZONS_S = (15, 30, 60)
METHOD = (
    "Linear extrapolation of normalized per-channel stress across six time bins; "
    "the index follows the most stressed channel"
)
ASSUMPTIONS = [
    "Simulation only. The dimensionless index is clipped to [0, 1].",
    "The highest channel projection sets the index; channels trending in opposite "
    "directions count as disagreement and widen the bounds.",
    "Stress anchors and scales are assumptions: 35 and 20 °C for temperature, "
    "0.10 and 0.80 Nm for absolute torque residual, and 0.10 and 0.60 m/s² for vibration RMS.",
    "Bands use index thresholds 0.35 and 0.65. Bounds are sensitivity bounds, "
    "with no calibrated coverage, failure probability or remaining-life interpretation.",
    "The extrapolation assumes short-term continuation of observed conditions.",
    "Plausibility filters use broad simulation ranges: -40 to 200 °C, absolute torque "
    "up to 1000 Nm and absolute vibration up to 100 m/s².",
]
BIN_COUNT = 6
MIN_COVERAGE = 0.75
UNKNOWN_ESTIMATE = {
    "risk_band": "unknown",
    "projected_degradation": None,
    "lower_bound": None,
    "upper_bound": None,
}


@dataclass(frozen=True)
class Trend:
    slope: float
    projection: float
    error: float


def fit_trend(
    times: list[float],
    values: list[float | None],
    start: float,
    end: float,
    horizon: float,
    anchor: float,
    scale: float,
    *,
    rms: bool = False,
) -> Trend | None:
    """Use equal-duration bins so dense sampling alone cannot dominate the fit."""
    if not times or sum(value is not None for value in values) < MIN_COVERAGE * len(times):
        return None
    span = end - start
    edges = np.linspace(0, span, BIN_COUNT + 1)
    buckets: list[list[float]] = [[] for _ in range(BIN_COUNT)]
    for time, value in zip(times, values, strict=True):
        if value is not None and start <= time <= end:
            index = min(int(np.searchsorted(edges, time - start, side="right")) - 1, BIN_COUNT - 1)
            buckets[index].append(value)
    if any(len(bucket) < 2 for bucket in buckets):
        return None

    levels = [
        float(np.sqrt(np.mean(np.square(bucket))) if rms else np.median(bucket))
        for bucket in buckets
    ]
    normalized = np.maximum(0, (np.asarray(levels) - anchor) / scale)
    elapsed = (np.arange(BIN_COUNT) + 0.5) / BIN_COUNT - 1
    change, intercept = np.polyfit(elapsed, normalized, 1)
    residuals = normalized - (change * elapsed + intercept)
    return Trend(
        slope=float(change / span),
        projection=float(change * (horizon / span) + intercept),
        error=float(np.sqrt(np.mean(residuals**2))),
    )


def read_trends(window: SensorWindow, horizon: float, flags: str) -> dict[str, Trend]:
    start, end = window.t_s[0], window.t_s[-1]
    residual = [
        abs(measured - expected)
        if measured is not None
        and expected is not None
        and abs(measured) <= 1000
        and abs(expected) <= 1000
        else None
        for measured, expected in zip(
            window.measured_torque_nm, window.expected_torque_nm, strict=True
        )
    ]
    temperature = [
        value if value is not None and -40 <= value <= 200 else None
        for value in window.temperature_c
    ]
    vibration = [
        value if value is not None and abs(value) <= 100 else None for value in window.vibration_ms2
    ]
    signals = (
        ("temperature", ("temperature", "thermal"), window.t_s, temperature, 35, 20),
        ("torque", ("torque",), window.t_s, residual, 0.10, 0.80),
        ("vibration", ("vibration",), window.vibration_t_s, vibration, 0.10, 0.60),
    )
    trends = {}
    for name, aliases, times, values, anchor, scale in signals:
        if not any(alias in flags for alias in aliases):
            trend = fit_trend(
                times, values, start, end, horizon, anchor, scale, rms=name == "vibration"
            )
            if trend is not None:
                trends[name] = trend
    return trends


def assess(
    window: SensorWindow, horizon: float, related: list[Evidence], joint_flags: list[str]
) -> tuple[dict, str, dict, list[str]]:
    span = window.t_s[-1] - window.t_s[0] if len(window.t_s) >= 2 else 0.0
    metrics = {
        "history_span_s": span if isfinite(span) else None,
        "usable_channels": [],
        "stress_slope_per_s": None,
    }
    notes = []
    if len(window.t_s) < 12 or not isfinite(span) or span < 6 or horizon / span > 2:
        return (
            UNKNOWN_ESTIMATE,
            "missing",
            metrics,
            [
                "History is insufficient. Forecasts require 12 samples, six seconds of history "
                "and a horizon at most twice the observed span."
            ],
        )

    flags = " ".join([*window.quality_flags, *joint_flags]).lower()
    tool_channels = {
        "thermal_analysis": "temperature",
        "torque_analysis": "torque",
        "vibration_analysis": "vibration",
    }
    marked = {
        tool_channels[e.tool_name]
        for e in related
        if e.tool_name in tool_channels and e.quality != "good"
    }
    trends = read_trends(window, horizon, f"{flags} {' '.join(sorted(marked))}")
    metrics["usable_channels"] = list(trends)
    if not trends:
        return (
            UNKNOWN_ESTIMATE,
            "missing",
            metrics,
            ["No signal retained enough usable samples across the observation window."],
        )

    slopes = [trend.slope for trend in trends.values()]
    slope_effects = [slope * span for slope in slopes]
    # Channels disagree only when they trend in opposite directions. A fault usually
    # shows in one or two channels first, so different magnitudes are not a conflict.
    conflicting = min(slope_effects) < -0.10 and max(slope_effects) > 0.10
    leading = max(trends, key=lambda name: trends[name].projection)
    metrics["leading_channel"] = leading
    metrics["channel_projections"] = {
        name: round(trend.projection, 4) for name, trend in trends.items()
    }
    flagged = bool(
        flags
        or len(trends) < len(tool_channels)
        or any(e.quality != "good" or e.metrics.get("plausible") is False for e in related)
    )
    payloads = [value for value in window.payload_kg if value is not None and 0 <= value <= 1000]
    load_changed = len(payloads) < MIN_COVERAGE * len(window.t_s) or max(payloads) - min(
        payloads
    ) > max(0.2, 0.15 * abs(float(np.median(payloads))))
    width = 0.08 + 0.08 * horizon / span + 2 * max(t.error for t in trends.values())
    if len(trends) == 1:
        width += 0.25
        notes.append("A single usable sensor channel limits corroboration.")
    if flagged:
        width += 0.15
        notes.append("Sensor or investigation quality indicators increase uncertainty.")
    if load_changed:
        width += 0.15
        notes.append("Payload varied or was unavailable, limiting interpretation of stress.")
    if conflicting:
        width += 0.20
        notes.append("Sensor trends disagree, increasing uncertainty.")
    # The most stressed channel governs; averaging would dilute a single-channel fault.
    projection = float(np.clip(trends[leading].projection, 0, 1))
    lower = float(np.clip(projection - width, 0, 1))
    upper = float(np.clip(projection + width, 0, 1))
    if lower >= 0.65:
        band = "high"
    elif upper < 0.35:
        band = "low"
    elif lower < 0.35 and upper >= 0.65:
        band = "unknown"
    else:
        band = "medium"
    metrics["stress_slope_per_s"] = float(np.mean(slopes))
    return (
        {
            "risk_band": band,
            "projected_degradation": projection,
            "lower_bound": lower,
            "upper_bound": upper,
        },
        "suspect" if notes or band == "unknown" else "good",
        metrics,
        notes,
    )


async def forecast_risk(request: TestRequest, context: ToolContext) -> ToolResult:
    horizon = request.parameters.get("horizon_s")
    if (
        isinstance(horizon, bool)
        or not isinstance(horizon, (int, float))
        or horizon > float_info.max
        or not isfinite(horizon)
        or horizon <= 0
    ):
        raise AppError("invalid_horizon", "Provide a finite positive horizon_s.", 422)
    related = [
        item
        for item in context.state["evidence"]
        if item.robot_id == request.robot_id
        and item.joint_id == request.joint_id
        and item.tool_name not in {"forecast_risk", "compare_actions"}
    ]
    joint_flags = next(
        (
            joint.quality_flags
            for joint in context.state["fleet"].joints
            if (joint.robot_id, joint.joint_id) == (request.robot_id, request.joint_id)
        ),
        [],
    )
    try:
        window = context.sensor_reader(request.robot_id, request.joint_id)
    except AppError as error:
        if error.status_code != 404:
            raise
        result = UNKNOWN_ESTIMATE
        quality, metrics, notes = "missing", {}, ["The sensor window is unavailable."]
        source_window = "unavailable"
    else:
        result, quality, metrics, notes = assess(window, horizon, related, joint_flags)
        source_window = f"t_s={window.t_s[0]:g}..{window.t_s[-1]:g}" if window.t_s else "empty"

    evidence = Evidence(
        tool_name="forecast_risk",
        robot_id=request.robot_id,
        joint_id=request.joint_id,
        metrics={"horizon_s": horizon, **metrics, **result},
        quality=quality,
        summary=f"Simulation stress forecast over {horizon:g} s: {result['risk_band']} risk.",
        source_window=source_window,
    )
    return ToolResult(
        evidence=evidence,
        risk=RiskEstimate(
            horizon_s=horizon,
            method=METHOD,
            assumptions=[*ASSUMPTIONS, *notes],
            evidence_ids=[*(item.id for item in related), evidence.id],
            **result,
        ),
    )
