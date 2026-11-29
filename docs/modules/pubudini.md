# Pubudini: decision, policy, application, and dashboard

Developed on `feat/pubudini-decision-app` (implemented by Hamdhan while Pubudini was
unavailable). Owns Agent 6, the external safety policy, `ApplicationService`, the
dashboard, and `config/safety.yaml`. Shared contracts, routes, the database schema, the
API client, and generated types are unchanged.

## Agent 6: decision proposal

`app.modules.decision.agent.run` sends the selected joint's evidence, ranked hypotheses,
risk, and action costs to `runtime.structured("decision", ...)` and returns only
`{"proposal": Recommendation}`.

- The model chooses the diagnosis, action, rationale, cited evidence, notes, and alternatives.
- Citations to evidence not collected for the selected joint are rejected
  (`invalid_evidence_reference`). Duplicate citations and alternatives are removed.
- Python appends uncertainty notes computed from state: a close runner-up hypothesis,
  contradicting evidence, suspect or missing evidence, unknown or missing risk, no
  feasible cost option. These never depend on model prose.
- Stub mode needs an explicit `decision` fixture. Without one it raises `ModuleNotImplemented`.

## External safety policy

`app.modules.decision.policy.evaluate(state)` is deterministic Python run by the shared
runner for both `multi` and `single`. It never trusts the proposal. The original proposal,
`safety` verdict, and final `recommendation` are stored separately. When blocked, the
final recommendation is urgent human review with the policy reasons as uncertainty notes.

Urgent human review is always allowed (it only fails on invented citations). Any other
action must pass every rule. Thresholds live in `config/safety.yaml`. They are
**simulation assumptions, not industrial limits**.

| Rule ID | Blocks a non-review action when |
| --- | --- |
| `unknown_evidence_reference` | cites evidence that was never collected (applies to every action) |
| `workflow_errors` | the case recorded errors |
| `uncertain_diagnosis` | diagnosis is `uncertain` |
| `missing_evidence` / `wrong_joint_evidence` | no citations, or citations from another joint |
| `no_good_evidence` / `poor_evidence` | no good cited record, or more than 50% suspect/missing |
| `missing_hypotheses` / `diagnosis_not_leading` | no comparison, or the diagnosis is not the top-ranked cause |
| `weak_leading_hypothesis` / `ambiguous_hypotheses` | lead below 0.4, or within 0.1 of the runner-up |
| `conflicting_evidence` | good contradicting evidence exceeds half the good supporting evidence for the diagnosis |
| `missing_risk` / `unknown_risk` | no forecast, or band `unknown` |
| `high_risk_monitoring` / `critical_bound_monitoring` | monitoring with a `high`/`unknown` band, or upper bound ≥ 0.8 |
| `missing_costs` / `infeasible_action` | no cost comparison, or the action is not feasible in it |

The config loader refuses unsafe settings: `physical_actions_enabled` must be false,
`simulation_only` true, and `unknown` must block monitoring. Confidence values are the
investigator's uncalibrated ranking scores, not probabilities.

## Application service

- Scenario flags are probed from the simulator once per process. A scenario becomes
  `implemented` automatically when Chathumini's generator supports it.
- `POST /cases` returns 202 immediately; `investigate` runs as a FastAPI background task.
  One asyncio lock serializes investigations; each repository call is a short transaction,
  so none is held open across model calls.
- Events persist as they are emitted (`runtime.emit` → `append_event`) and are read
  incrementally with `?after_seq=`.
- A case that is not `queued` is never rerun. A failure outside the runner marks the case
  `failed` with a safe message (no internal details) instead of leaving it `investigating`.
- On restart, the repository marks `queued`/`investigating` cases `failed` with a retry note.
  Failed cases cannot be reviewed (409); unknown resources return structured 404s.
- Final status is `completed` only when the policy allows a non-review action on a
  non-uncertain diagnosis; otherwise `needs_human_review`.

## Dashboard

- Header always shows **Simulated data**, **Stub mode / Live model**, and **Wiring fixture**
  when applicable. A banner states that no robot command is ever sent.
- Fleet: scenario and seed selection (unimplemented scenarios disabled), all nine joints
  with temperature, vibration, torque residual, payload, priority, and quality flags.
  The case's selected joint is highlighted with its prioritization rationale.
- Sensor charts per joint: temperature, vibration, measured and expected torque, payload,
  and velocity (separate panels, no dual axes), each with a hover tooltip and a table view.
- Investigation: status and failure/review callouts, the selected joint with charts, an
  incrementally polled timeline, hypotheses with linked supporting/contradicting evidence,
  evidence cards with metrics and quality, risk band with horizon and bounds, a cost table
  with stacked breakdown, proposal → policy → final recommendation, usage (unmeasured
  tokens shown as "not measured", never zero), and the review form and history.
- Live investigation view, derived only from recorded workflow events:
  - **Agent pipeline**: each role (and the numerical tools and safety gate) shows waiting,
    working, done, or stopped; the follow-up loop lights up when the investigator returns
    to the planner. Elapsed time and model/tool calls count live; tokens and cost appear
    when the run finishes, because usage is saved with the case record.
  - **Agent conversation**: each role's real output (selection, plan, assessment,
    interpretations, proposal), tool calls with their evidence handle (E1, E2, ... in
    collection order, as the agents cite them), handoffs, normalization notes, and failures.
    Text that arrives during a run is revealed as it lands; nothing is delayed or invented.
  - **Evidence so far** replaces the record panels while the run is in progress, since the
    full record (hypotheses, risk, costs) is stored only when the run ends.
  - **Safety gate checklist**: every policy rule with passed, blocked, or not applicable.
    Blocked rules come only from the backend's `applied_rule_ids`; the plain-language
    catalog in `src/lib/policy.ts` mirrors `policy.py` and must be updated with it.
    Unknown rule IDs are still shown as blocked.
- Evaluation: the saved `BenchmarkSummary` compared per system, with an explicit
  "not a performance claim" badge unless the run is live and held-out. Empty and error
  states are distinct.
- React only formats backend values. There are no diagnosis, forecast, or cost formulas.
  Test fixtures live in `src/test/fixtures.ts` and are never imported by app code.
- Chart colors were checked with the dataviz palette validator against the panel surface
  `#111d31`. Status colors always pair with an icon and a text label.

## Checks run

```powershell
python -m pytest backend/tests -q          # 119 passed
python -m ruff check backend scripts       # passed
python -m ruff format --check backend scripts
npm --prefix frontend run lint             # passed
npm --prefix frontend run test -- --run    # 12 passed
npm --prefix frontend run build            # passed (chunk-size warning from Recharts)
```

`backend/tests/api/test_application.py` drives a full case over HTTP with real planner,
investigator, risk, economics, decision, forecast, cost, and policy code. Only model
replies and Chathumini's unfinished fleet selector and sensor tools are scripted. It
verifies integration only, not diagnostic performance.

## Remaining integration issues

- **Chathumini's fleet selector, sensor tools, and fault scenarios are not implemented.**
  Until they land, every real case stops at the Fleet Selector and requests human review.
- A live end-to-end run needs `LLM_MODE=live`, `LLM_MODEL`, and `LLM_API_KEY`; no live
  model call has been made.
- The single-agent workflow fixture was updated to include compared hypotheses and a
  costed monitoring option so it remains policy-compliant under the stricter rules.
- The dashboard was verified by automated tests and a production build, not yet reviewed
  visually in a browser.
