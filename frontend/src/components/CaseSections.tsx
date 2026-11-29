import type { CSSProperties } from 'react'
import type { Case, Schema } from '../api/client'
import { label, num, qualityStatus, riskStatus, shortId } from '../lib/format'
import { ruleRows, type RuleState } from '../lib/policy'
import { RefText } from './Live'
import { SERIES } from './SensorCharts'
import { Badge } from './States'

type Evidence = Schema['Evidence']

function EvidenceLinks({ ids, evidence, tone, refs }: { ids: string[]; evidence?: Map<string, Evidence>; tone?: 'support' | 'contra'; refs?: Map<string, string> }) {
  return <span className="chips">{ids.map(id => {
    const item = evidence?.get(id)
    return <a key={id} className={`chip ${tone ?? ''}`} href={`#evidence-${id}`}>
      {item ? `${label(item.tool_name)} · ${item.quality}` : refs?.get(id) ?? `evidence ${shortId(id)}`}
    </a>
  })}</span>
}

export function Hypotheses({ hypotheses, evidence }: { hypotheses: Schema['Hypothesis'][]; evidence: Evidence[] }) {
  const byId = new Map(evidence.map(item => [item.id ?? '', item]))
  const ranked = [...hypotheses].sort((a, b) => b.confidence - a.confidence)
  return <section className="panel"><h3>Hypotheses</h3>
    {!ranked.length ? <p className="muted">No hypotheses were compared for this case.</p> : <>
      <p className="muted">Ranking scores are uncalibrated and are not failure probabilities.</p>
      <ol className="hypotheses">{ranked.map((item, index) => <li key={item.cause} className={index === 0 ? 'lead' : ''}>
        <div className="hypothesis-head"><strong>{label(item.cause)}</strong>{index === 0 && <Badge status="neutral">Leading</Badge>}
          <span className="score">{num(item.confidence, 2)}</span></div>
        <div className="score-track" aria-hidden="true"><div className="score-fill" style={{ width: `${Math.max(0, Math.min(1, item.confidence)) * 100}%` }} /></div>
        <p>{item.explanation}</p>
        <div className="evidence-sides">
          <div><span className="side-label">Supporting</span>{item.supporting_evidence_ids?.length
            ? <EvidenceLinks ids={item.supporting_evidence_ids} evidence={byId} tone="support" /> : <span className="muted"> none</span>}</div>
          <div><span className="side-label">Contradicting</span>{item.contradicting_evidence_ids?.length
            ? <EvidenceLinks ids={item.contradicting_evidence_ids} evidence={byId} tone="contra" /> : <span className="muted"> none</span>}</div>
        </div>
      </li>)}</ol></>}
  </section>
}

function MetricValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <span className="muted">not available</span>
  if (typeof value === 'number') return <>{num(value, 4)}</>
  if (typeof value === 'boolean') return <>{value ? 'yes' : 'no'}</>
  if (typeof value === 'string') return <>{value}</>
  return <code>{JSON.stringify(value)}</code>
}

export function EvidenceList({ evidence, refs }: { evidence: Evidence[]; refs?: Map<string, string> }) {
  return <section className="panel"><h3>Evidence ({evidence.length})</h3>
    {!evidence.length && <p className="muted">No tool evidence has been collected.</p>}
    <div className="evidence-grid">{evidence.map(item => <article key={item.id} id={`evidence-${item.id}`} className="evidence-card">
      <div className="evidence-head"><strong>{refs?.get(item.id ?? '') && <span className="ref">{refs.get(item.id ?? '')}</span>}{label(item.tool_name)}</strong>
        <Badge status={qualityStatus[item.quality]}>{label(item.quality)}</Badge></div>
      <p>{item.summary}</p>
      {!!Object.keys(item.metrics ?? {}).length && <dl className="metrics">{Object.entries(item.metrics ?? {}).map(([key, value]) =>
        <div key={key}><dt>{key}</dt><dd><MetricValue value={value} /></dd></div>)}</dl>}
      <p className="muted small">{item.robot_id}/{item.joint_id} · window {item.source_window} · id {shortId(item.id)}</p>
    </article>)}</div>
  </section>
}

