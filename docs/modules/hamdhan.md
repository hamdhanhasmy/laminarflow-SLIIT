# Hamdhan: investigation, graph, baseline

Branch: `feat/hamdhan-investigation`. Infrastructure already exists; extend the
working graph wiring and replace role stubs. Shared changes go into separate PRs.

## Copy-paste implementation prompt

```text
Implement Hamdhan's JointGuard investigation/orchestration modules.
Read AGENTS.md, README.md, architecture/contracts/ownership docs first.

Allowed feature edits:
backend/app/modules/investigation/**
backend/app/modules/orchestration/**
backend/tests/investigation/**
backend/tests/orchestration/**
docs/modules/hamdhan.md

Implement:
1. Agent 2 chooses justified initial and follow-up numerical checks through the
   registered tool names. Validate IDs/parameters/budgets and avoid redundant calls.
2. Agent 3 compares wear, lubrication, workload, sensor fault, healthy operation,
   and uncertainty. Store supporting/contradicting evidence IDs. Request specific
   follow-up tests through the planner, then revise hypotheses when evidence changes.
3. Preserve the six-role graph and entry points. Extend traceability and failure
   handling as needed without changing AgentState/NodeUpdate. Retain completed
   partial evidence on failure. At most two follow-ups, 12 model requests, 12 tool
   calls; no hidden retries. Use runtime.emit rather than invented event sequences.
4. Implement run_single_case using ONE general-purpose role, equivalent starting
   context, model, union of tools, and overall budgets. Do not invoke six-role
   modules under a single-agent name. Return a NodeUpdate with proposal and proper
   investigation_complete status; the existing runner applies common safety policy.
5. Keep both execution paths usable by the application and evaluator through
   run_case. No DB access inside agent code or separate model clients.

Do not mix core/route/schema changes into this feature, even as infrastructure
steward. Propose and review those separately with affected owners.

Test meaningful follow-up selection, evidence revision, termination, insufficient
evidence, invalid references, malformed model output, unavailable tools, timeouts,
budget exhaustion, and equivalent tool access for the baseline. Keep the existing
graph wiring tests and distinguish doubles from real model evaluations.

Use explicit model fixtures in offline tests and live mode only when configured.
Document transitions, sample event traces, actual test results, and handoff notes.
```

## Completion

- Conflicting readings visibly trigger a useful follow-up and revised explanation.
- Complete and uncertain cases terminate predictably.
- Both runners use the same final-policy layer and usage format.
- No stub result is reported as live multi-agent performance.
