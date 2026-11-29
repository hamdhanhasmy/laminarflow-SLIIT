import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Case, Event } from '../api/client'
import { deriveStage, evidenceRefs } from '../lib/agents'
import { ruleRows } from '../lib/policy'
import { InvestigationPage } from '../pages/InvestigationPage'
import { completeCase, time } from './fixtures'

vi.mock('../api/client', () => ({ api: { sensors: vi.fn(() => new Promise(() => {})) } }))
afterEach(cleanup)

const ev = (seq: number, agent: string, event_type: string, summary = `${agent} ${event_type}`, evidence_ids: string[] = []): Event => ({
  case_id: 'case-1', seq, timestamp: new Date(Date.parse(time) + seq * 1000).toISOString(), agent, event_type, summary, evidence_ids, payload: {},
})

/** A shortened six-role run with one follow-up round, shaped like a recorded live case. */
const run: Event[] = [
  ev(1, 'system', 'case_started', 'Investigation started; sensor data is simulated.'),
  ev(2, 'fleet', 'agent_started'), ev(3, 'fleet', 'model_response'), ev(4, 'fleet', 'selection', 'Selected R1/J1.'),
  ev(5, 'fleet', 'agent_completed'), ev(6, 'fleet', 'transition', 'Selected a joint; plan the initial sensor checks.'),
  ev(7, 'planner', 'agent_started'), ev(8, 'planner', 'model_response'), ev(9, 'planner', 'test_plan', 'vibration_analysis: check spectrum'),
  ev(10, 'planner', 'agent_completed'), ev(11, 'planner', 'transition', 'Execute the planned checks.'),
  ev(12, 'planner', 'tool_requested', 'Requested vibration_analysis.'), ev(13, 'planner', 'tool_completed', 'Dominant 87.5 Hz.', ['ev-vib']),
  ev(14, 'tools', 'transition', 'Checks completed; assess the new evidence.'),
  ev(15, 'investigator', 'agent_started'), ev(16, 'investigator', 'model_response'),
  ev(17, 'investigator', 'assessment', 'E1 shows a high-frequency peak.', ['ev-vib']),
  ev(18, 'investigator', 'agent_completed'), ev(19, 'investigator', 'transition', 'Evidence remains unresolved; return to planning for a follow-up.'),
  ev(20, 'planner', 'agent_started'), ev(21, 'planner', 'model_response'), ev(22, 'planner', 'agent_completed'),
  ev(23, 'planner', 'tool_requested', 'Requested thermal_analysis.'), ev(24, 'planner', 'tool_completed', 'Temperature steady.', ['ev-temp']),
  ev(25, 'tools', 'transition', 'Checks completed; assess the new evidence.'),
  ev(26, 'investigator', 'agent_started'), ev(27, 'investigator', 'model_response'), ev(28, 'investigator', 'agent_completed'),
  ev(29, 'risk', 'agent_started'), ev(30, 'risk', 'model_response'),
  ev(31, 'risk', 'tool_requested', 'Requested forecast_risk.'), ev(32, 'risk', 'tool_completed', 'High risk.', ['ev-risk']),
  ev(33, 'risk_interpretation', 'model_response'), ev(34, 'risk', 'agent_completed'),
  ev(35, 'economics', 'agent_started'), ev(36, 'economics', 'agent_completed'),
  ev(37, 'decision', 'agent_started'), ev(38, 'decision', 'model_response'), ev(39, 'decision', 'proposal', 'Proposed monitoring; see E1.'),
  ev(40, 'decision', 'agent_completed'), ev(41, 'policy', 'safety_reviewed', 'Policy routed the case to human review.'),
  ev(42, 'system', 'case_finished', 'Investigation ended: needs_human_review.'),
]

