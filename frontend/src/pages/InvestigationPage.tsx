import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { api, type Case, type Event, type Review, type Schema, type Sensors } from '../api/client'
import { AgentFeed, LiveEvidence } from '../components/AgentFeed'
import { AgentStage } from '../components/AgentStage'
import { CostComparison, DecisionPanel, EvidenceList, Hypotheses, RiskPanel, UsagePanel } from '../components/CaseSections'
import { SensorCharts } from '../components/SensorCharts'
import { Badge, EmptyState, ErrorState } from '../components/States'
import { evidenceRefs } from '../lib/agents'
import { caseStatus, label, num } from '../lib/format'

interface Props {
  current: Case | null
  events: Event[]
  reviews: Review[]
  busy: boolean
  onReview: (body: Schema['ReviewRequest']) => Promise<void>
}

function SelectedJoint({ current }: { current: Case }) {
  const selection = current.selection
  const [sensors, setSensors] = useState<Sensors | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!selection) return
    let active = true
    api.sensors(current.run_id, selection.robot_id, selection.joint_id)
      .then(data => { if (active) { setSensors(data); setError('') } })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : 'Sensor request failed') })
    return () => { active = false }
  }, [current.run_id, selection])
  if (!selection) return null
  const metrics = Object.entries(selection.supporting_metrics ?? {})
  return <section className="panel">
    <div className="section-title"><h3>Selected joint: {selection.robot_id} / {selection.joint_id}</h3>
      <span className="muted">Priority score {num(selection.priority_score, 2)}</span></div>
    <p>{selection.rationale}</p>
    {!!metrics.length && <p className="muted small">{metrics.map(([k, v]) => `${k}: ${num(v, 3)}`).join(' · ')}</p>}
    {error && <ErrorState message={error} />}
    {sensors && sensors.robot_id === selection.robot_id && sensors.joint_id === selection.joint_id && <SensorCharts sensors={sensors} />}
  </section>
}

function ReviewPanel({ current, reviews, busy, onReview }: Omit<Props, 'events' | 'current'> & { current: Case }) {
  const [reviewer, setReviewer] = useState('')
  const [reason, setReason] = useState('')
  const [decision, setDecision] = useState<'approve' | 'defer' | 'reject'>('defer')
  const finished = ['completed', 'needs_human_review'].includes(current.status)
  async function submit(event: FormEvent) {
    event.preventDefault()
    await onReview({ reviewer_name: reviewer.trim(), reason: reason.trim(), decision })
    setReason('')
  }
  return <section className="panel"><div className="section-title"><h3>Human review</h3>
    <Badge status={current.review_status === 'approved' ? 'good' : current.review_status === 'rejected' ? 'critical' : 'warning'}>{label(current.review_status)}</Badge></div>
    <p className="muted">Records an engineer's judgment of the final recommendation. Approving never sends a command to a robot.</p>
    {!finished && <p className="muted">{current.status === 'failed' ? 'Failed investigations cannot be reviewed; create a new case to retry.' : 'Reviews open when the investigation finishes.'}</p>}
    <form className="review-form" onSubmit={event => void submit(event)}>
      <label>Reviewer<input required value={reviewer} maxLength={100} onChange={e => setReviewer(e.target.value)} /></label>
      <label>Decision<select value={decision} onChange={e => setDecision(e.target.value as typeof decision)}><option value="defer">Defer</option><option value="approve">Approve</option><option value="reject">Reject</option></select></label>
      <label className="reason">Reason<textarea required value={reason} maxLength={2000} onChange={e => setReason(e.target.value)} /></label>
      <button disabled={!finished || busy || !reviewer.trim() || !reason.trim()}>Save review</button>
    </form>
    {!reviews.length ? <p className="muted">No reviews recorded yet.</p> : <ol className="reviews">{reviews.map(review => <li className="review-record" key={review.id}>
      <strong>{review.reviewer_name} · {label(review.decision)}</strong><p>{review.reason}</p><small>{new Date(review.created_at).toLocaleString()}</small>
    </li>)}</ol>}
  </section>
}

export function InvestigationPage({ current, events, reviews, busy, onReview }: Props) {
  const refs = useMemo(() => evidenceRefs(events, current), [events, current])
  if (!current) return <EmptyState title="No investigation selected">Create a simulated run and start an investigation, or reopen a saved case using its case ID.</EmptyState>
  const evidence = current.evidence ?? []
  // The full case record is saved when the run ends; until then the live views carry the story.
  const running = ['queued', 'investigating'].includes(current.status)
  return <>
    <section className="panel">
      <div className="section-title"><h2>Investigation record</h2><Badge status={caseStatus[current.status]}>{label(current.status)}</Badge></div>
      <p className="record-id">Case {current.id}</p>
      <p className="muted">{current.system === 'multi' ? 'Six-role workflow' : 'Single-agent baseline'} · {current.llm_mode} mode
        {current.fixture_only ? ' · wiring fixture data' : ' · simulated data'} · started {new Date(current.created_at).toLocaleString()}</p>
      {current.status === 'needs_human_review' && <p className="callout warning">The final advice is urgent human review or needs an engineer's sign-off. See the safety gate below.</p>}
      {current.status === 'failed' && <ErrorState message={`Investigation failed. ${(current.errors ?? []).join(' ')}`} />}
      {current.status !== 'failed' && !!current.errors?.length && <div className="callout warning"><strong>Workflow issues</strong><ul>{current.errors.map(e => <li key={e}>{e}</li>)}</ul></div>}
    </section>
    <AgentStage current={current} events={events} />
    <div className="detail-grid feed-grid">
      <AgentFeed current={current} events={events} refs={refs} />
      {running ? <LiveEvidence events={events} refs={refs} /> : <Hypotheses hypotheses={current.hypotheses ?? []} evidence={evidence} />}
    </div>
    {!running && <>
      <DecisionPanel current={current} refs={refs} />
      <SelectedJoint current={current} />
      <EvidenceList evidence={evidence} refs={refs} />
      <div className="detail-grid">
        <RiskPanel risk={current.risk} />
        <CostComparison costs={current.action_costs ?? []} proposed={current.proposal?.action} />
      </div>
      <UsagePanel usage={current.usage} />
    </>}
    <ReviewPanel current={current} reviews={reviews} busy={busy} onReview={onReview} />
  </>
}
