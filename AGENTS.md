# JointGuard AI contributor instructions

Read this file, `README.md`, `docs/architecture.md`, `docs/contracts.md`,
`docs/ownership.md`, and your member guide before implementing a feature.

## Work within the committed foundation

- Extend this repository; do not regenerate its skeleton or introduce another stack.
- Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2/SQLite, LangGraph, NumPy/SciPy.
- React/TypeScript/Vite, Recharts, npm; use Node 24.14.0 for team consistency.
- Install `backend/requirements.txt` and use `npm --prefix frontend ci`.
- Member development changes only owned paths. Coordinate shared changes with
  Hamdhan through a separate pull request reviewed by an affected teammate.
- Root instructions are contributor guidance, not an automatic GitHub permission
  boundary. The team must configure branch protection and review PRs.

## Ownership

| Member | Owned implementation |
| --- | --- |
| Chathumini | `backend/app/modules/fleet/`, `backend/tests/fleet/`, `config/simulation.yaml`, `docs/modules/chathumini.md` |
| Hamdhan | `backend/app/modules/investigation/`, `backend/app/modules/orchestration/`, their test folders, `docs/modules/hamdhan.md` |
| Dilukshi | `backend/app/modules/risk/`, `backend/app/modules/economics/`, `backend/evaluation/`, corresponding tests, `config/costs.yaml`, `config/evaluation.yaml`, `docs/modules/dilukshi.md` |
| Pubudini | `backend/app/modules/decision/`, `backend/app/services/application.py`, `frontend/src/` except shared API files, decision/API tests, `config/safety.yaml`, `docs/modules/pubudini.md` |

Shared: core models/runtime, database schema/repository, routes, dependency files,
OpenAPI/generated types, frontend API client, CI, root docs, infrastructure and
contract tests. Bootstrap assembly may edit all of these; member feature work
must preserve their agreed interfaces.

## Contracts and boundaries

- Every agent implements `async run(state: AgentState, runtime: AgentRuntime) -> NodeUpdate`.
- Return a partial update. New evidence is appended; hypotheses/request queues are
  replaced. Do not change case/run IDs, usage, budgets, or other immutable context.
- Use `runtime.structured` and `runtime.run_tool`; never construct separate model
  clients or access a database from agents.
- Use Pydantic output models; never parse unrestricted prose as a decision.
- Agent 6 returns `proposal`; the runner applies a policy to create `recommendation`.
- Evidence IDs must exist. Units belong in metric names. Missing data is null with
  quality flags. Do not turn missing usage/cost into zero.
- Scenario names, injected fault locations, and hidden labels never enter agent
  state, tool outputs, prompts, or blinded review forms.
- No physical commands, invented benchmark scores, or claims of industrial validation.
- Unimplemented code must raise `ModuleNotImplemented`, not fabricate success.
- Stub mode uses explicit test fixtures only. Live failures never silently fall back.

## Working checks (from repository root)

```powershell
python -m pytest backend/tests -q
python -m ruff check backend scripts
python -m ruff format --check backend scripts
npm --prefix frontend run lint
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

When a coordinated contract change is needed:

```powershell
python scripts/export_openapi.py
npm --prefix frontend run generate-api
```

Commit source, both generated contract files, examples, and related tests together.
Do not hand-edit `frontend/src/api/schema.d.ts`.

## Delivery

Use a member feature branch, small commits, and a reviewed PR to `main`.
Do not force-push shared branches. Do not commit `.env`, `.venv`, `node_modules`,
databases, raw run artifacts, or secrets. Report commands actually run, observed
results, and material limitations. Do not claim a stub proves model performance.