export function RiskPanel({ risk }: { risk: Schema['RiskEstimate'] | null | undefined }) {
  if (!risk) return <section className="panel"><h3>Risk forecast</h3><p className="muted">No risk forecast was recorded. The policy treats missing risk as unsafe for continued operation.</p></section>
  const hasBounds = risk.lower_bound !== null && risk.upper_bound !== null
  const pct = (value: number | null) => `${Math.max(0, Math.min(1, value ?? 0)) * 100}%`
  return <section className="panel"><h3>Risk forecast</h3>
    <div className="risk-head"><Badge status={riskStatus[risk.risk_band]}>{label(risk.risk_band)} risk</Badge>
      <span className="muted">over {num(risk.horizon_s, 0)} simulated seconds</span></div>
    <p>Projected stress index <strong>{num(risk.projected_degradation, 3)}</strong>
      {hasBounds && <> · sensitivity bounds <strong>{num(risk.lower_bound, 3)}</strong>–<strong>{num(risk.upper_bound, 3)}</strong></>}</p>
    {hasBounds && <div className="range" role="img" aria-label={`Bounds ${num(risk.lower_bound, 3)} to ${num(risk.upper_bound, 3)} on a 0 to 1 scale`}>
      <div className="range-band" style={{ left: pct(risk.lower_bound), width: `calc(${pct(risk.upper_bound)} - ${pct(risk.lower_bound)})` }} />
      {risk.projected_degradation !== null && <div className="range-mark" style={{ left: pct(risk.projected_degradation) }} />}
      <span className="range-axis"><span>0</span><span>0.5</span><span>1</span></span>
    </div>}
    <p className="muted small">Method: {risk.method}. A simulated stress index, not a failure date or probability.</p>
    {!!risk.assumptions.length && <details><summary>Assumptions ({risk.assumptions.length})</summary><ul>{risk.assumptions.map(a => <li key={a}>{a}</li>)}</ul></details>}
  </section>
}

const PARTS = [
  { key: 'direct_cost', name: 'Direct' },
  { key: 'downtime_cost', name: 'Downtime' },
  { key: 'expected_failure_loss', name: 'Expected failure loss' },
] as const

export function CostComparison({ costs, proposed }: { costs: Schema['ActionCost'][]; proposed?: Schema['Action'] }) {
  if (!costs.length) return <section className="panel"><h3>Maintenance cost comparison</h3><p className="muted">No numerical action comparison was recorded.</p></section>
  const rows = [...costs].sort((a, b) => a.total_expected_cost - b.total_expected_cost)
  const max = Math.max(...rows.map(row => row.total_expected_cost), 1)
  return <section className="panel"><h3>Maintenance cost comparison</h3>
    <p className="muted">Illustrative simulation units from the economics tool, sorted by modeled total.</p>
    <div className="legend">{PARTS.map((part, i) => <span key={part.key}><i style={{ background: SERIES[i] }} />{part.name}</span>)}</div>
    <div className="table-scroll"><table className="cost-table">
      <thead><tr><th>Action</th><th>Direct</th><th>Downtime</th><th>Failure loss</th><th>Total</th><th className="bar-col">Breakdown</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.action} className={row.feasible ? '' : 'infeasible'}>
        <td>{label(row.action)}{row.action === proposed && <Badge status="neutral">Proposed</Badge>}{!row.feasible && <Badge status="critical">Not feasible</Badge>}</td>
        <td>{num(row.direct_cost)}</td><td>{num(row.downtime_cost)}</td><td>{num(row.expected_failure_loss)}</td><td><strong>{num(row.total_expected_cost)}</strong></td>
        <td className="bar-col"><div className="stack" title={`${label(row.action)}: ${num(row.total_expected_cost)} total`}>
          {PARTS.map((part, i) => row[part.key] > 0 && <span key={part.key} style={{ width: `${(row[part.key] / max) * 100}%`, background: SERIES[i] }} />)}
        </div></td>
      </tr>)}</tbody>
    </table></div>
    {!!rows[0]?.assumptions.length && <details><summary>Cost assumptions</summary><ul>{rows[0].assumptions.map(a => <li key={a}>{a}</li>)}</ul></details>}
  </section>
}

function RecommendationView({ item, refs }: { item: Schema['Recommendation']; refs: Map<string, string> }) {
  return <>
    <p className="recommendation">{label(item.action)}</p>
    <p className="muted">Diagnosis: <strong>{label(item.diagnosis)}</strong></p>
    <p><RefText text={item.rationale} refs={refs} /></p>
    {!!item.evidence_ids?.length && <p className="small">Cites: <EvidenceLinks ids={item.evidence_ids} refs={refs} /></p>}
    {!!item.alternatives_considered?.length && <p className="muted small">Alternatives weighed: {item.alternatives_considered.map(label).join(', ')}</p>}
    {!!item.uncertainty_notes?.length && <><p className="side-label">Uncertainty</p><ul>{item.uncertainty_notes.map(note => <li key={note}>{note}</li>)}</ul></>}
  </>
}