describe('agent pipeline', () => {
  it('follows a finished run, including the follow-up loop', () => {
    const stage = deriveStage(run, 'multi')
    expect(stage.finished).toBe(true)
    expect(stage.active).toBeNull()
    expect(stage.followups).toBe(1)
    expect(stage.nodes.planner.visits).toBe(2)
    expect(stage.modelCalls).toBe(8)
    expect(stage.toolCalls).toBe(3)
    expect(Object.values(stage.nodes).every(node => node.state === 'done')).toBe(true)
    expect(stage.lastAt! - stage.startedAt!).toBe(41_000)
  })

  it('shows which agent or tool is working mid-run', () => {
    expect(deriveStage(run.slice(0, 12), 'multi')).toMatchObject({ active: 'tools', tool: 'vibration_analysis' })
    const reasoning = deriveStage(run.slice(0, 16), 'multi')
    expect(reasoning.active).toBe('investigator')
    expect(reasoning.nodes.tools.state).toBe('done')
    // After its forecast tool returns, the risk agent resumes reasoning.
    expect(deriveStage(run.slice(0, 32), 'multi').active).toBe('risk')
  })

  it('marks a failing role and numbers evidence in collection order', () => {
    const failure = ev(17, 'investigator', 'invalid_model_output', 'Model returned an invalid structured response.')
    expect(deriveStage([...run.slice(0, 16), failure], 'multi').nodes.investigator.state).toBe('error')
    expect([...evidenceRefs(run, null)]).toEqual([['ev-vib', 'E1'], ['ev-temp', 'E2'], ['ev-risk', 'E3']])
  })
})

describe('safety gate checklist', () => {
  it('marks only the backend-applied rules as blocked', () => {
    const rows = ruleRows(completeCase.proposal!, completeCase.safety!).flatMap(group => group.rows)
    expect(rows.filter(row => row.state === 'blocked').map(row => row.id)).toEqual(['high_risk_monitoring'])
    expect(rows.every(row => row.state !== 'skipped')).toBe(true)
  })

  it('skips rules that the policy does not evaluate', () => {
    const inspect = { ...completeCase.proposal!, action: 'inspect_now' as const }
    const missingRisk = { allowed: false, blocked_actions: [], reasons: ['Risk is unavailable.'], applied_rule_ids: ['missing_risk'] }
    const rows = ruleRows(inspect, missingRisk).flatMap(group => group.rows)
    const state = (id: string) => rows.find(row => row.id === id)?.state
    expect(state('missing_risk')).toBe('blocked')
    expect(state('unknown_risk')).toBe('skipped')
    expect(state('high_risk_monitoring')).toBe('skipped')
    const human = ruleRows({ ...inspect, action: 'urgent_human_review' }, { ...missingRisk, reasons: [], applied_rule_ids: [] }).flatMap(group => group.rows)
    expect(human.filter(row => row.state === 'passed').map(row => row.id)).toEqual(['unknown_evidence_reference'])
  })

  it('never hides an unknown blocking rule', () => {
    const groups = ruleRows(completeCase.proposal!, { allowed: false, blocked_actions: [], reasons: ['New rule fired.'], applied_rule_ids: ['new_rule'] })
    expect(groups.at(-1)).toMatchObject({ name: 'Other', rows: [{ id: 'new_rule', state: 'blocked' }] })
  })
})

describe('live investigation view', () => {
  const page = (current: Case, events: Event[]) =>
    render(<InvestigationPage current={current} events={events} reviews={[]} busy={false} onReview={async () => {}} />)
  const section = (name: string) => screen.getByRole('heading', { name }).closest('section')!

  it('narrates a running case: active agent, loop, handoffs, and evidence refs', () => {
    page({ ...completeCase, status: 'investigating' }, run.slice(0, 20))
    const stage = section('Agent pipeline')
    expect(within(stage).getByRole('status')).toHaveTextContent('Test planner is choosing which numerical checks to run…')
    expect(within(stage).getByLabelText('Follow-up loop')).toHaveTextContent('1 follow-up round')

    const feed = section('Agent conversation')
    const handoff = [...feed.querySelectorAll('.handoff-route')].map(item => item.textContent)
    expect(handoff).toContain('Investigator → to Test planner')
    expect(within(feed).getAllByRole('link', { name: 'E1' })[0]).toHaveAttribute('href', '#evidence-ev-vib')
    expect(within(feed).getByRole('status')).toHaveTextContent('Test planner is thinking')
  })

  it('shows the finished verdict and the safety-gate checklist', () => {
    page(completeCase, run)
    expect(within(section('Agent pipeline')).getByRole('status')).toHaveTextContent('Finished in 41.0 s · escalated to an engineer for review.')
    const decision = section('Decision and safety policy')
    expect(within(decision).getByText('17 passed · 1 blocked · 0 not applicable')).toBeInTheDocument()
    expect(within(decision).getByRole('img', { name: 'Blocked' }).closest('li')).toHaveTextContent('No continued operation under high or unknown risk')
  })
})
