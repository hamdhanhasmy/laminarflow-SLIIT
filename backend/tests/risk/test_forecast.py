import pytest

from app.core.config import Settings
from app.core.contracts import Evidence, FleetSnapshot, JointSummary, Selection, SensorWindow
from app.core.contracts import TestRequest as Request
from app.core.errors import AppError
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime, ToolContext
from app.modules.risk import agent
from app.modules.risk.forecast import forecast_risk


def window(samples=61, *, decline=False, missing=False):
    times = list(range(samples))
    ramp = [35 + 0.1 * time for time in times]
    torque = [3.1 + (0.24 - 0.004 * time if decline else 0.004 * time) for time in times]
    return SensorWindow(
        run_id="run",
        robot_id="R1",
        joint_id="J1",
        t_s=times,
        position_rad=[0] * samples,
        velocity_rad_s=[0] * samples,
        acceleration_rad_s2=[0] * samples,
        payload_kg=[2] * samples,
        expected_torque_nm=[3] * samples,
        measured_torque_nm=[None] * samples if missing else torque,
        motor_current_a=[2] * samples,
        temperature_c=[None] * samples if missing else ramp,
        vibration_t_s=times,
        vibration_ms2=[None] * samples if missing else [0.1 + 0.003 * t for t in times],
    )


def state_for(window):
    from app.core.contracts import Budgets, utc_now

    return {
        "selection": Selection(
            robot_id="R1", joint_id="J1", priority_score=0.5, rationale="Trend."
        ),
        "fleet": FleetSnapshot(
            run_id=window.run_id,
            observed_at=utc_now(),
            fixture_only=False,
            joints=[
                JointSummary(
                    robot_id="R1",
                    joint_id="J1",
                    temperature_mean_c=35,
                    vibration_rms_ms2=0.1,
                    torque_residual_mean_nm=0.1,
                    payload_kg=2,
                    production_priority=0.5,
                )
            ],
        ),
        "evidence": [],
        "budgets": Budgets(),
    }


async def forecast(window, horizon=30, evidence=()):
    state = state_for(window)
    state["evidence"] = list(evidence)
    return await forecast_risk(
        Request(
            tool_name="forecast_risk",
            robot_id="R1",
            joint_id="J1",
            parameters={"horizon_s": horizon},
            reason="Project visible trends.",
        ),
        ToolContext(state, lambda *_: window),
    )


@pytest.mark.asyncio
async def test_projection_matches_linear_normalized_signals():
    short = (await forecast(window(), 15)).risk
    long = (await forecast(window(), 30)).risk
    assert short.projected_degradation == pytest.approx(0.375, abs=0.003)
    assert long.projected_degradation == pytest.approx(0.45, abs=0.003)
    assert long.lower_bound <= long.projected_degradation <= long.upper_bound
    assert long.upper_bound - long.lower_bound > short.upper_bound - short.lower_bound
    assert long.horizon_s == 30


@pytest.mark.asyncio
async def test_single_channel_deterioration_is_not_treated_as_conflict():
    flat = window()
    times = flat.t_s
    rising = flat.model_copy(
        update={
            "temperature_c": [35.0] * len(times),
            "vibration_ms2": [0.1] * len(times),
            "measured_torque_nm": [3.1 + 0.012 * time for time in times],
        }
    )
    result = await forecast(rising)
    assert result.evidence.metrics["leading_channel"] == "torque"
    assert result.risk.risk_band in {"medium", "high"}
    assert "Sensor trends disagree, increasing uncertainty." not in result.risk.assumptions
    projections = result.evidence.metrics["channel_projections"]
    leading = min(1.0, max(projections.values()))
    assert result.risk.projected_degradation == pytest.approx(leading, abs=1e-3)


@pytest.mark.asyncio
async def test_conflicting_and_suspect_input_widens_bounds():
    nominal = (await forecast(window())).risk
    conflict = (await forecast(window(decline=True))).risk
    evidence = Evidence(
        tool_name="thermal_analysis",
        robot_id="R1",
        joint_id="J1",
        quality="suspect",
        source_window="t_s=0..60",
        summary="Sensor flags were present.",
    )
    suspect = await forecast(window(), evidence=[evidence])
    assert conflict.upper_bound - conflict.lower_bound > nominal.upper_bound - nominal.lower_bound
    assert conflict.risk_band == "unknown"
    assert (
        suspect.risk.upper_bound - suspect.risk.lower_bound
        > nominal.upper_bound - nominal.lower_bound
    )
    assert suspect.risk.evidence_ids == [evidence.id, suspect.evidence.id]
    assert "temperature" not in suspect.evidence.metrics["usable_channels"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data,horizon", [(window(8), 15), (window(missing=True), 30), (window(), 121)]
)
async def test_insufficient_history_returns_unknown_with_nulls(data, horizon):
    result = await forecast(data, horizon)
    assert result.risk.risk_band == "unknown"
    assert result.risk.projected_degradation is None
    assert result.risk.lower_bound is None and result.risk.upper_bound is None
    assert result.evidence.quality == "missing"


@pytest.mark.asyncio
@pytest.mark.parametrize("horizon", [False, 0, -1, "30", None])
async def test_horizon_must_be_explicit_and_positive(horizon):
    with pytest.raises(AppError, match="positive horizon_s"):
        await forecast(window(), horizon)


@pytest.mark.asyncio
async def test_agent_uses_real_tool_and_preserves_its_numbers():
    data = window()
    state = state_for(data)
    settings = Settings(llm_mode="stub")
    model = ModelAdapter(
        settings,
        fixtures={
            "risk": {"horizon_s": 30, "purpose": "short_monitoring_window"},
            "risk_interpretation": {"focus": "bounds"},
        },
    )
    runtime = AgentRuntime(settings, "case", lambda *_: data, model=model)
    result = await agent.run(state, runtime)
    assert result["risk"].projected_degradation == (await forecast(data)).risk.projected_degradation
    assert "sensitivity bounds" in result["evidence"][0].summary
    assert result["risk"].evidence_ids == [result["evidence"][0].id]
    assert runtime.usage.tool_calls == 1
    assert runtime.usage.model_requests == 2
