# Pubudini: decision, policy, application, dashboard

Branch: `feat/pubudini-decision-app`. The API/repository/UI shell already work;
extend them through existing interfaces rather than rebuilding the app.

## Copy-paste implementation prompt

```text
Implement Pubudini's JointGuard decision/application module.
Read AGENTS.md, README.md, architecture/contracts/ownership docs first.

Allowed edits:
backend/app/modules/decision/**
backend/app/services/application.py
backend/tests/decision/**, backend/tests/api/**
config/safety.yaml
frontend/src/** EXCEPT api/client.ts and generated api/schema.d.ts
docs/modules/pubudini.md

Implement:
1. Agent 6 synthesizes hypotheses, risk, action costs, competing options, and
   uncertainty into proposal with real evidence IDs. Use the shared runtime/model
   adapter; do not invent numerical results.
2. Extend deterministic evaluate(state)->SafetyDecision with configured simulated
   limits, quality/uncertainty checks, and missing-evidence rules. Preserve the
   original proposal and separately expose the final safe recommendation.
   Apply identical policy to multi and single systems. No physical commands.
3. Extend ApplicationService to connect implemented modules through frozen
   interfaces. Preserve short transactions, persisted events, serialized background
   investigations, meaningful failures, and human-review history. Enable scenario
   flags only after Chathumini's generators actually support them.
4. Extend the existing UI: fleet/joint status and prioritization, sensor/context
   trends, hypotheses with supporting/contradictory evidence, follow-up timeline,
   risk horizon/bounds, cost alternatives, policy reasons, review controls, and real
   benchmark results. Use generated types/API client; no diagnosis formulas in React.
5. Keep honest empty/error/loading states and persistent simulation/stub/live
   labeling. Distinguish actual scenario runs from foundation fixtures as implemented.

Do not change shared routes/contracts/database/dependencies or another module.
Request a separate coordinated contract PR when necessary. Do not hand-edit
generated frontend types or create fake activities/scores for normal execution.

Test unsafe model proposals blocked by Python policy, poor/missing evidence,
ordered events, persisted cases/reviews after restart, lifecycle errors, frontend
API errors/empty data, and review submission. Run frontend lint/tests/build plus
API/decision tests and shared contracts. Update this guide with handoff notes.
```

## Completion

- Real backend evidence/estimates are understandable in the dashboard.
- Policy blocks unsafe proposals independently of the model.
- Cases and human-review decisions can be reopened after restart.
- No UI calculation disagrees with backend diagnosis, forecast, or cost outputs.
