# Chathumini: fleet, simulation, sensor tools, Agent 1

Developed on `feat/chathumini-fleet` (implemented by Hamdhan while coordinating the final
integration). Owns the scenario simulator, the five numerical sensor tools, the Fleet
Selector, and `config/simulation.yaml`. Frozen interfaces are unchanged: `GeneratedRun`,
`create_run`, `get_fleet`, `get_sensor_window`, the stored `fleet` + `windows["R1/J1"]`
format, and the tool signatures.

All values are illustrative simulation assumptions with no industrial validity.

## Simulator

`create_run(CreateRunRequest)` builds 3 robots × 3 joints from a local generator seeded
with `SeedSequence([seed, scenario_index])`. No global random state is used.

- **Main channels**: 60 samples at 1 Hz: position, velocity, acceleration, payload,
  expected and measured torque, motor current, temperature.
- **Vibration**: 8 bursts of 64 samples at 128 Hz spread across the 60 s window, so both
  trends and spectra are observable.
- **Joint model**: `expected = I·acc + b·vel + c·tanh(vel/0.05) + g·payload·cos(pos)`. The
  controller's expected torque uses the *measured* payload, so workload changes are
  largely explained. Current is torque divided by a torque constant. Temperature follows a
  first-order lag towards a target driven by resistive heating (current²) plus fault heat.

| Scenario | Location | Observable signature |
| --- | --- | --- |
| healthy | none | noise only |
| bearing_wear | one joint | growing friction residual (velocity-sign), defect vibration 34–42 Hz, mild heat |
| lubrication_deterioration | one joint | growing viscous residual (scales with speed), strong heat, broadband vibration |
| workload_change | all three joints of one arm | payload +70–120 %, speed +10–30 % from 10–30 s; heat and torque rise, residual stays small |
| temperature_sensor_fault | one joint | reported temperature drifts 10–25 °C with spikes and dropouts; true heat, torque, vibration normal |
| mixed_uncertain | one joint (+ arm for workload) | two of the four faults at 30–50 % strength |

Every run also has **distractors**: one steadily warmer joint (+1.5–3 °C, no trend) and
1–3 joints with benign 1–4 % data gaps on a random channel. The acquisition layer adds a
quality flag `<channel>_samples_missing` only when ≥ 10 % of a channel is missing.

**Private answers**: `ground_truth` holds `scenario`, `diagnosis` (null for mixed),
`ambiguous`, `fault_location`, `affected_joints`, `components`, distractors, and sampled
effect parameters. `config_snapshot` holds the generator, seed, scenario, and full config.
Neither enters observations. Tests check that every run passes the evaluator's own
`ObservationCase` blinding validator. Runs are `fixture_only: false` and
`eligible_for_benchmark: true`.

## Sensor tools

Each tool reads the joint through `context.sensor_reader`, grades its own evidence
(`good` / `suspect` / `missing`) and reports `source_window` as `t_s=0..59`. Early and
late values compare the first and last thirds of the window.

| Tool | Agreed metrics | Additional metrics |
| --- | --- | --- |
| thermal_analysis | `temperature_mean_c`, `temperature_slope_c_per_s` (Theil–Sen) | `temperature_rise_c`, `temperature_max_c`, `temperature_valid_fraction`, `temperature_out_of_range_count`, `temperature_max_step_c_per_s` |
| vibration_analysis | `vibration_rms_ms2`, `peak_frequency_hz` (≥ 2 Hz, Hann-windowed burst spectra) | `late_peak_frequency_hz`, `vibration_rms_early_ms2`, `vibration_rms_late_ms2`, `vibration_rms_change_fraction`, `high_band_energy_fraction` (> 25 Hz), `crest_factor`, `usable_bursts`, `vibration_valid_fraction` |
| torque_analysis | `torque_residual_mean_nm` (mean **absolute** measured − expected), `torque_residual_std_nm` | `torque_residual_signed_mean_nm`, `torque_residual_early_nm`, `torque_residual_late_nm`, `torque_residual_change_nm`, `residual_speed_correlation`, `comparable_workload`, `unexplained_excess_torque`, `torque_valid_fraction` |
| operating_context_check | `payload_kg`, `velocity_mean_rad_s`, `acceleration_mean_rad_s2` | `payload_early_kg`, `payload_late_kg`, `payload_change_fraction`, `speed_change_fraction`, `current_change_fraction`, `operating_demand_changed` |
| sensor_quality_check | `missing_fraction`, `plausible`, `quality_notes` | `missing_fraction_by_channel`, `implausible_channels`, `temperature_max_step_c_per_s`, `temperature_rise_c`, `current_change_fraction`, `torque_current_correlation` |

