# Architecture v1

## Process and dependencies

One React client communicates with one FastAPI process and a local SQLite database.
Agents are separate roles in a typed LangGraph workflow, not separate services or
separately trained models. Agent/tool modules do not depend on HTTP routes or ORM
models. No external account is needed to run the foundation.

```text
React -> typed API client -> FastAPI routes -> ApplicationService -> Repository
                                             |
                                      common case runner
                                       /            \
                                  LangGraph      one-role baseline
                                       \            /
                                    external policy
                                             |
                                 stored result + human review
```

The six-role graph is Fleet -> Planner -> tools -> Investigator. The investigator
can loop through the planner. Once sufficient, it continues Risk -> Economics ->
Decision. The runner then applies deterministic policy to both system variants.

## Foundation versus feature implementation

The graph, API, persistence, schemas, model adapter, and healthy fixture are real
infrastructure. Role implementations and numerical diagnostic tools deliberately
raise `ModuleNotImplemented` until their owners replace them. Wiring tests inject
deterministic doubles; they do not measure diagnostic performance.

`fixture_only` is visible throughout the UI and case metadata. The fixture's truth
record explicitly excludes it from benchmarks. Fault scenarios, forecasts, cost
tables, and human-comparison scoring remain future feature work.

## Data flow

1. The simulator returns `GeneratedRun`: a public RunSummary, agent-safe observations,
   private ground truth, and config snapshot.
2. The repository stores them separately. `get_observations` excludes truth and
   scenario. Only the evaluator may use `get_evaluation_truth`.
3. A case copies allowed context into AgentState. AgentRuntime exposes a model
   adapter, bounded tool execution, a sensor reader, and ordered event emission.
4. Agents return partial updates validated before entering state. Evidence is
   appended by ID and must be cited using real collected IDs.
5. Numerical tools return ToolResult. Model prose cannot create new measurements.
6. Agent 6 returns the original proposal. The external policy records its verdict
   and the runner writes a separate final recommendation.
7. Reviews are separate records; they never operate equipment or change the evidence.

## Execution and failure behavior

- At most two follow-up rounds after the initial pass, 12 tool calls and 12 model
  requests. Each attempted request is counted. The initial adapter disables hidden
  retries; there are no automatic retries in this foundation.
- Model/tool calls have timeouts. Any future transient retry must be explicitly
  counted and limited to one; never add unlimited retries.
- Each completed graph snapshot is retained if later work fails. Partial progress
  within an incomplete node can be visible in events without becoming accepted evidence.
- A failed/unfinished role or invalid output leads to human review. Unexpected
  provider details are not exposed in public errors.
- Events are append-only, numbered per case, and persisted as they occur. Repeated
  identical event writes are idempotent; conflicting writes are rejected.
- One backend worker serializes investigations with an asyncio lock. Short DB
  transactions never span model calls. SQLite uses foreign keys, WAL, and a timeout.
- Restart does not resume in-process jobs; queued/investigating cases are marked
  failed with a retry explanation. Completed cases and review records persist.

## Shared sources of truth

| Concern | Source |
| --- | --- |
| Public DTOs and enums | `backend/app/core/contracts.py` |
| Workflow state and patches | `backend/app/core/state.py` |
| Agent/tool capabilities | `backend/app/core/runtime.py`, `tools.py` |
| HTTP routes | `backend/app/api/routes.py` |
| DB schema | `backend/app/db/models.py` |
| Frontend request types | Generated `frontend/src/api/schema.d.ts` |
| Resolved dependencies | `backend/requirements.txt`, `frontend/package-lock.json` |

YAML files reserve configuration ownership. Simulation/cost/evaluation YAML values
are implementation starting points, not claims those features are already active.
The minimal policy currently checks fixed evidence/risk/cost rules in Python;
Pubudini must wire and test additional configured simulation limits.

See [ownership](ownership.md), [contracts](contracts.md), and [AGENTS.md](../AGENTS.md).
