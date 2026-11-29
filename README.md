# JointGuard AI

Shared foundation for Laminar Flow's simulated robotic-fleet maintenance
investigation project at SLIIT / Innodata AI Catalyst '26.

**This is the base architecture for four parallel contributors.** The HTTP API,
SQLite storage, typed contracts, graph wiring, dashboard shell, review history,
and checks work. Six diagnostic agents, fault scenarios, numerical analysis,
the single-agent baseline, and evaluation remain explicit member-owned tasks.

## What works now

- A reproducible **healthy wiring fixture** with three robots and nine joints.
- Sensor reads, fleet display, and a temperature chart backed by API data.
- Case creation, real workflow events, bounded graph routing, model/tool budgets.
- An unfinished agent produces `needs_human_review`, with its owner identified.
- Human reviews and cases are stored in SQLite and can be reopened after restart.
- Live/stub model boundary, deterministic minimal policy, and structured errors.
- Generated frontend API types and CI checks to detect contract drift.

The fixture is not a realistic failure simulator and is ineligible for benchmark
claims. No diagnostic agents or benchmark scores are faked.

## Team starting point

| Member | Module | Start here |
| --- | --- | --- |
| Chathumini | Simulation, tools, Agent 1 | [Member guide](docs/modules/chathumini.md) |
| Hamdhan | Agents 2/3, graph, single-agent baseline | [Member guide](docs/modules/hamdhan.md) |
| Dilukshi | Agents 4/5, forecasts, economics, evaluation | [Member guide](docs/modules/dilukshi.md) |
| Pubudini | Agent 6, policy, application, dashboard | [Member guide](docs/modules/pubudini.md) |

Read [AGENTS.md](AGENTS.md), [architecture](docs/architecture.md),
[contracts](docs/contracts.md), and [ownership](docs/ownership.md).
All members clone this exact foundation; **do not independently regenerate it**.
Use the [common coding-assistant prompt](docs/prompts/master.md) followed by your
member guide's implementation prompt.

## Requirements

- Python **3.12.x** (`.python-version`); Node **24.14.0** (`.nvmrc`).
- Git; npm ships with Node. The tested npm version is 11.9.0.
- Internet for initial dependency installation. No model API key is needed for
  the foundation or automated tests.

Earlier planning mentioned Python 3.11/Node 22. This foundation standardizes on
the Python 3.12 and Node 24 environment used to build and test it. Keep all four
members on these versions and use the committed lockfiles.

## Setup: Windows PowerShell

Run from the repository root:

```powershell
git clone https://github.com/hamdhanhasmy/laminarflow-SLIIT.git
cd laminarflow-SLIIT
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
python -m pip install -e backend --no-deps --no-build-isolation
Copy-Item .env.example .env
Copy-Item frontend/.env.example frontend/.env
npm --prefix frontend ci
```

If you already have the repository, start at virtual-environment creation.
Copy environment examples only on first setup; do not overwrite local credentials.
If activation is unavailable, replace `python` with
`.\.venv\Scripts\python.exe` in the commands.

For macOS/Linux, use `python3.12 -m venv .venv`, `source .venv/bin/activate`,
and `cp` instead of `Copy-Item`; the remaining commands are the same.

Start the backend in one terminal:

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

Start the frontend in another terminal:

```powershell
npm --prefix frontend run dev
```

- Dashboard: <http://localhost:5173>
- Interactive API: <http://localhost:8000/docs>
- Health: <http://localhost:8000/health>

Use one backend worker. This MVP uses in-process serialized investigations, not
a durable external job queue. Interrupted cases become `failed` on restart;
create a new case for the same run to retry.

## Try the foundation

1. Open the dashboard and select **Create fleet fixture**.
2. Inspect a joint's temperature, then start a six-role investigation.
3. The Fleet Selector is unfinished, so the case clearly requests human review.
4. Record a review and copy the case ID.
5. Restart the backend and reopen the case using that ID. The case, sensor data,
   event history, and reviews remain available.

Other scenarios return a structured `501 module_not_implemented` response until
Chathumini implements them. The single-agent path also reports its unfinished
implementation honestly. Evaluation CLI entry points return exit code 2 and a
clear assignment message until implemented. No benchmark is returned initially.

## Environment and models

Root `.env` is loaded independently of the shell's working directory. Relative
SQLite URLs resolve from the repository root; the default local file is
`artifacts/jointguard.db`. Never commit it.

- `LLM_MODE=stub`: offline tests/development; explicit role fixtures are required.
- `LLM_MODE=live`: set `LLM_MODEL` and `LLM_API_KEY`. An optional `LLM_BASE_URL`
  targets an endpoint that implements the supported OpenAI tool-calling format.
  Blank uses the adapter's standard endpoint.
- `LLM_EXTRA_BODY` optionally adds provider-specific request fields as a JSON object.
  The adapter forces one named function call and does not send `parallel_tool_calls`
  or `strict`, so OpenAI-compatible providers accept the request.
- Live provider compatibility and model quality require later credentialed tests.

DeepSeek example (non-thinking mode is required because DeepSeek rejects named tool
choices while thinking is enabled; prices are the disclosed peak cache-miss input and
output rates in USD per million tokens, an upper-bound assumption):

```dotenv
LLM_MODE=live
LLM_MODEL=deepseek-flash
LLM_API_KEY=<your key>
LLM_BASE_URL=https://api.deepseek.com
LLM_EXTRA_BODY={"thinking": {"type": "disabled"}}
MODEL_INPUT_PRICE_PER_MILLION=0.3
MODEL_OUTPUT_PRICE_PER_MILLION=1.2
```
  The foundation does not make paid calls or choose a model for the team.
- Optional per-million-token prices are disclosed assumptions. Unknown prices or
  token usage remain null, not zero. Do not put secrets in `VITE_*` variables.

## Checks

```powershell
python -m pytest backend/tests -q
python -m ruff check backend scripts
python -m ruff format --check backend scripts
npm --prefix frontend run lint
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

CI runs these offline against Python 3.12 and Node 24.14.0. GitHub Actions results
become available after pushing; local checks do not imply CI has already run.

## Contract changes

`backend/app/core/contracts.py` and `core/state.py` define the shared boundary.
Do not independently change them or the database schema. For an agreed shared PR:

```powershell
python scripts/export_openapi.py
npm --prefix frontend run generate-api
```

Commit the DTO change, `docs/openapi.json`, generated types, examples, and tests.
The backend snapshot test and frontend generation check detect stale contracts.
Full-field definitions are in [OpenAPI](docs/openapi.json); the integration rules
and examples are in [contracts.md](docs/contracts.md).

## Collaboration and delivery

Follow [the Git workflow](docs/github-workflow.md). No commits, pushes, branch
protection, or GitHub repository changes are performed by generating this scaffold.
The owner must enable review requirements in GitHub settings.

Build one integrated deterioration case first. Then add the workload-confounder
case, follow-up investigation, all scenarios, and reproducible comparisons.
See [the integration checklist](docs/integration-checklist.md).

The system provides simulated maintenance advice only. It does not control real
robots, establish industrial safety, predict field failure dates, or prove actual
downtime savings.
