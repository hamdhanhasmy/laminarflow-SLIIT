/**
 * Plain-language catalog of the safety policy's rules (backend/app/modules/decision/policy.py).
 * Display only: which rules blocked always comes from the backend's applied_rule_ids.
 */
import type { Schema } from '../api/client'

export type RuleState = 'passed' | 'blocked' | 'skipped'

interface Rule {
  id: string
  text: string
  /** Rules that only apply to continued-operation advice. */
  monitorOnly?: boolean
  /** Rules the policy skips once an earlier prerequisite check has failed. */
  after?: string[]
  /** The policy also checks this for a human-review proposal. */
  always?: boolean
}

export const RULE_GROUPS: { name: string; rules: Rule[] }[] = [
  { name: 'Evidence', rules: [
    { id: 'unknown_evidence_reference', text: 'Every cited evidence item was actually collected', always: true },
    { id: 'missing_evidence', text: 'The advice cites evidence' },
    { id: 'wrong_joint_evidence', text: 'All cited evidence is from the selected joint', after: ['missing_evidence'] },
    { id: 'no_good_evidence', text: 'At least one cited item is good quality', after: ['missing_evidence'] },
    { id: 'poor_evidence', text: 'Suspect or missing evidence stays within the limit', after: ['missing_evidence', 'no_good_evidence'] },
  ] },
  { name: 'Reasoning', rules: [
    { id: 'workflow_errors', text: 'The workflow finished without errors' },
    { id: 'uncertain_diagnosis', text: 'The diagnosis is resolved' },
    { id: 'missing_hypotheses', text: 'Alternative causes were compared' },
    { id: 'diagnosis_not_leading', text: 'The diagnosis is the leading hypothesis', after: ['missing_hypotheses'] },
    { id: 'weak_leading_hypothesis', text: 'The leading hypothesis clears the ranking floor', after: ['missing_hypotheses'] },
    { id: 'ambiguous_hypotheses', text: 'The leader is clearly ahead of the runner-up', after: ['missing_hypotheses'] },
    { id: 'conflicting_evidence', text: 'Supporting evidence outweighs contradicting evidence', after: ['missing_hypotheses'] },
  ] },
  { name: 'Risk', rules: [
    { id: 'missing_risk', text: 'A risk forecast exists' },
    { id: 'unknown_risk', text: 'The risk band is known', after: ['missing_risk'] },
    { id: 'high_risk_monitoring', text: 'No continued operation under high or unknown risk', monitorOnly: true, after: ['missing_risk'] },
    { id: 'critical_bound_monitoring', text: 'Forecast upper bound stays below critical for continued operation', monitorOnly: true, after: ['missing_risk'] },
  ] },
  { name: 'Cost', rules: [
    { id: 'missing_costs', text: 'Every action was costed numerically' },
    { id: 'infeasible_action', text: 'The proposed action is feasible', after: ['missing_costs'] },
  ] },
]

export interface RuleRow { id: string; text: string; state: RuleState; detail?: string }

export function ruleRows(proposal: Schema['Recommendation'], safety: Schema['SafetyDecision']): { name: string; rows: RuleRow[] }[] {
  const applied = new Map(safety.applied_rule_ids.map((id, i) => [id, safety.reasons[i]]))
  const human = proposal.action === 'urgent_human_review'
  const groups = RULE_GROUPS.map(group => ({
    name: group.name,
    rows: group.rules.map((rule): RuleRow => {
      if (applied.has(rule.id)) return { id: rule.id, text: rule.text, state: 'blocked', detail: applied.get(rule.id) }
      if (human && !rule.always) return { id: rule.id, text: rule.text, state: 'skipped', detail: 'Not needed: the proposal already asks for human review.' }
      if (rule.monitorOnly && proposal.action !== 'continue_monitoring') return { id: rule.id, text: rule.text, state: 'skipped', detail: 'Applies only to continue-monitoring advice.' }
      if (rule.after?.some(id => applied.has(id))) return { id: rule.id, text: rule.text, state: 'skipped', detail: 'Not checked after a prerequisite failed.' }
      return { id: rule.id, text: rule.text, state: 'passed' }
    }),
  }))
  // Never hide a blocking rule this catalog does not know about.
  const known = new Set(RULE_GROUPS.flatMap(group => group.rules.map(rule => rule.id)))
  const other = [...applied].filter(([id]) => !known.has(id))
  if (other.length) groups.push({ name: 'Other', rows: other.map(([id, reason]) => ({ id, text: reason ?? id, state: 'blocked', detail: reason })) })
  return groups
}