const GATE_ICON: Record<RuleState, string> = { passed: '✓', blocked: '✕', skipped: '–' }
const GATE_TEXT: Record<RuleState, string> = { passed: 'Passed', blocked: 'Blocked', skipped: 'Not applicable' }

function SafetyGate({ proposal, safety }: { proposal: Schema['Recommendation'] | null | undefined; safety: Schema['SafetyDecision'] }) {
  const verdict = <Badge status={safety.allowed ? 'good' : 'warning'}>{safety.allowed ? 'Proposal permitted' : 'Human review required'}</Badge>
  if (!proposal) return <>{verdict}<ul>{safety.reasons.map((reason, i) => <li key={reason}>{reason} <code className="rule">{safety.applied_rule_ids[i]}</code></li>)}</ul></>
  const groups = ruleRows(proposal, safety)
  const rows = groups.flatMap(group => group.rows)
  const count = (state: RuleState) => rows.filter(row => row.state === state).length
  let index = 0
  return <>{verdict}
    <p className="gate-summary">{count('passed')} passed · {count('blocked')} blocked · {count('skipped')} not applicable</p>
    {groups.map(group => <div key={group.name} className="gate-group"><p className="side-label">{group.name}</p>
      <ul className="gate-list">{group.rows.map(row => <li key={row.id} className={`gate-row gate-${row.state}`} style={{ '--i': index++ } as CSSProperties}>
        <span className="gate-icon" role="img" aria-label={GATE_TEXT[row.state]}>{GATE_ICON[row.state]}</span>
        <span>{row.text}{row.state === 'blocked' && <><br /><small>{row.detail}</small> <code className="rule">{row.id}</code></>}
          {row.state === 'skipped' && <><br /><small className="muted">{row.detail}</small></>}</span>
      </li>)}</ul></div>)}
    {!!safety.blocked_actions.length && <p className="muted small">Blocked: {safety.blocked_actions.map(label).join(', ')}</p>}
  </>
}

export function DecisionPanel({ current, refs }: { current: Case; refs: Map<string, string> }) {
  const { proposal, safety, recommendation } = current
  return <section className="panel"><h3>Decision and safety policy</h3>
    <p className="muted small">The AI proposes; fixed rules outside every model decide whether the proposal stands.</p>
    <div className="decision-grid">
      <div><p className="step-label">1 · Agent proposal</p>{proposal ? <RecommendationView item={proposal} refs={refs} /> : <p className="muted">No proposal was produced.</p>}</div>
      <div><p className="step-label">2 · Safety gate</p>{safety ? <SafetyGate proposal={proposal} safety={safety} /> : <p className="muted">The policy has not run yet.</p>}</div>
      <div className={`final${recommendation ? ` final-${recommendation.action === 'urgent_human_review' ? 'review' : 'ok'}` : ''}`}><p className="step-label">3 · Final recommendation</p>{recommendation ? <RecommendationView item={recommendation} refs={refs} /> : <p className="muted">Pending.</p>}</div>
    </div>
  </section>
}

export function UsagePanel({ usage }: { usage: Schema['Usage'] | undefined }) {
  if (!usage) return null
  const measured = (value: number | null | undefined, digits = 0) => (value === null || value === undefined ? 'not measured' : num(value, digits))
  return <section className="panel usage"><h3>Run usage</h3><dl className="metrics">
    <div><dt>Model</dt><dd>{usage.model ?? 'stub / none'}</dd></div>
    <div><dt>Model requests</dt><dd>{usage.model_requests}</dd></div>
    <div><dt>Tool calls</dt><dd>{usage.tool_calls}</dd></div>
    <div><dt>Latency</dt><dd>{num(usage.latency_ms / 1000, 2)} s</dd></div>
    <div><dt>Input tokens</dt><dd>{measured(usage.input_tokens)}</dd></div>
    <div><dt>Output tokens</dt><dd>{measured(usage.output_tokens)}</dd></div>
    <div><dt>Estimated cost</dt><dd>{measured(usage.estimated_cost, 4)}</dd></div>
  </dl></section>
}
