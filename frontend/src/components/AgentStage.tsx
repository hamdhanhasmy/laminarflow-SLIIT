import { useMemo } from 'react'
import type { Case, Event } from '../api/client'
import { AGENTS, deriveStage, PIPELINES, type NodeId, type NodeState, type Stage } from '../lib/agents'
import { label, num } from '../lib/format'
import { formatDuration, useNow } from '../lib/live'

const STATE_TEXT: Record<NodeState, string> = { idle: 'Waiting', active: 'Working', done: 'Done', error: 'Stopped' }
const STATE_ICON: Record<NodeState, string> = { idle: '○', active: '●', done: '✓', error: '✕' }

/** One short, factual line per node from what that node has produced so far. */
function outcome(id: NodeId, stage: Stage, current: Case): string | null {
  const view = stage.nodes[id]
  if (view.state === 'idle') return null
  if (view.state === 'active') return id === 'tools' && stage.tool ? `Running ${label(stage.tool).toLowerCase()}` : 'Thinking…'
  if (view.state === 'error') return 'See workflow issues'
  const lead = [...(current.hypotheses ?? [])].sort((a, b) => b.confidence - a.confidence)[0]
  switch (id) {
    case 'fleet': return current.selection ? `Picked ${current.selection.robot_id}/${current.selection.joint_id}` : 'Joint selected'
    case 'planner': return `${view.visits} plan${view.visits === 1 ? '' : 's'} made`
    case 'tools': return `${stage.toolCalls} check${stage.toolCalls === 1 ? '' : 's'} run`
    case 'investigator': return lead ? `Leads: ${label(lead.cause).toLowerCase()}` : 'Assessed'
    case 'risk': return current.risk ? `${label(current.risk.risk_band)} risk` : 'Forecast made'
    case 'economics': return current.action_costs?.length ? `${current.action_costs.length} actions costed` : 'Costs compared'
    case 'decision': return current.proposal ? `Proposes ${label(current.proposal.action).toLowerCase()}` : 'Proposal made'
    case 'policy': return current.recommendation ? (current.recommendation.action === 'urgent_human_review' ? 'Routed to human review' : 'Accepted') : 'Checked'
    case 'single': return current.proposal ? `Proposes ${label(current.proposal.action).toLowerCase()}` : `${stage.modelCalls} turns`
  }
}

function headline(stage: Stage, current: Case, elapsed: string): string {
  const running = ['queued', 'investigating'].includes(current.status)
  if (running) {
    if (!stage.startedAt) return 'Queued: the investigation starts in a moment…'
    if (!stage.active) return 'Handing off to the next step…'
    const info = AGENTS[stage.active]
    if (stage.active === 'tools' && stage.tool) {
      const joint = current.selection ? ` on ${current.selection.robot_id}/${current.selection.joint_id}` : ''
      return `Sensor tools: running ${label(stage.tool).toLowerCase()}${joint}…`
    }
    return `${info.name} is ${info.working}…`
  }
  if (current.status === 'failed') return `Stopped after ${elapsed}. See the workflow issues below.`
  const final = current.recommendation
  if (!final) return `Finished in ${elapsed}.`
  if (final.action === 'urgent_human_review') return `Finished in ${elapsed} · escalated to an engineer for review.`
  return `Finished in ${elapsed} · ${label(final.action)} (${label(final.diagnosis).toLowerCase()}).`
}

export function AgentStage({ current, events }: { current: Case; events: Event[] }) {
  const running = ['queued', 'investigating'].includes(current.status)
  const stage = useMemo(() => deriveStage(events, current.system), [events, current.system])
  const now = useNow(running)
  const order = PIPELINES[current.system]
  const end = running ? now : stage.lastAt
  const elapsed = formatDuration(stage.startedAt !== null && end !== null ? end - stage.startedAt : null)
  const usage = current.usage
  const tokens = typeof usage?.input_tokens === 'number' && typeof usage.output_tokens === 'number' ? usage.input_tokens + usage.output_tokens : null
  const multi = current.system === 'multi'
  const looping = multi && stage.followups > 0 && (stage.active === 'planner' || stage.active === 'tools')
  const finalTone = current.status === 'failed' ? 'critical' : current.status === 'needs_human_review' ? 'warning' : 'good'

  return <section className="panel stage" aria-labelledby="stage-title">
    <div className="section-title"><h2 id="stage-title">Agent pipeline</h2>
      <span className="muted">{multi ? 'Six specialised agents · numerical tools · fixed safety rules' : 'One general agent · the same tools · the same safety rules'}</span></div>
    <ol className={`pipeline pipeline-${current.system}`}>
      {order.map((id, index) => {
        const view = stage.nodes[id]
        const info = AGENTS[id]
        const line = outcome(id, stage, current)
        return <li key={id} className={`node node-${view.state}${index === order.length - 1 ? ' node-end' : ''}`} aria-current={stage.active === id ? 'step' : undefined}>
          <div className="node-top"><span className="node-mark" aria-hidden="true">{info.mark}</span>
            {view.visits > 1 && id !== 'policy' && <span className="node-visits" title={`Ran ${view.visits} times`}>×{view.visits}</span>}</div>
          <strong className="node-name">{info.name}</strong>
          <span className="node-role">{info.role}</span>
          <span className="node-state"><span aria-hidden="true">{STATE_ICON[view.state]}</span> {STATE_TEXT[view.state]}</span>
          {line && <span className="node-line" title={line}>{line}</span>}
        </li>
      })}
      {multi && <li className={`loop${stage.followups ? ' loop-used' : ''}${looping ? ' loop-active' : ''}`} aria-label="Follow-up loop">
        <span>↺ {stage.followups
          ? `Investigator sent the case back for ${stage.followups} follow-up round${stage.followups === 1 ? '' : 's'}`
          : 'Follow-up loop: the investigator returns to the planner while evidence is unresolved'}</span>
      </li>}
    </ol>
    <div className="stage-foot">
      <p className={`now ${running ? 'now-live' : `now-${finalTone}`}`} role="status" aria-live="polite">{headline(stage, current, elapsed)}</p>
      <dl className="counters">
        <div><dt>Elapsed</dt><dd>{elapsed}</dd></div>
        <div><dt>Model calls</dt><dd>{stage.modelCalls}</dd></div>
        <div><dt>Tool calls</dt><dd>{stage.toolCalls}</dd></div>
        <div><dt>Tokens</dt><dd title={running ? 'Reported when the run finishes' : undefined}>{tokens === null ? '—' : num(tokens, 0)}</dd></div>
        <div><dt>Est. model cost</dt><dd title={running ? 'Reported when the run finishes' : undefined}>
          {usage?.estimated_cost === null || usage?.estimated_cost === undefined ? '—' : `$${usage.estimated_cost.toFixed(4)}`}</dd></div>
      </dl>
    </div>
  </section>
}