Key rules:

- **Workload before wear**: `operating_demand_changed` is true when payload changes by more
  than 15 % or peak speed by more than 20 % between thirds. Peak (95th percentile) speed
  and current are used so the result does not depend on where the motion cycle starts.
  `unexplained_excess_torque` is true only when the late residual exceeds 0.10 N·m
  **and** workload is comparable.
- **Implausible temperature**: values outside −40..150 °C, steps above 5 °C/s, or a rise
  of more than 5 °C without a matching current, friction, or workload change.
- Other plausibility checks: torque–current correlation below 0.9, and 10 or more
  identical consecutive readings.
- Missing samples stay null. A channel below 50 % valid is `missing`; below 90 % is `suspect`.
- Metric names contain no scenario label. `operating_demand_changed` replaced an earlier
  name that contained the `workload_change` label.

## Agent 1: Fleet Selector

A deterministic screen ranks all nine joints:

- **Robust z-score** above the fleet median for temperature, vibration, and torque
  residual. The spread is the larger of 1.4826·MAD and a floor (1 °C, 0.02 m/s², 0.03 N·m).
- `anomaly = √Σ z² + 1 per missing metric + 0.5 if quality-flagged`.
- `priority_score = 0.8·(1 − e^(−anomaly/3)) + 0.2·production_priority`.

The model receives the top three candidates and the formula. It chooses one and writes
the rationale through `runtime.structured("fleet", ...)`. A choice outside the shortlist
is rejected. `priority_score` and `supporting_metrics` (metrics, anomaly, z-scores) come
from the screen, not from the model.

## Measured behaviour (seeded simulation checks, not model performance)

Probes over 40 seeds per scenario:

- **Screen shortlist** contains the faulty joint (or an affected arm joint) in **40/40**
  runs for every fault scenario. It ranks first in 40/40 for wear, lubrication, and sensor
  faults, 32/40 for workload changes, and 38/40 for mixed runs.
- **`sensor_quality_check` false alarms**: 0 of 1,440 joints across healthy, wear,
  lubrication, and workload runs. It detects every injected temperature-sensor fault
  (40/40, plus 19/19 inside mixed runs).
- **`operating_demand_changed`**: 0 of 1,080 joints in healthy, wear, and lubrication runs;
  120/120 affected joints in workload runs.
- `python -m evaluation.generate_cases --split development` now freezes all 36 cases with
  no unavailable scenarios and no labels in `observations.json`.

## Checks run

```powershell
python -m pytest backend/tests -q          # 166 passed
python -m ruff check backend scripts       # passed
python -m ruff format --check backend scripts
```

`backend/tests/fleet/test_end_to_end.py` runs full API cases on real simulated data with
every module live. Only model replies are replaced by a rule-based double. The workload
case triggers an operating-context follow-up and avoids repair advice; the sensor-fault
case checks sensor quality. This shows wiring, not LLM quality.

## Handoff notes

- `tests/api/test_lifecycle.py` changed with this feature: runs are no longer fixtures,
  and the old "non-healthy scenarios return 501" test now asserts that all six scenarios
  create runs and unknown ones return 422.
- **Open integration issue (risk module)**: `forecast_risk` treats channels rising by
  different amounts as "Sensor trends disagree" and widens bounds to 0–1, so clear wear and
  lubrication runs forecast `unknown`. Only human review is then costed as feasible, so
  real faults never receive maintenance advice. Needs a decision with Dilukshi; see the PR
  discussion.
- No live model has been run against these scenarios.
