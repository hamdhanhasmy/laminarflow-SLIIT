"""Numerical sensor tools over one joint's observed window.

Each tool reads the window through the context's sensor reader, computes metrics with
units in their names, and grades its own evidence quality. Metrics never contain a
scenario label or diagnosis; interpretation is left to the investigating agents.
Missing values stay null and are reported as data-quality limitations.
"""

from math import isfinite

import numpy as np
from scipy.stats import theilslopes

from app.core.contracts import Evidence, SensorWindow, TestRequest, ToolResult
from app.core.errors import AppError
from app.core.runtime import ToolContext

TEMPERATURE_RANGE_C = (-40.0, 150.0)
MAX_TEMPERATURE_STEP_C_PER_S = 5.0
ELEVATED_RESIDUAL_NM = 0.10
WORKLOAD_PAYLOAD_CHANGE = 0.15
WORKLOAD_SPEED_CHANGE = 0.20
MIN_VALID_FRACTION = 0.5
GOOD_VALID_FRACTION = 0.9
HIGH_BAND_HZ = 25.0


def number(value: float | None, digits: int = 4) -> float | None:
    return round(float(value), digits) if value is not None and isfinite(value) else None


def series(values: list[float | None]) -> np.ndarray:
    return np.array([np.nan if value is None else value for value in values], dtype=float)


def valid_fraction(values: np.ndarray) -> float:
    return float(np.isfinite(values).mean()) if values.size else 0.0


