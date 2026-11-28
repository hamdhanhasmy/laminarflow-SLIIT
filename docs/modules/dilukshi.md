# Dilukshi: risk, economics, evaluation

Branch: `feat/dilukshi-risk-evaluation`. Implement the reserved forecast/cost
tools and agents; evaluation CLI files are intentionally unfinished entry points.

## Copy-paste implementation prompt

```text
Implement Dilukshi's JointGuard risk/economics/evaluation modules.
Read AGENTS.md, README.md, architecture/contracts/ownership docs first.

Allowed edits:
backend/app/modules/risk/**
backend/app/modules/economics/**
backend/evaluation/**
backend/tests/risk/**, backend/tests/economics/**, backend/tests/evaluation/**
config/costs.yaml, config/evaluation.yaml
docs/modules/dilukshi.md

Implement:
1. forecast_risk from observable trends, with explicit horizon, uncertainty bounds,
   risk band, method, assumptions, and evidence references. Agent 4 chooses a
   defensible horizon and interprets the numerical output. Unknown/short/corrupt
   data must produce uncertainty, not precise invented failure dates.
2. compare_actions with deterministic Python arithmetic for direct/downtime/
   failure-loss components. Agent 5 interprets alternatives without modifying
   computed totals. Populate disclosed simulation costs in costs.yaml.
   An ordinal risk score is not a probability; explicitly disclose any assumed
   band-to-probability mapping used for expected cost.
3. Complete evaluation.generate_cases/run/score/export_human_review/
   score_human_review CLIs. Reuse the real simulator and shared run_case;
   target 60 held-out cases across six categories with disjoint development seeds.
4. Report precision/recall/F1/false alarms on unambiguous cases, mixed-case
   uncertainty behavior, raw unsafe proposals and post-policy violations,
   failures, abstentions, tool/model requests, latency, actual usage, and costs
   under disclosed prices. Do not omit failed cases or replace unknown cost with 0.
5. Use one frozen evaluator loss table for both systems, not each agent's own
   cost estimate. Store seeds/config snapshots and reproducible JSON/CSV artifacts.
6. Export a fixed blinded human-review subset, capture background and decisions,
   score only after responses are collected, and state reviewer experience honestly.
7. Save BenchmarkSummary through the shared repository for dashboard display.
   Reject fixture_only runs and separate stub checks from live performance reports.

Never access hidden truth at inference time. Only the evaluator may read it.
Do not change DTOs, DB schema, routes, dependencies, or other owners' modules.
Propose missing shared interfaces separately.

Test forecast bounds/insufficient data, cost arithmetic/assumptions, seed separation,
truth exclusion, identical scoring across systems, abstentions/failures, and
unknown usage. Document commands/results actually run, limitations, and handoff.
```

## Completion

- Forecast/cost tools return numerical, typed, reproducible outputs.
- Agents 4/5 explain assumptions and uncertainty without inventing values.
- Evaluation and human-review comparisons run from documented commands.
- Fixture and stub outcomes cannot appear as live model-performance claims.
