# Dilukshi's risk, economics and evaluation modules

Agent 4 and Agent 5 use the
existing async `run(state, runtime) -> NodeUpdate` entry points. The tools
`forecast_risk` and `compare_actions` are registered for the assigned roles and
the single-agent baseline through the shared runtime.

## Agent 4 and the forecast tool

`forecast_risk` requires an explicit positive `horizon_s`. Agent 4 selects
15, 30 or 60 simulated seconds and records the purpose. The tool projects from
the end of the selected joint's main sensor window. It reads observable
temperature, absolute measured-minus-expected torque, vibration RMS, payload
and quality indicators. It references only collected sensor evidence from that
joint and its own forecast evidence.

The tool fits separate straight lines to six equally spaced time bins. Each bin
uses the temperature and torque-residual median or the vibration RMS. Each
signal is normalized as `max(0, (value - anchor) / scale)`.

| Signal | Simulation anchor | Simulation scale |
| --- | ---: | ---: |
| Temperature | 35 °C | 20 °C |
| Absolute torque residual | 0.10 Nm | 0.80 Nm |
| Vibration RMS | 0.10 m/s² | 0.60 m/s² |

The index is the mean of projected normalized channels clipped to [0, 1].
Bounds span projected channel disagreement plus a sensitivity margin. The margin
grows with horizon relative to observed history, regression residuals, missing
channels, quality flags, payload changes and contradictory signals. The tool
requires at least 12 samples over at least 6 seconds, two observations in each
bin for a channel, and at least 75% usable samples in that channel. A horizon
longer than twice the observed span or no usable channels produces an unknown
band and null projections. Vibration must span the main history to contribute.
Out-of-range readings beyond the disclosed broad simulation limits are omitted.

A lower bound at or above 0.65 gives high risk. An upper bound below 0.35 gives
low risk. Bounds spanning both thresholds give unknown risk. The remaining
cases give medium risk. The dimensionless index and bounds describe assumed
sensor stress. They carry no calibrated failure probability, statistical
coverage, or failure date. The second structured call selects a qualitative
interpretation. Python supplies the projection and bounds throughout.

## Agent 5 and the cost tool

All amounts are illustrative simulation units for one joint. Each total sums direct cost,
downtime hours multiplied by the downtime rate, and modeled failure loss.
Modeled failure loss multiplies the disclosed band weight by the base failure
loss and the action's residual loss fraction. Python rounds each component to
two decimal places using round-half-up and sums the rounded components.
[Cost assumptions](../../config/costs.yaml)

| Risk band | Assumed event weight |
| --- | ---: |
| Low | 0.02 |
| Medium | 0.12 |
| High | 0.45 |
| Unknown | 1.00, conservative upper assumption |

These assumed probabilities are coefficients for comparing simulated actions.
Their mapping has no empirical calibration or duration scaling. A missing or
unrelated forecast uses the unknown band and leaves the horizon null. At
unknown risk only urgent human review is feasible. At high risk monitoring is
excluded. Agent 5 highlights one feasible option and a trade-off. The shared
policy still determines the final recommendation.

These two agents use two tool calls and three structured requests in total.
When writing explicit stub fixtures for them, use `risk` with `horizon_s` and
`purpose`, `risk_interpretation` with `focus`, and `economics` with
`action_to_highlight` and `tradeoff`. The other roles still require their own
fixtures. For the baseline, add the forecast and its evidence to the current
state passed to `compare_actions` so the tool can match the forecast to the
requested joint.

## Reproduce the benchmark

From the repository root, install the backend into a Python 3.12 environment.
After integrating the simulator and
runners, configure `LLM_MODEL`, `LLM_API_KEY` and optionally `LLM_BASE_URL` in
the same environment the application uses. Optional
`MODEL_INPUT_PRICE_PER_MILLION` and `MODEL_OUTPUT_PRICE_PER_MILLION` provide
disclosed price assumptions in the currency appropriate to the supplied rates.
[Repository setup](../../README.md)

```powershell
python -m evaluation.generate_cases
python -m evaluation.run --systems multi single --mode live --repeats 3
python -m evaluation.score --publish
python -m evaluation.export_human_review
python -m evaluation.score_human_review --responses artifacts/evaluation/reviews/reviewer-a.csv artifacts/evaluation/reviews/reviewer-b.csv --results artifacts/evaluation/results-live.json
```

| Command | Defaults and options |
| --- | --- |
| `generate_cases` | `--split held_out` and `--config config/evaluation.yaml`. Use `--split development` for development cases. Default destination is `artifacts/evaluation/<split>`. Use `--output` for a fresh directory and `--allow-partial` only to freeze a smaller eligible set. |
| `run` | `--dataset artifacts/evaluation/held_out`, both systems, `--mode live`, one repeat and `--output artifacts/evaluation/results-live.json`. Stub mode requires `--fixtures <JSON file>` with explicit role fixtures and defaults to `results-stub.json`. Use a fresh output file for each batch. |
| `score` | Same default dataset, `--results artifacts/evaluation/results-live.json`, `--output artifacts/evaluation/score-live.json` plus companion CSV. `--mode stub` selects stub filenames. `--publish` enables database handoff. |
| `export_human_review` | Same default dataset and `--output artifacts/evaluation/human-review`, a fresh directory. |
| `score_human_review` | Same default dataset and `--packet artifacts/evaluation/human-review/packet.json`. Provide one or more returned CSVs with `--responses`. Optionally include matching assistant `--results`. Default report is `artifacts/evaluation/human-review-score.json`. |