def thirds(t: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Values from the first and last third of the window, finite samples only."""
    start, end = t[0], t[-1]
    edge = (end - start) / 3
    early = values[(t <= start + edge) & np.isfinite(values)]
    late = values[(t >= end - edge) & np.isfinite(values)]
    return early, late


def mean_or_none(values: np.ndarray) -> float | None:
    values = values[np.isfinite(values)]
    return float(values.mean()) if values.size else None


def change_fraction(early: float | None, late: float | None) -> float | None:
    if early is None or late is None or abs(early) < 1e-9:
        return None
    return (late - early) / abs(early)


def grade(fraction: float, suspect: bool = False) -> str:
    if fraction < MIN_VALID_FRACTION:
        return "missing"
    return "suspect" if suspect or fraction < GOOD_VALID_FRACTION else "good"


def read_window(request: TestRequest, context: ToolContext) -> SensorWindow | None:
    try:
        return context.sensor_reader(request.robot_id, request.joint_id)
    except AppError as error:
        if error.status_code == 404:
            return None
        raise


def evidence(
    request: TestRequest,
    window: SensorWindow | None,
    metrics: dict,
    quality: str,
    summary: str,
) -> ToolResult:
    source = (
        f"t_s={window.t_s[0]:g}..{window.t_s[-1]:g}" if window and window.t_s else "unavailable"
    )
    return ToolResult(
        evidence=Evidence(
            tool_name=request.tool_name,
            robot_id=request.robot_id,
            joint_id=request.joint_id,
            metrics=metrics,
            quality=quality,
            summary=summary,
            source_window=source,
        )
    )


def unavailable(request: TestRequest, names: tuple[str, ...]) -> ToolResult:
    return evidence(
        request,
        None,
        {name: None for name in names},
        "missing",
        "The sensor window for this joint is unavailable.",
    )


def temperature_profile(window: SensorWindow) -> dict:
    t = np.asarray(window.t_s, dtype=float)
    raw = series(window.temperature_c)
    low, high = TEMPERATURE_RANGE_C
    in_range = np.where((raw >= low) & (raw <= high), raw, np.nan)
    implausible = int(np.sum(np.isfinite(raw) & ~np.isfinite(in_range)))
    finite = np.isfinite(raw)
    steps = (
        np.abs(np.diff(raw[finite])) / np.maximum(np.diff(t[finite]), 1e-9)
        if finite.sum() > 1
        else np.array([])
    )
    early, late = thirds(t, in_range)
    slope = None
    usable = np.isfinite(in_range)
    if usable.sum() >= 10:
        slope = float(theilslopes(in_range[usable], t[usable])[0])
    return {
        "t": t,
        "in_range": in_range,
        "valid_fraction": valid_fraction(raw),
        "implausible_count": implausible,
        "max_step_c_per_s": float(steps.max()) if steps.size else None,
        "slope_c_per_s": slope,
        "rise_c": float(np.median(late) - np.median(early)) if early.size and late.size else None,
    }


async def thermal_analysis(request: TestRequest, context: ToolContext) -> ToolResult:
    names = ("temperature_mean_c", "temperature_slope_c_per_s")
    window = read_window(request, context)
    if window is None:
        return unavailable(request, names)
    profile = temperature_profile(window)
    values = profile["in_range"]
    step = profile["max_step_c_per_s"]
    suspect = profile["implausible_count"] > 0 or (
        step is not None and step > MAX_TEMPERATURE_STEP_C_PER_S
    )
    metrics = {
        "temperature_mean_c": number(mean_or_none(values), 3),
        "temperature_slope_c_per_s": number(profile["slope_c_per_s"], 5),
        "temperature_rise_c": number(profile["rise_c"], 3),
        "temperature_max_c": number(np.nanmax(values) if np.isfinite(values).any() else None, 3),
        "temperature_valid_fraction": number(profile["valid_fraction"], 3),
        "temperature_out_of_range_count": profile["implausible_count"],
        "temperature_max_step_c_per_s": number(step, 3),
    }
    quality = grade(profile["valid_fraction"], suspect)
    slope = metrics["temperature_slope_c_per_s"]
    summary = (
        f"Temperature mean {metrics['temperature_mean_c']} °C, robust trend "
        f"{'unavailable' if slope is None else f'{slope * 60:.2f} °C/min'}, "
        f"rise {metrics['temperature_rise_c']} °C across the window."
    )
    if suspect:
        summary += " Out-of-range values or physically abrupt steps make the reading suspect."
    return evidence(request, window, metrics, quality, summary)


def vibration_bursts(window: SensorWindow) -> list[np.ndarray]:
    """Split the burst time base and fill small gaps; drop bursts with large gaps."""
    t = np.asarray(window.vibration_t_s, dtype=float)
    values = series(window.vibration_ms2)
    if t.size < 2:
        return []
    spacing = float(np.median(np.diff(t)))
    breaks = np.where(np.diff(t) > 2 * spacing)[0] + 1
    bursts = []
    for times, burst in zip(np.split(t, breaks), np.split(values, breaks), strict=True):
        finite = np.isfinite(burst)
        if burst.size < 16 or finite.mean() < 0.9:
            continue
        bursts.append(np.interp(times, times[finite], burst[finite]) if not finite.all() else burst)
    return bursts


def spectrum(bursts: list[np.ndarray], rate_hz: float) -> tuple[np.ndarray, np.ndarray] | None:
    if not bursts:
        return None
    size = min(len(burst) for burst in bursts)
    window = np.hanning(size)
    power = np.mean(
        [np.abs(np.fft.rfft((b[:size] - b[:size].mean()) * window)) ** 2 for b in bursts], axis=0
    )
    return np.fft.rfftfreq(size, 1 / rate_hz), power


def peak_frequency(result: tuple[np.ndarray, np.ndarray] | None) -> float | None:
    if result is None:
        return None
    frequencies, power = result
    usable = frequencies >= 2.0
    return float(frequencies[usable][np.argmax(power[usable])]) if usable.any() else None


async def vibration_analysis(request: TestRequest, context: ToolContext) -> ToolResult:
    names = ("vibration_rms_ms2", "peak_frequency_hz")
    window = read_window(request, context)
    if window is None:
        return unavailable(request, names)
    values = series(window.vibration_ms2)
    finite = values[np.isfinite(values)]
    bursts = vibration_bursts(window)
    t = np.asarray(window.vibration_t_s, dtype=float)
    rate = 1 / float(np.median(np.diff(t))) if t.size > 1 else 0.0
    overall = spectrum(bursts, rate)
    late = spectrum(bursts[-3:], rate)
    rms = lambda chunk: float(np.sqrt(np.mean(np.square(chunk))))  # noqa: E731
    early_rms = rms(np.concatenate(bursts[:3])) if len(bursts) >= 3 else None
    late_rms = rms(np.concatenate(bursts[-3:])) if len(bursts) >= 3 else None
    high_band = None
    if overall is not None:
        frequencies, power = overall
        usable = frequencies >= 2.0
        total = float(power[usable].sum())
        high_band = float(power[frequencies >= HIGH_BAND_HZ].sum()) / total if total else None
    overall_rms = rms(finite) if finite.size else None
    metrics = {
        "vibration_rms_ms2": number(overall_rms),
        "peak_frequency_hz": number(peak_frequency(overall), 2),
        "late_peak_frequency_hz": number(peak_frequency(late), 2),
        "vibration_rms_early_ms2": number(early_rms),
        "vibration_rms_late_ms2": number(late_rms),
        "vibration_rms_change_fraction": number(change_fraction(early_rms, late_rms), 3),
        "high_band_energy_fraction": number(high_band, 3),
        "crest_factor": number(
            float(np.max(np.abs(finite))) / overall_rms if overall_rms else None, 3
        ),
        "usable_bursts": len(bursts),
        "vibration_valid_fraction": number(valid_fraction(values), 3),
    }
    quality = grade(valid_fraction(values), suspect=len(bursts) < 3)
    summary = (
        f"Vibration RMS {metrics['vibration_rms_ms2']} m/s² "
        f"(early {metrics['vibration_rms_early_ms2']}, late {metrics['vibration_rms_late_ms2']}); "
        f"dominant {metrics['peak_frequency_hz']} Hz, late dominant "
        f"{metrics['late_peak_frequency_hz']} Hz; {metrics['high_band_energy_fraction']} of "
        f"energy above {HIGH_BAND_HZ:g} Hz."
    )
    return evidence(request, window, metrics, quality, summary)


def workload_profile(window: SensorWindow) -> dict:
    t = np.asarray(window.t_s, dtype=float)
    payload = series(window.payload_kg)
    speed = np.abs(series(window.velocity_rad_s))
    current = series(window.motor_current_a)
    p_early, p_late = thirds(t, payload)
    s_early, s_late = thirds(t, speed)
    c_early, c_late = thirds(t, np.abs(current))
    # Peak demand per third is insensitive to where the motion cycle starts.
    peak = lambda chunk: float(np.percentile(chunk, 95)) if chunk.size else None  # noqa: E731
    payload_change = change_fraction(mean_or_none(p_early), mean_or_none(p_late))
    speed_change = change_fraction(peak(s_early), peak(s_late))
    changed = None
    if payload_change is not None and speed_change is not None:
        changed = (
            abs(payload_change) > WORKLOAD_PAYLOAD_CHANGE
            or abs(speed_change) > WORKLOAD_SPEED_CHANGE
        )
    return {
        "payload_early_kg": mean_or_none(p_early),
        "payload_late_kg": mean_or_none(p_late),
        "payload_change_fraction": payload_change,
        "speed_change_fraction": speed_change,
        "current_change_fraction": change_fraction(peak(c_early), peak(c_late)),
        "operating_demand_changed": changed,
    }


async def torque_analysis(request: TestRequest, context: ToolContext) -> ToolResult:
    names = ("torque_residual_mean_nm", "torque_residual_std_nm")
    window = read_window(request, context)
    if window is None:
        return unavailable(request, names)
    t = np.asarray(window.t_s, dtype=float)
    measured = series(window.measured_torque_nm)
    residual = measured - series(window.expected_torque_nm)
    finite = residual[np.isfinite(residual)]
    magnitude = np.abs(residual)
    early, late = thirds(t, magnitude)
    early_mean = float(early.mean()) if early.size else None
    late_mean = float(late.mean()) if late.size else None
    speed = np.abs(series(window.velocity_rad_s))
    paired = np.isfinite(magnitude) & np.isfinite(speed)
    correlation = None
    if paired.sum() >= 10 and np.std(magnitude[paired]) > 0 and np.std(speed[paired]) > 0:
        correlation = float(np.corrcoef(magnitude[paired], speed[paired])[0, 1])
    workload = workload_profile(window)
    comparable = (
        None
        if workload["operating_demand_changed"] is None
        else not workload["operating_demand_changed"]
    )
    elevated = late_mean is not None and late_mean > ELEVATED_RESIDUAL_NM
    metrics = {
        "torque_residual_mean_nm": number(float(np.abs(finite).mean()) if finite.size else None),
        "torque_residual_std_nm": number(float(finite.std()) if finite.size else None),
        "torque_residual_signed_mean_nm": number(float(finite.mean()) if finite.size else None),
        "torque_residual_early_nm": number(early_mean),
        "torque_residual_late_nm": number(late_mean),
        "torque_residual_change_nm": number(
            late_mean - early_mean if None not in (early_mean, late_mean) else None
        ),
        "residual_speed_correlation": number(correlation, 3),
        "comparable_workload": comparable,
        "unexplained_excess_torque": bool(elevated and comparable)
        if comparable is not None
        else None,
        "torque_valid_fraction": number(valid_fraction(measured), 3),
    }
    summary = (
        f"Mean absolute torque residual {metrics['torque_residual_mean_nm']} N·m "
        f"(early {metrics['torque_residual_early_nm']}, late {metrics['torque_residual_late_nm']}); "
        f"residual-speed correlation {metrics['residual_speed_correlation']}."
    )
    if elevated and comparable is False:
        summary += (
            " Workload changed during the window, so the extra torque is not attributed to wear "
            "without an operating-context comparison."
        )
    elif elevated:
        summary += " Excess torque persists under comparable workload."
    return evidence(request, window, metrics, grade(valid_fraction(measured)), summary)


async def operating_context_check(request: TestRequest, context: ToolContext) -> ToolResult:
    names = ("payload_kg", "velocity_mean_rad_s", "acceleration_mean_rad_s2")
    window = read_window(request, context)
    if window is None:
        return unavailable(request, names)
    payload = series(window.payload_kg)
    profile = workload_profile(window)
    metrics = {
        "payload_kg": number(mean_or_none(payload), 3),
        "velocity_mean_rad_s": number(mean_or_none(np.abs(series(window.velocity_rad_s)))),
        "acceleration_mean_rad_s2": number(
            mean_or_none(np.abs(series(window.acceleration_rad_s2)))
        ),
        "payload_early_kg": number(profile["payload_early_kg"], 3),
        "payload_late_kg": number(profile["payload_late_kg"], 3),
        "payload_change_fraction": number(profile["payload_change_fraction"], 3),
        "speed_change_fraction": number(profile["speed_change_fraction"], 3),
        "current_change_fraction": number(profile["current_change_fraction"], 3),
        "operating_demand_changed": profile["operating_demand_changed"],
    }
    fraction = min(valid_fraction(payload), valid_fraction(series(window.velocity_rad_s)))
    summary = (
        f"Payload {metrics['payload_early_kg']} → {metrics['payload_late_kg']} kg "
        f"({metrics['payload_change_fraction']} change); speed change "
        f"{metrics['speed_change_fraction']}; motor current change "
        f"{metrics['current_change_fraction']}."
    )
    if profile["operating_demand_changed"]:
        summary += " Operating demand changed during the window."
    return evidence(request, window, metrics, grade(fraction), summary)


def longest_flatline(values: np.ndarray) -> int:
    longest = run = 1
    for previous, current in zip(values, values[1:]):
        run = run + 1 if np.isfinite(current) and current == previous else 1
        longest = max(longest, run)
    return longest if values.size else 0


async def sensor_quality_check(request: TestRequest, context: ToolContext) -> ToolResult:
    names = ("missing_fraction", "plausible", "quality_notes")
    window = read_window(request, context)
    if window is None:
        return unavailable(request, names)
    channels = {
        "temperature_c": series(window.temperature_c),
        "measured_torque_nm": series(window.measured_torque_nm),
        "motor_current_a": series(window.motor_current_a),
        "payload_kg": series(window.payload_kg),
        "velocity_rad_s": series(window.velocity_rad_s),
        "vibration_ms2": series(window.vibration_ms2),
    }
    missing = {name: number(1 - valid_fraction(values), 3) for name, values in channels.items()}
    total = sum(values.size for values in channels.values())
    gaps = sum(int((~np.isfinite(values)).sum()) for values in channels.values())
    notes: list[str] = []
    implausible: list[str] = []
    for name, fraction in missing.items():
        if fraction and fraction >= 0.1:
            notes.append(f"{name}: {fraction:.0%} of samples missing.")

    temperature = temperature_profile(window)
    if temperature["implausible_count"]:
        implausible.append("temperature_c")
        notes.append(
            f"temperature_c: {temperature['implausible_count']} values outside "
            f"{TEMPERATURE_RANGE_C[0]:g}..{TEMPERATURE_RANGE_C[1]:g} °C."
        )
    step = temperature["max_step_c_per_s"]
    if step is not None and step > MAX_TEMPERATURE_STEP_C_PER_S:
        implausible.append("temperature_c")
        notes.append(f"temperature_c: step of {step:.1f} °C/s exceeds thermal inertia.")

    workload = workload_profile(window)
    torque = await torque_analysis(request, context)
    residual_change = torque.evidence.metrics.get("torque_residual_change_nm")
    current_change = workload["current_change_fraction"]
    rise = temperature["rise_c"]
    unexplained_heat = (
        rise is not None
        and rise > 5.0
        and current_change is not None
        and current_change < 0.10
        and isinstance(residual_change, float)
        and residual_change < 0.05
        and workload["operating_demand_changed"] is False
    )
    if unexplained_heat:
        implausible.append("temperature_c")
        notes.append(
            f"temperature_c: rose {rise:.1f} °C without a matching rise in current or friction."
        )

    measured, current = channels["measured_torque_nm"], channels["motor_current_a"]
    paired = np.isfinite(measured) & np.isfinite(current)
    agreement = None
    if paired.sum() >= 10 and np.std(measured[paired]) > 0 and np.std(current[paired]) > 0:
        agreement = float(np.corrcoef(measured[paired], current[paired])[0, 1])
        if agreement < 0.9:
            implausible.append("measured_torque_nm")
            notes.append(f"Torque and motor current disagree (correlation {agreement:.2f}).")
    for name, values in channels.items():
        if longest_flatline(values) >= 10:
            implausible.append(name)
            notes.append(f"{name}: at least 10 identical consecutive readings.")
    implausible = sorted(set(implausible))
    metrics = {
        "missing_fraction": number(gaps / total if total else 1.0, 4),
        "plausible": not implausible,
        "quality_notes": notes or ["No missing-data or plausibility issues detected."],
        "missing_fraction_by_channel": missing,
        "implausible_channels": implausible,
        "temperature_max_step_c_per_s": number(step, 3),
        "temperature_rise_c": number(rise, 3),
        "current_change_fraction": number(current_change, 3),
        "torque_current_correlation": number(agreement, 4),
    }
    summary = (
        "Signals are plausible"
        if not implausible
        else f"Implausible readings in {', '.join(implausible)}"
    ) + f"; {metrics['missing_fraction']:.1%} of samples missing overall."
    quality = "missing" if total == 0 or gaps / total > 0.5 else "good"
    return evidence(request, window, metrics, quality, summary)
