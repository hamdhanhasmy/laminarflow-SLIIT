import { useEffect, useMemo, useRef, useState } from 'react'
import type { Case, Event } from '../api/client'
import { AGENTS, deriveStage, isFailure, nodeOf, requestedTool, roleOf, type NodeId } from '../lib/agents'
import { label } from '../lib/format'
import { RefText, RevealText } from './Live'
import { Badge } from './States'

const SPEECH = new Set(['selection', 'test_plan', 'assessment', 'forecast_interpreted', 'costs_interpreted', 'proposal'])
const NOTES = new Set(['plan_normalized', 'assessment_normalized', 'step_normalized', 'request_retry'])
const HIDDEN = new Set(['agent_started', 'agent_completed', 'model_response'])

type Item =
  | { kind: 'speech' | 'note' | 'failure' | 'system' | 'policy'; event: Event }
  | { kind: 'handoff'; event: Event; to: NodeId | null }
  | { kind: 'tool'; event: Event; tool: string | null; done: Event | null }

function buildItems(events: Event[]): Item[] {
  const items: Item[] = []
  events.forEach((event, index) => {
    const type = event.event_type
    if (HIDDEN.has(type)) return
    if (type === 'tool_requested') { items.push({ kind: 'tool', event, tool: requestedTool(event), done: null }); return }
    if (type === 'tool_completed') {
      const pending = [...items].reverse().find(item => item.kind === 'tool' && !item.done && item.event.agent === event.agent)
      if (pending && pending.kind === 'tool') pending.done = event
      else items.push({ kind: 'tool', event, tool: null, done: event })
      return
    }
    if (type === 'transition') {
      const next = events.slice(index + 1).find(item => item.event_type === 'agent_started' || item.event_type === 'tool_requested' || item.event_type === 'safety_reviewed')
      const to = next ? (next.event_type === 'tool_requested' ? 'tools' : nodeOf(next)) : null
      items.push(roleOf(event) ? { kind: 'handoff', event, to } : { kind: 'system', event })
      return
    }
    if (type === 'safety_reviewed') { items.push({ kind: 'policy', event }); return }
    if (SPEECH.has(type)) { items.push({ kind: 'speech', event }); return }
    if (NOTES.has(type)) { items.push({ kind: 'note', event }); return }
    if (!roleOf(event) || !isFailure(event)) { items.push({ kind: 'system', event }); return }
    items.push({ kind: 'failure', event })
  })
  return items
}

const who = (event: Event) => {
  const role = roleOf(event)
  return role ? AGENTS[role] : null
}
const clock = (event: Event) => event.timestamp ? new Date(event.timestamp).toLocaleTimeString() : ''

function Chips({ ids, refs }: { ids: string[] | undefined; refs: Map<string, string> }) {
  if (!ids?.length) return null
  return <span className="chips">{ids.map(id => <a key={id} className="chip" href={`#evidence-${id}`}>{refs.get(id) ?? 'evidence'}</a>)}</span>
}

function Message({ item, refs, animate }: { item: Item; refs: Map<string, string>; animate: boolean }) {
  const { event } = item
  const agent = who(event)
  switch (item.kind) {
    case 'speech':
      return <li className={`msg msg-speech msg-${event.event_type}`}>
        <span className="avatar" aria-hidden="true">{agent?.mark}</span>
        <div className="bubble"><div className="msg-head"><strong>{agent?.name}</strong><span className="msg-kind">{label(event.event_type)}</span><time>{clock(event)}</time></div>
          <p><RevealText text={event.summary} refs={refs} animate={animate} /></p><Chips ids={event.evidence_ids} refs={refs} /></div>
      </li>
    case 'tool': {
      const done = item.done
      const ref = done?.evidence_ids?.[0] ? refs.get(done.evidence_ids[0]) : undefined
      return <li className={`msg msg-tool${done ? '' : ' msg-running'}`}>
        <span className="avatar avatar-tool" aria-hidden="true">∑</span>
        <div><div className="msg-head"><code>{item.tool ?? 'tool'}</code>
          {done ? <>{ref && <a className="chip" href={`#evidence-${done.evidence_ids?.[0]}`}>{ref}</a>}<span className="msg-kind">for {agent?.name ?? event.agent}</span></>
            : <span className="msg-kind running-dots">running</span>}<time>{clock(done ?? event)}</time></div>
          {done && <p>{done.summary}</p>}</div>
      </li>
    }
    case 'handoff':
      return <li className="msg msg-handoff">
        <span className="handoff-route">{agent?.name ?? event.agent}{item.to && <> <span aria-hidden="true">→</span><span className="sr-only"> to</span> {AGENTS[item.to].name}</>}</span>
        <span className="handoff-text">{event.summary}</span><time>{clock(event)}</time>
      </li>
    case 'policy': {
      const accepted = /accepted/i.test(event.summary)
      return <li className="msg msg-policy">
        <span className="avatar avatar-policy" aria-hidden="true">§</span>
        <div className="bubble"><div className="msg-head"><strong>Safety gate</strong><Badge status={accepted ? 'good' : 'warning'}>{accepted ? 'Accepted' : 'Human review'}</Badge><time>{clock(event)}</time></div>
          <p>{event.summary}</p></div>
      </li>
    }
    case 'note':
      return <li className="msg msg-note"><span aria-hidden="true">⚑</span> <span><strong>{agent?.name ?? event.agent}</strong> output adjusted: <RefText text={event.summary} refs={refs} /></span></li>
    case 'failure':
      return <li className="msg msg-failure"><Badge status="critical">{label(event.event_type)}</Badge> <span><strong>{agent?.name ?? event.agent}</strong>: {event.summary}</span></li>
    case 'system':
      return <li className="msg msg-system"><span>{event.summary}</span><time>{clock(event)}</time></li>
  }
}

