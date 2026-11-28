# Chathumini: fleet, simulation, sensor tools, Agent 1

Branch: `feat/chathumini-fleet`. Your code is already scaffolded; replace your
stubs without changing the frozen interfaces. The current healthy generator is
only a wiring fixture and must remain labelled until replaced with actual scenarios.

## Copy-paste implementation prompt

```text
Implement Chathumini's JointGuard module in this existing repository.
Read AGENTS.md, README.md, architecture/contracts/ownership docs first.

Allowed edits:
backend/app/modules/fleet/**
backend/tests/fleet/**
config/simulation.yaml
docs/modules/chathumini.md

Implement:
1. A seeded three-robot/three-joint simulator with coherent movement, payload,
   expected/measured torque, current, temperature, and vibration observations.
   Support healthy, bearing_wear, lubrication_deterioration, workload_change,
   temperature_sensor_fault, and mixed_uncertain scenarios.
2. Preserve GeneratedRun, create_run/get_fleet/get_sensor_window signatures and
   stored fleet/windows format. Randomize fault locations, retain distractors,
   and separate public observations from private evaluation answers.
3. Replace five analysis stubs with numerical thermal/vibration/torque/context/
   quality tools using frozen requests/results. Require comparable workload
   before attributing extra torque to wear. Flag missing/corrupt/short data.
4. Agent 1: async run(state,runtime)->NodeUpdate selecting an existing joint
   from transparent metrics/production priority. Use the shared structured model
   adapter to justify selection; never create another client or invented values.
5. Document metric names/units and scenario assumptions. Once realistic scenarios
   exist, coordinate their API implemented flags with Pubudini. Mark fixture_only
   false only for genuinely implemented scenario runs, never just to enable scoring.

No changes to core DTOs, database, routes, dependency files, or other modules.
Propose necessary shared changes separately to Hamdhan.
Use local random generators; no global RNG or hidden scenario label in agent data.

Test seed reproducibility, nine joints, variable fault locations, workload-aware
expected torque, coherent deterioration effects, bad-sensor detection, missing
data, valid evidence outputs, and absence of hidden labels. Preserve/adapt the
foundation fixture tests honestly when replacing the simulator.

Run your tests plus shared contracts and a complete API smoke case.
Update this document with assumptions, commands actually run, and handoff notes.
Do not claim industrial validity or manufacture performance results.
```

## Completion

- Six scenario categories reproduce from seeds/config snapshots.
- Tools are callable by planner and baseline with the same signatures.
- Agent 1 selects a valid joint with evidence-backed rationale.
- No scenario/fault answers reach agents or blind human-review inputs.
- Your module tests and shared contract tests pass.