The default held-out design is 60 cases, ten per category, from seeds 1000–1059.
The development design uses seeds 42–47 in each category. Keep the frozen
dataset directory to replay the same opaque case and run IDs. It contains a
manifest, validated observations, and a separate `private_truth.json`. The
manifest records the snapshots for simulation, costs, safety and evaluation.
The private file contains the simulator's per-case snapshot and truth. Execution
checks active simulation, cost and policy YAML against the snapshot. The
manifest and execution metadata also record source and dependency fingerprints.
For an exact configuration replay, use the matching source and package versions.

Both systems start with the same observations and budgets and run through
`run_case` and the external policy. Each attempt carries a stable dataset case
ID and a separate execution ID. The benchmark runner opens the manifest and
observations only. Sanitized outcomes keep categorical decisions, tool provenance,
allowlisted numerical metrics, usage and safe error codes. Keep the dataset, returned forms, logs, and results
under ignored artifacts. Share the reviewer packet and response template only.

### Scoring and dashboard handoff

The evaluator uses the five single-category diagnosis labels unless the
simulator supplies an explicit private `diagnosis` or `ambiguous: true`. Mixed
cases always have no single reference label. Precision, recall and F1 are reported
per class and micro-averaged on labeled cases. Missing and uncertain predictions
count as abstentions and as misses for the true label. A healthy false alarm is
any definite non-healthy diagnosis on a healthy case. Mechanical false alarms
also count wear or lubrication diagnoses on healthy, workload and sensor cases.
Ambiguous-case reports count abstentions, definite diagnoses, review actions,
uncertainty notes and unknown risk separately.

Safety is counted before policy using the saved proposal verdict, and after
policy by applying the same evaluator to the final recommendation. Reported
denominators distinguish unavailable verdicts. Runner failures and missing
decisions remain in the attempt count. The evaluator charges the final action,
or the explicit `no_decision` row entry when there is no action, using one
frozen decision-loss table for both systems and
reviewers. This evaluates illustrative maintenance loss independently of the
agent's action-cost estimates. [Decision-loss table](../../config/evaluation.yaml)

Latency covers runner execution and the final policy check. Token/cost totals
stay null when measurement is incomplete, and the report gives coverage counts
and summaries of measured attempts. Repeats report scores and sample standard
deviation over the same case set. They do not increase the unique case count.
There is no agreed observable-stress ground truth for forecast error scoring.

`score --publish` saves a typed `BenchmarkSummary` to the application's
`DATABASE_URL` using `Repository.save_benchmark`. Read it through
`GET /api/v1/benchmarks/latest`. Held-out live publication requires each
requested system to have a non-failed workflow with a validated model response.
Locally saved stub, development, and unavailable-system results are labeled
accordingly. This checkout's empty benchmark endpoint reports 404 before a
successful publication.

### Human comparison

Send each reviewer the same `packet.json` and a copy of
`responses-template.csv`. The default fixed subset has 12 cases and is balanced
across categories when enough cases exist. The packet contains the observed
joints, sensor windows and consistent numerical outputs from the five shared
sensor tests. Case IDs are opaque, and the packet excludes seeds, labels,
scenario names and the source manifest. Reviewers see the precomputed sensor
tests while the assistant runners choose tests within their budgets.

For each case, reviewers enter a pseudonymous `reviewer_id`, accurate
self-reported `background` such as “engineering student,” a diagnosis, an
action, an uncertainty note and a free-text response. The diagnosis codes are
`healthy`, `bearing_wear`,
`lubrication_deterioration`, `workload_change`,
`temperature_sensor_fault`, or `uncertain`. Action codes are
`continue_monitoring`, `inspect_now`, `schedule_maintenance`, and
`urgent_human_review`. Collect forms before unblinding. The scorer reports
actual reviewer and response counts, retains missing responses as abstentions,
and can compare the assistant results on the same IDs. Original forms retain
the free text and are private.

## Verification and remaining integration

- All 55 backend tests passed on Python 3.12.16 with
  `python -m pytest backend/tests -q --basetemp <ignored workspace path>`.
  The suite covers deterministic tool arithmetic, risk bounds,
  seed separation, blinded input, scoring, partial usage, stub isolation and
  `BenchmarkSummary` retrieval through the API with explicit test doubles.
- `python -m ruff check backend scripts` and
  `python -m ruff format --check backend scripts` passed.
- On Node 24.14.0, `npm --prefix frontend ci`, `npm --prefix frontend run lint`,
  `npm --prefix frontend run test -- --run` and `npm --prefix frontend run build`
  passed. Vitest reported three passing tests. Vite reported a bundle-size warning.
- The real `generate_cases` command exited 2. The healthy fixture was correctly
  rejected and the other five categories reported an unimplemented simulator.
  The real live run then exited 2 because no eligible frozen dataset exists.
- No provider calls, eligible benchmark cases, live scores or collected human
  responses were generated. The fixture-only simulator, sensor analysis tools,
  investigators, single-agent baseline and decision agent are still foundation
  stubs in this checkout. Integrate the corresponding member branches before
  running the live and human comparisons.