export function AgentFeed({ current, events, refs }: { current: Case; events: Event[]; refs: Map<string, string> }) {
  const running = ['queued', 'investigating'].includes(current.status)
  const items = useMemo(() => buildItems(events), [events])
  const stage = useMemo(() => deriveStage(events, current.system), [events, current.system])
  const list = useRef<HTMLOListElement>(null)
  // Messages recorded before this view opened are history; only ones arriving later animate.
  const [openedAt] = useState(() => Date.now())
  const arrivedLive = (event: Event) => running && Date.parse(event.timestamp ?? '') > openedAt - 1500

  // Follow the newest message during a live run unless the viewer scrolls up to read.
  const pinned = useRef(true)
  useEffect(() => {
    const element = list.current
    if (!element || !running) return
    const follow = () => { if (pinned.current) element.scrollTop = element.scrollHeight }
    const onScroll = () => { pinned.current = element.scrollHeight - element.scrollTop - element.clientHeight < 80 }
    follow()
    const observer = new MutationObserver(follow)
    observer.observe(element, { childList: true, subtree: true, characterData: true })
    element.addEventListener('scroll', onScroll)
    return () => { observer.disconnect(); element.removeEventListener('scroll', onScroll) }
  }, [running])

  const thinking = running && stage.active && stage.active !== 'tools' ? AGENTS[stage.active] : null
  return <section className="panel feed"><div className="section-title"><h3>Agent conversation</h3>
    <span className="muted small">{events.length} events · live from the workflow</span></div>
    {!events.length && <p className="muted">{running ? 'Waiting for the first workflow event…' : 'No events were recorded.'}</p>}
    <ol className="messages" ref={list}>{items.map(item => <Message key={item.event.seq} item={item} refs={refs}
      animate={arrivedLive(item.event)} />)}</ol>
    {thinking && <p className="thinking" role="status"><span className="avatar" aria-hidden="true">{thinking.mark}</span>
      {thinking.name} is thinking<span className="running-dots" aria-hidden="true" /></p>}
    {running && !thinking && <p role="status" className="muted loading">Investigation running · checking for new events…</p>}
  </section>
}

/** Tool results as they stream in, before the case record is saved at the end of the run. */
export function LiveEvidence({ events, refs }: { events: Event[]; refs: Map<string, string> }) {
  const results = events.filter(event => event.event_type === 'tool_completed')
  // Each result answers the latest request its role made before it.
  const toolFor = (done: Event) => {
    const request = events.filter(item => item.event_type === 'tool_requested' && item.agent === done.agent && item.seq < done.seq).at(-1)
    return request ? requestedTool(request) : null
  }
  return <section className="panel"><div className="section-title"><h3>Evidence so far</h3><span className="muted small">{results.length} numerical results</span></div>
    <p className="muted small">Measured by code, not written by a model. Hypotheses, risk and costs appear here when the run finishes.</p>
    {!results.length ? <p className="muted">No checks have run yet.</p> : <ol className="live-evidence">{results.map(event => {
      const id = event.evidence_ids?.[0]
      return <li key={event.seq}>
        {id && refs.get(id) && <a className="ref" href={`#evidence-${id}`}>{refs.get(id)}</a>}
        <code>{toolFor(event) ?? 'tool'}</code>
        <p>{event.summary}</p>
      </li>
    })}</ol>}
  </section>
}
