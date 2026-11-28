# Integration contracts v1.0

Full request/response fields are generated in [openapi.json](openapi.json).
Python DTOs are in `backend/app/core/contracts.py`. Do not invent parallel models
in modules or hand-maintain frontend copies.

## Conventions

- snake_case JSON; generated UUID strings for run/case/evidence IDs; R1-R3 and J1-J3.
- UTC timestamps on newly created records; frontend renders local time.
- SI units in field names; unavailable values are null with quality flags.
- Public/agent DTOs reject extra keys and nonfinite typed numerical fields.
- `schema_version=1.0`; API prefix `/api/v1`.
- Confidence is uncalibrated; a risk band is not a probability.
- Hidden truth/scenario is never agent-visible. A run seed can be public; agents
  still do not receive private generation configuration.

## HTTP endpoints

| Method | Path | Input / output |
| --- | --- | --- |
| GET | `/health` | HealthResponse, mode and foundation flag |
| GET | `/api/v1/scenarios` | ScenarioSummary[]; implemented flag |
| POST | `/api/v1/runs` | CreateRunRequest -> 201 RunSummary |
| GET | `/api/v1/runs/{run_id}/fleet` | FleetSnapshot |
| GET | `/api/v1/runs/{run_id}/joints/{robot_id}/{joint_id}/sensors` | SensorWindow |
| POST | `/api/v1/cases` | CreateCaseRequest -> 202 CaseSummary |
| GET | `/api/v1/cases/{case_id}` | CaseDetail |
| GET | `/api/v1/cases/{case_id}/events?after_seq=0` | AgentEvent[], ascending sequence |
| POST | `/api/v1/cases/{case_id}/reviews` | ReviewRequest -> 201 Review |
| GET | `/api/v1/cases/{case_id}/reviews` | Review[] |
| GET | `/api/v1/benchmarks/latest` | BenchmarkSummary or 404 |

Successful responses are direct typed objects/arrays. Errors use
`{"code":"not_found","message":"Case not found","details":[]}`.
Unknown resources -> 404; invalid lifecycle -> 409; invalid input -> 422;
unfinished feature -> 501. Validation errors omit submitted values.

Examples:

```json
{"scenario":"healthy","seed":42}
```

```json
{"run_id":"replace-with-returned-run-id","system":"multi"}
```

```json
{"decision":"defer","reason":"Waiting for implemented tools","reviewer_name":"Pubudini"}
```

An investigation may be completed while its human review is still awaiting_review.
Allowed investigation states: queued, investigating, completed, needs_human_review,
failed. Review states: awaiting_review, approved, deferred, rejected.
Only completed/needs_human_review investigations accept review records.
Approving a review records a human judgment; it never authorizes a machine command.

## Agent entry points

```python
async def run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate: ...
```

Stable import paths:

```text
app.modules.fleet.agent.run
app.modules.investigation.planner.run
app.modules.investigation.investigator.run
app.modules.risk.agent.run
app.modules.economics.agent.run
app.modules.decision.agent.run
```

Return only changed fields. `evidence` appends unique IDs; `hypotheses` replaces the
current candidate list; `requested_tests` replaces the pending queue. Agent 3 sets
`investigation_complete`; the tool node increments `investigation_round` after a
pass. The initial pass is 1; rounds 2 and 3 are the two permitted follow-ups.
Agent 6 returns `proposal`, not a policy-approved final decision.

Use `runtime.emit(role, event_type, summary, evidence_ids)` for event numbering.
Do not fabricate event sequences. Use `runtime.structured(role, instructions,
inputs, OutputModel)` with JSON-serializable, agent-safe inputs. Serialize DTOs
with `model_dump(mode="json")` before passing them as input dictionaries.

The graph validates patch fields, selected joints, and cited evidence IDs. It does
not prove an agent's interpretation is correct; module tests and evaluation must.

## Numerical tool boundary

```python
async def tool(request: TestRequest, context: ToolContext) -> ToolResult: ...
await runtime.run_tool(request, state, role="planner")
```

ToolContext includes AgentState and `sensor_reader(robot_id, joint_id)`, never ORM
sessions or hidden truth. Result evidence must match the requested tool and joint.

| Tool | Owner | Allowed role | Intended metric names / output |
| --- | --- | --- | --- |
| thermal_analysis | Chathumini | planner | temperature_mean_c, temperature_slope_c_per_s |
| vibration_analysis | Chathumini | planner | vibration_rms_ms2, peak_frequency_hz |
| torque_analysis | Chathumini | planner | torque_residual_mean_nm, torque_residual_std_nm |
| operating_context_check | Chathumini | planner | payload_kg, velocity_mean_rad_s, acceleration_mean_rad_s2 |
| sensor_quality_check | Chathumini | planner | missing_fraction, plausible, quality_notes |
| forecast_risk | Dilukshi | risk | typed ToolResult.risk; explicit horizon_s parameter |
| compare_actions | Dilukshi | economics | typed ToolResult.action_costs |

`single` has the union of the same tools. Investigator/decision roles must request
evidence through the planned workflow, not bypass their permissions.
Metrics are JSON values so owners can add optional numerical features without
changing DTO fields; retain the agreed names above and document additions.

Example request:

```json
{"tool_name":"thermal_analysis","robot_id":"R1","joint_id":"J1","parameters":{},"reason":"Check whether heat supports the vibration anomaly"}
```

Evidence quality is good, suspect, or missing. `source_window` is an explicit
description such as `t_s=0..59`. Tools must not put fault labels in metrics.

## Simulator / runner / policy entry points

```python
create_run(request: CreateRunRequest) -> GeneratedRun
get_fleet(run_id: str, observations: dict) -> FleetSnapshot
get_sensor_window(run_id: str, observations: dict,
                  robot_id: str, joint_id: str) -> SensorWindow
async run_case(state: AgentState, runtime: AgentRuntime) -> AgentState
async run_single_case(state: AgentState, runtime: AgentRuntime) -> NodeUpdate
evaluate(state: AgentState) -> SafetyDecision
```

GeneratedRun contains `summary`, agent-safe `observations`, private `ground_truth`,
and `config_snapshot`. Preserve its storage format: fleet plus windows keyed by
`R1/J1`, etc. The service only knows these interfaces.

`run_case` dispatches the correct system and applies identical external policy.
The baseline returns a validated NodeUpdate and must set investigation_complete
when justified; it must not invoke the multi-role graph.

## Persistence

`Repository` exposes save_run/get_run/get_observations, save_case/get_case,
append_event/get_events, add_review/get_reviews, recover_interrupted,
save_benchmark/latest_benchmark, plus evaluator-only get_evaluation_truth.
Store JSON-mode DTOs, not Python objects. No database files enter Git.

Tables: runs, cases, events, reviews, benchmark_runs. runs separates observations,
truth, and config; cases stores public state and usage; events has unique case/seq;
reviews is append-only history. Schema changes require an explicit migration plan
or a clearly documented disposable-development-database reset, never silent deletion.

## Regeneration

```powershell
python scripts/export_openapi.py
npm --prefix frontend run generate-api
```

Commit both generated files with any coordinated DTO/route change.
