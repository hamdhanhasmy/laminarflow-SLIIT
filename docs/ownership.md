# Module ownership

| Owner | Agents | Owned paths |
| --- | --- | --- |
| Chathumini | 1 Fleet Selector | `backend/app/modules/fleet/**`, `backend/tests/fleet/**`, `config/simulation.yaml`, `docs/modules/chathumini.md` |
| Hamdhan | 2 Planner, 3 Investigator | `backend/app/modules/investigation/**`, `backend/app/modules/orchestration/**`, their test folders, `docs/modules/hamdhan.md` |
| Dilukshi | 4 Risk, 5 Economics | risk/economics modules and tests; `backend/evaluation/**`; `backend/tests/evaluation/**`; `config/costs.yaml`, `config/evaluation.yaml`; `docs/modules/dilukshi.md` |
| Pubudini | 6 Decision | decision module/tests; application service; API tests; frontend source except API files; `config/safety.yaml`; `docs/modules/pubudini.md` |

Hamdhan coordinates shared core, database, routes, dependencies, generated files,
frontend API client, infrastructure tests, and root documentation. Affected owners
review shared changes. Coordination is not permission for one member to overwrite
another member's feature work.

No member owns only presentation or documentation. Everyone implements at least
one role; simulation/application/evaluation responsibilities balance the workload.

The shared folders are frozen interfaces, not read-only filesystem permissions.
Configure GitHub review rules, inspect PR diffs, and use the contract checks.
After agreeing a contract change, merge it separately and have everyone update.
