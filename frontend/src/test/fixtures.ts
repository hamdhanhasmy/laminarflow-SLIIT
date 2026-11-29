/** Deterministic API fixtures for tests only. Never imported by application code. */
import type { Case, Event, Fleet, Schema } from '../api/client'

export const time = '2026-11-27T12:00:00Z'

export const fleet: Fleet = {
  run_id: 'run-1', observed_at: time, fixture_only: true,
  joints: ['R1', 'R2', 'R3'].flatMap(robot_id => ['J1', 'J2', 'J3'].map(joint_id => ({
    robot_id, joint_id, temperature_mean_c: 35, vibration_rms_ms2: 0.1,
    torque_residual_mean_nm: 0, payload_kg: 2, production_priority: 0.5, quality_flags: ['foundation_fixture'],
  }))),
}

export const pendingCase: Case = {
  schema_version: '1.0', id: 'case-1', run_id: 'run-1', system: 'multi', llm_mode: 'stub',
  status: 'needs_human_review', review_status: 'awaiting_review', fixture_only: true,
  created_at: time, updated_at: time, errors: ['Explicit fleet stub fixture is assigned to the role owner.'],
  recommendation: { diagnosis: 'uncertain', action: 'urgent_human_review', rationale: 'Review incomplete investigation',
    evidence_ids: [], uncertainty_notes: [], alternatives_considered: [] },
  safety: { allowed: false, blocked_actions: [], reasons: ['No validated decision proposal is available.'], applied_rule_ids: ['missing_proposal'] },
  evidence: [], hypotheses: [], action_costs: [], risk: null, proposal: null,
  usage: { model: null, input_tokens: null, output_tokens: null, estimated_cost: null, latency_ms: 12, tool_calls: 0, model_requests: 0 },
}

const evidence = (id: string, tool_name: Schema['Evidence']['tool_name'], quality: Schema['Evidence']['quality'], metrics = {}) => ({
  id, tool_name, robot_id: 'R1', joint_id: 'J1', quality, metrics, summary: `${tool_name} summary`, source_window: 't_s=0..59',
})

export const completeCase: Case = {
  ...pendingCase, status: 'needs_human_review', errors: [],
  selection: { robot_id: 'R1', joint_id: 'J1', priority_score: 0.82, rationale: 'Highest vibration in the fleet', supporting_metrics: { vibration_rms_ms2: 0.4 } },
  evidence: [
    evidence('ev-vib', 'vibration_analysis', 'good', { vibration_rms_ms2: 0.41, peak_frequency_hz: 87.5 }),
    evidence('ev-temp', 'thermal_analysis', 'suspect', { temperature_mean_c: null }),
    evidence('ev-risk', 'forecast_risk', 'good'),
  ],
  hypotheses: [
    { cause: 'bearing_wear', confidence: 0.72, supporting_evidence_ids: ['ev-vib'], contradicting_evidence_ids: ['ev-temp'], explanation: 'Vibration rises without load change.' },
    { cause: 'workload_change', confidence: 0.2, supporting_evidence_ids: [], contradicting_evidence_ids: ['ev-vib'], explanation: 'Payload is steady.' },
  ],
  risk: { horizon_s: 30, risk_band: 'high', projected_degradation: 0.7, lower_bound: 0.6, upper_bound: 0.85,
    method: 'linear stress trend', assumptions: ['Simulated stress index'], evidence_ids: ['ev-risk'] },
  action_costs: [
    { action: 'continue_monitoring', direct_cost: 20, downtime_cost: 0, expected_failure_loss: 1080, total_expected_cost: 1100, assumptions: ['Illustrative units'], feasible: true },
    { action: 'inspect_now', direct_cost: 110, downtime_cost: 90, expected_failure_loss: 702, total_expected_cost: 902, assumptions: ['Illustrative units'], feasible: true },
  ],
  proposal: { diagnosis: 'bearing_wear', action: 'continue_monitoring', rationale: 'Cheapest option.', evidence_ids: ['ev-vib'], uncertainty_notes: [], alternatives_considered: ['inspect_now'] },
  safety: { allowed: false, blocked_actions: ['continue_monitoring'], reasons: ['Simulated high risk blocks continued-operation advice.'], applied_rule_ids: ['high_risk_monitoring'] },
  recommendation: { diagnosis: 'uncertain', action: 'urgent_human_review', rationale: 'A maintenance engineer must review this incomplete investigation.',
    evidence_ids: [], uncertainty_notes: ['Simulated high risk blocks continued-operation advice.'], alternatives_considered: [] },
}

export const event = (seq: number, event_type = 'transition', summary = `Event ${seq}`): Event => ({
  case_id: 'case-1', seq, timestamp: time, agent: 'system', event_type, summary, evidence_ids: [], payload: {},
})

export const benchmark: Schema['BenchmarkSummary'] = {
  id: 'bench-1', created_at: time, llm_mode: 'stub', case_count: 12, limitations: ['Stub wiring results carry no live-performance claim.'],
  metrics: {
    split: 'development', repeats: 1, live_performance_eligible: false, decision_loss_units: 'simulation_units',
    systems: {
      multi: { diagnosis: { accuracy: 0.5, micro_f1: 0.4 }, abstentions: 3, maintenance_loss: { mean: 410.5 },
        safety: { raw_unsafe_proposals: 2, post_policy_violations: 0 }, failures: { attempts: 1 },
        usage: { model_requests: { measured_mean: 7.5, unknown_attempts: 0 }, input_tokens: { measured_mean: null, unknown_attempts: 12 } } },
      single: { diagnosis: { accuracy: 0.25, micro_f1: 0.2 }, abstentions: 5, maintenance_loss: { mean: 620 },
        safety: { raw_unsafe_proposals: 4, post_policy_violations: 0 }, failures: { attempts: 2 }, usage: {} },
    },
  },
}
