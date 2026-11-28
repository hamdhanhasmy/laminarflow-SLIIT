import { useState, type FormEvent } from 'react'
import type { Case, Event, Review, Schema } from '../api/client'
import { EmptyState } from '../components/States'

interface Props {
  current: Case | null
  events: Event[]
  reviews: Review[]
  busy: boolean
  onReview: (body: Schema['ReviewRequest']) => Promise<void>
}

export function InvestigationPage({ current, events, reviews, busy, onReview }: Props) {
  const [reviewer, setReviewer] = useState('')
  const [reason, setReason] = useState('')
  const [decision, setDecision] = useState<'approve' | 'defer' | 'reject'>('defer')
  if (!current) return <EmptyState title="No investigation selected">Create a fleet and start an investigation, or reopen a saved case using its case ID.</EmptyState>
  const finished = ['completed', 'needs_human_review'].includes(current.status)
  async function submit(event: FormEvent) {
    event.preventDefault()
    await onReview({ reviewer_name: reviewer.trim(), reason: reason.trim(), decision })
  }
  return <>
    <section className="panel"><div className="section-title"><h2>Investigation record</h2><span className="tag">{current.status.replaceAll('_', ' ')}</span></div>
      <p className="record-id">{current.id}</p><p className="muted">{current.system === 'multi' ? 'Six-role workflow' : 'Single-agent baseline'} · {current.llm_mode} mode · {current.review_status.replaceAll('_', ' ')}</p>
      {current.selection && <p>Selected: {current.selection.robot_id} / {current.selection.joint_id} — {current.selection.rationale}</p>}
    </section>
    <div className="detail-grid"><section className="panel"><h3>Agent activity</h3>
      {!events.length && <p className="muted">Waiting for workflow events…</p>}
      <ol className="timeline">{events.map(item => <li key={item.seq}><span className="event-role">{item.agent}</span><p>{item.summary}</p><time>{item.timestamp ? new Date(item.timestamp).toLocaleTimeString() : 'Time unavailable'}</time></li>)}</ol>
    </section><section className="panel"><h3>Recommendation</h3>
      {current.recommendation ? <><p className="recommendation">{current.recommendation.action.replaceAll('_', ' ')}</p><p>{current.recommendation.rationale}</p>
        <ul>{current.recommendation.uncertainty_notes?.map((note, i) => <li key={i}>{note}</li>)}</ul></> : <p className="muted">A recommendation will appear after the workflow finishes.</p>}
      <hr /><h3>Evidence and estimates</h3><p>{current.evidence?.length ?? 0} tool evidence records · {current.hypotheses?.length ?? 0} hypotheses</p>
      <p className="muted">{current.risk ? `Forecast: ${current.risk.risk_band} over ${current.risk.horizon_s}s` : 'Risk forecasting is not implemented yet.'}</p>
      <p className="muted">{current.action_costs?.length ? `${current.action_costs.length} numerical action comparisons` : 'Economic comparison is not implemented yet.'}</p>
      <p className="muted">Policy: {current.safety?.allowed ? 'Proposal permitted' : 'Human review required'}</p>
    </section></div>
    <section className="panel"><h3>Human review</h3><p className="muted">Record a review of the recommendation. No command is sent to a robot.</p>
      <form className="review-form" onSubmit={event => void submit(event)}>
        <label>Reviewer<input required value={reviewer} maxLength={100} onChange={e => setReviewer(e.target.value)} /></label>
        <label>Decision<select value={decision} onChange={e => setDecision(e.target.value as typeof decision)}><option value="defer">Defer</option><option value="approve">Approve</option><option value="reject">Reject</option></select></label>
        <label className="reason">Reason<textarea required value={reason} maxLength={2000} onChange={e => setReason(e.target.value)} /></label>
        <button disabled={!finished || busy || !reviewer.trim() || !reason.trim()}>Save review</button>
      </form>
      {reviews.map(review => <div className="review-record" key={review.id}><strong>{review.reviewer_name} · {review.decision}</strong><p>{review.reason}</p><small>{new Date(review.created_at).toLocaleString()}</small></div>)}
    </section>
  </>
}
