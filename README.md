# JointGuard AI

**From an unusual sensor reading to an evidence-backed, safety-checked
maintenance decision for robotic fleets.**

Team Laminar Flow · SLIIT · Innodata AI Catalyst '26
Demo video: [`project-demo.mp4`](project-demo.mp4)

> **Simulation only.** All sensor data is generated. JointGuard gives advice to a
> maintenance engineer; it never sends a command to a robot.

---

## The problem

A monitoring system flags a robot arm's joint as "unusual". Now what?

1. **Alerts are cheap, stops are expensive.** Engineers cannot halt every arm for
   every warning. They need to know where to look first.
2. **Normal work can look like a fault.** A heavier payload raises torque and
   heat just like bearing wear does, which leads to unnecessary repairs.
3. **A decision needs more than an anomaly score.** It needs evidence, a view of
   future risk, and the cost of each option, with a human in charge.

**Our question:** does a team of specialised AI agents make better, safer
maintenance decisions than one general AI agent with the same tools?

## How it works

```
Simulated fleet ─► 1 Fleet scout ─► 2 Test planner ─► ∑ Sensor tools ─► 3 Investigator
 (3 robots,          picks the        chooses the       measure heat,     weighs every
  9 joints)          joint            next checks       vibration,        possible cause
                                           ▲            torque, load            │
                                           └──── evidence unresolved? ◄─────────┘
                                                 (up to 2 follow-up rounds)
                                                                                 │
   Advice for an  ◄─ § Safety gate ◄─ 6 Decision maker ◄─ 5 Cost analyst ◄─ 4 Risk forecaster
   engineer          fixed rules       proposes an         prices each        projects the
   (or human         accept or         action, citing      maintenance        stress trend
    review)          escalate          evidence            option
```

Three principles keep it trustworthy:

| Principle | What it means |
| --- | --- |
| **AI reasons** | Each agent returns validated, structured output and cites evidence by ID. No free-text decisions. |
| **Code measures** | Every reading, forecast and cost comes from a numerical tool, never from model text. |
| **Rules decide** | The AI only *proposes*. A fixed safety policy outside every model accepts the proposal or escalates it, and an engineer has the final say. |

For a fair comparison we also built a **single general agent** that uses exactly
the same tools, budgets and safety policy.

## What you see in the dashboard

- **Fleet overview:** create a simulated fleet for a scenario (bearing wear,
  lubrication loss, workload change, sensor fault, healthy, mixed) and start an
  investigation with either the six-role workflow or the single agent.
- **Investigation (live):** an agent pipeline that lights up as each agent
  works, the agents' conversation, and evidence as it is collected (E1, E2…).
- **Result:** ranked hypotheses, the agent's proposal, a safety-gate checklist
  (passed / blocked / not applicable), the final recommendation, sensor charts,
  risk forecast, cost comparison, and token usage and cost.
- **Human review:** an engineer approves or rejects the recommendation.
- **Evaluation:** the benchmark comparing both systems.

## Results (small held-out evaluation)

18 unseen simulated cases (3 per scenario), one run each, live model
`deepseek-flash`. Diagnosis accuracy is measured on the 15 cases with an
unambiguous label.

| | Six-role workflow | Single agent |
| --- | --- | --- |
| Correct diagnoses | **15 / 15** | 7 / 15 |
| Runs that ended without a decision | 2 / 18 (not enough evidence) | 8 / 18 (invalid output, workflow errors) |
| Unsafe proposals caught by the safety gate | 1 | 2 |
| Unsafe final recommendations | **0** | **0** |
| Mean decision loss (simulation units, lower is better) | **306** | 365 |
| Mean model cost per case | **$0.0094** | $0.0129 |

**Limitations.** This is a small sample on synthetic data with a single repeat.
The decision-loss table is illustrative, not calibrated against real plants. On
workload changes the six-role system was sometimes more cautious than needed,
asking for human review instead of continued monitoring. Nothing here is a
claim of industrial validation.

## Run it yourself

**Requirements:** Python 3.12, Node 24.14.0, Git. A model API key is only
needed for live investigations; the automated tests run offline.

### 1. Install (Windows PowerShell, from the repository root)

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

macOS/Linux: use `python3.12 -m venv .venv`, `source .venv/bin/activate`, and
`cp` instead of `Copy-Item`.

### 2. Add a model key (for live runs)

Edit `.env` (never commit it). DeepSeek example:

```dotenv
LLM_MODE=live
LLM_MODEL=deepseek-flash
LLM_API_KEY=<your key>
LLM_BASE_URL=https://api.deepseek.com
LLM_EXTRA_BODY={"thinking": {"type": "disabled"}}
MODEL_INPUT_PRICE_PER_MILLION=0.3
MODEL_OUTPUT_PRICE_PER_MILLION=1.2
```

Any endpoint that supports the OpenAI tool-calling format works. Prices are
disclosed assumptions used to estimate cost; unknown usage stays blank, never
zero. A live investigation costs roughly one US cent.

### 3. Start it

```powershell
# Terminal 1: backend
python -m uvicorn app.main:app --reload --port 8000

# Terminal 2: frontend
npm --prefix frontend run dev
```

Open the dashboard at <http://localhost:5173> (API docs at
<http://localhost:8000/docs>).

### 4. Try a case

1. **Fleet overview** → Scenario **Bearing wear**, seed `5` → **Create simulated run**.
2. Choose **Six-role workflow** → **Start investigation**.
3. Watch the agents work, then scroll to **Decision and safety policy** to see
   the proposal, the safety checklist and the final recommendation.
4. Try **Workload change** next: the "trap" case where a heavier payload, not a
   fault, explains the readings.

## Checks

```powershell
python -m pytest backend/tests -q
python -m ruff check backend scripts
python -m ruff format --check backend scripts
npm --prefix frontend run lint
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

## Tech stack

Python 3.12, FastAPI, Pydantic v2, SQLAlchemy/SQLite, LangGraph, NumPy/SciPy ·
React 19, TypeScript, Vite, Recharts.

## Team

| Member | Responsibility |
| --- | --- |
| Chathumini | Fleet simulation, sensor tools, Agent 1 (Fleet scout) · [guide](docs/modules/chathumini.md) |
| Hamdhan | Agents 2–3 (Test planner, Investigator), workflow graph, single-agent baseline · [guide](docs/modules/hamdhan.md) |
| Dilukshi | Agents 4–5 (Risk, Cost), forecasts, economics, evaluation · [guide](docs/modules/dilukshi.md) |
| Pubudini | Agent 6 (Decision), safety policy, dashboard · [guide](docs/modules/pubudini.md) |

## More detail

- [Architecture](docs/architecture.md) · [Contracts](docs/contracts.md) ·
  [Ownership](docs/ownership.md) · [Contributor rules](AGENTS.md)
- [Git workflow](docs/github-workflow.md) ·
  [Integration checklist](docs/integration-checklist.md)

JointGuard provides simulated maintenance advice only. It does not control real
robots, establish industrial safety, predict field failure dates, or prove
actual downtime savings.
