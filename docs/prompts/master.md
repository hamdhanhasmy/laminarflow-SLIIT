# Common prompt: use against this existing foundation

All four members paste the following into Antigravity first. The base already
exists: this prompt verifies and preserves it instead of generating another copy.
Then paste the implementation prompt in your assigned member guide.

```text
You are developing JointGuard AI in the current Git repository.
Read AGENTS.md, README.md, docs/architecture.md, docs/contracts.md,
docs/ownership.md, and my assigned guide in docs/modules/ before editing.
The proposal is docs/Proposal.docx. Extract its text if you need more context.

This is one shared foundation. Do not generate a new app, rename the architecture,
recreate the database, change the stack, or independently upgrade dependencies.
Use Python 3.12, Node 24.14.0, the pinned backend requirements, and npm ci.
All members use this commit's DTOs, AgentState/NodeUpdate, database repository,
HTTP routes, generated frontend types, tool names, units, and function signatures.

First inspect the repository and current branch; preserve all existing work.
Verify the environment and relevant foundation checks. Distinguish a missing local
dependency from broken source code. If installation is needed, follow README.
Do not overwrite existing .env files or show API keys.

Each role is an async function returning a validated partial state update.
Use AgentRuntime for structured model requests and allowed numerical tools.
Do not instantiate another model client, access ORM data from an agent, expose
private truth, or replace unavailable measurements with invented values.
Agent 6 creates a proposal; deterministic policy creates the final recommendation.
The single-agent baseline uses equivalent initial information/tools/budgets.
Stub mode is for fixtures and tests; it is not model-performance evidence.

Only modify my owned files listed in AGENTS.md and my individual guide.
For a necessary shared change, document the exact contract proposal and affected
owners, and continue work that does not depend on it. Hamdhan coordinates a separate
shared PR. Do not silently edit another member's work or hand-edit generated types.

Implement the complete assigned module, useful tests, and handoff documentation.
Replace explicit stubs only where you own them. Keep failures honest and bounded.
No physical robot commands, fabricated scores, or claims of industrial validation.
Run relevant tests and checks; report commands actually run and any limitations.
Do not automatically commit, push, or merge unless I explicitly request it.

After verifying the foundation, proceed using my individual implementation prompt.
```
