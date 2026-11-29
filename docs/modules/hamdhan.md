# Hamdhan: investigation, graph, and baseline

Develop on `feat/hamdhan-investigation`. This module owns Agents 2 and 3, the
sequential case graph, the common runner, and the single-role comparison.
The [shared integration contracts](../contracts.md) define the interfaces.

## Multi-agent workflow

| Step | Transition and evidence |
| --- | --- |
| Fleet → Planner | Fleet selects an observed joint. Planner receives the joint summary and chooses thermal, vibration, and torque checks, prioritizing among them only if the remaining tool budget is smaller. |
| Planner → Tools | Validate the entire queue for the selected joint, registered tools, parameters, reasons, duplicates, and available calls. Execute it in order. |
| Tools → Investigator | Append accepted tool evidence and advance the sensor pass. Investigator compares all six diagnosis values, with distinct supporting and contradicting evidence IDs for each. Confidence is an uncalibrated ranking score. |
| Investigator → Planner | If evidence is unresolved and an unused check is available, Investigator names the missing check. Planner justifies the follow-up, such as testing workload as a confounder or verifying a suspect sensor. The next assessment sees the prior hypotheses and the new evidence. |
| Investigator → Risk → Economics → Decision | A completed diagnosis assessment has one leading, non-uncertain hypothesis supported by good evidence. The remaining roles estimate risk, compare actions, and submit the original proposal. |
| Runner → Safety policy | Evaluate the proposal outside the model. Store the original proposal, policy result, and final recommendation separately. Unresolved cases request human review. |

Sensor requests use the observed window and empty parameters. A completed sensor
check cannot be repeated on that window. The frozen tool interface has no
documented window selector. A future selective reread needs a coordinated tool
contract change. The baseline may request a risk forecast with a distinct
positive `horizon_s`; cost comparison takes empty parameters.

## Single-agent workflow

`run_single_case` uses one general-purpose role called `single`. It starts
with the same fleet observations and sees the union of the seven registered
tools and the shared maintenance actions. It selects a joint, requests checks,
and updates its assessment until it can submit a proposal or reaches a limit.
Risk and cost estimates enter the case from typed tool results. A batch with a
sensor check consumes a sensor pass. A batch containing only risk or cost tools
consumes tool calls without using a sensor pass. The role uses the same model
adapter, case limits, usage reporting, and final policy as the multi-agent path.

## Limits, failures, and events

Both paths allow one initial sensor pass and at most two follow-ups, with up to
12 model requests and 12 tool calls for the entire case. Lower configured
limits take precedence. Calls submitted by the planner, investigator, graph tool
node, or baseline use the shared runtime timeout and allow one explicit retry
for a transient connection failure, timeout, or eligible provider status, when
the relevant budget has room. Each attempt counts. Calls made directly by
companion roles use the shared runtime's single-attempt behavior. Invalid
outputs, invalid citations, and unavailable modules stop without a retry.

Completed evidence and assessments survive a later failure, including successful
results earlier in a tool batch. The runner emits safe failure reasons and
returns a human-review recommendation. `runtime.emit` assigns event sequence
numbers and invokes the supplied persistence callback as events occur. The
runner uses the same public case and usage types in both model modes.

Abbreviated fixture trace:

```text
system       transition        Starting multi investigation in stub mode.
planner      transition        Validated the plan; execute its numerical checks in order.
investigator assessment        Heat and torque disagree.
investigator transition        Evidence remains unresolved; return to planning for a follow-up.
planner      tool_requested    Requested sensor_quality_check.
investigator assessment        Quality evidence explained the disagreement.
investigator transition        Evidence is sufficient for a risk forecast.
decision     transition        Proposal recorded; apply the external safety policy.
policy       safety_reviewed   Policy accepted the recommendation.
```

In that fixture the leading hypothesis shifts from bearing wear to a temperature
sensor fault. The scripted evidence illustrates the transition and has no
diagnostic performance interpretation.

## Integration and verification

- Application service and evaluation callers use
  `app.modules.orchestration.runner.run_case(state, runtime)` with a fresh
  per-case runtime. Select `system="multi"` or `system="single"` in the case
  state. For a paired comparison, use the same observed fleet/windows, limits,
  and model configuration in each case. The application already calls this
  runner. The evaluation CLI remains an evaluator-owned placeholder.
- Supply the existing sensor reader and persistence callback to `AgentRuntime`.
  Offline tests inject an explicit scripted model and registered tool results.
  A normal stub run requires explicit role fixtures. For a live run, configure
  `LLM_MODE=live`, `LLM_MODEL`, and `LLM_API_KEY` as described in the
  [README](../../README.md#environment-and-models). The companion roles and
  numerical tools must be implemented for a complete run outside the fixtures.

Verified with Python 3.12 and the committed backend requirements:

```powershell
python -m pytest backend/tests -q
python -m ruff check backend scripts
python -m ruff format --check backend scripts
```

All 53 tests, lint, and formatting checks passed. Tests exercised the actual
planner, investigator, graph, and baseline with injected dependencies. A dummy
live configuration verified mode and model labeling without contacting a
provider. No live model or comparative performance measurement was run.
