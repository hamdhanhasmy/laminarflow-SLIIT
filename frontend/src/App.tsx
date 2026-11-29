import { useCallback, useEffect, useState } from 'react'
import { api, type Case, type Event, type Fleet, type Review, type Schema } from './api/client'
import { Badge, ErrorState } from './components/States'
import { mergeEvents } from './lib/format'
import { BenchmarkPage } from './pages/BenchmarkPage'
import { FleetPage } from './pages/FleetPage'
import { InvestigationPage } from './pages/InvestigationPage'

type Tab = 'fleet' | 'investigation' | 'benchmark'
const message = (error: unknown) => error instanceof Error ? error.message : 'Request failed'
const POLL_MS = 1000
const STORAGE_KEY = 'jointguard.case'
const TITLES: Record<Tab, string> = { fleet: 'Fleet overview', investigation: 'Investigate with evidence', benchmark: 'Measure the difference' }

export default function App() {
  const [tab, setTab] = useState<Tab>('fleet')
  const [health, setHealth] = useState<Schema['HealthResponse'] | null>(null)
  const [scenarios, setScenarios] = useState<Schema['ScenarioSummary'][]>([])
  const [fleet, setFleet] = useState<Fleet | null>(null)
  const [caseId, setCaseId] = useState(() => localStorage.getItem(STORAGE_KEY) ?? '')
  const [current, setCurrent] = useState<Case | null>(null)
  const [events, setEvents] = useState<Event[]>([])
  const [reviews, setReviews] = useState<Review[]>([])
  const [openId, setOpenId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    Promise.all([api.health(), api.scenarios()]).then(([h, s]) => {
      if (active) { setHealth(h); setScenarios(s) }
    }).catch(e => { if (active) setError(`Backend connection: ${message(e)}`) })
    return () => { active = false }
  }, [])

  // Poll the case and only events after the last seen sequence; merging is idempotent.
  useEffect(() => {
    if (!caseId) return
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    let after = 0
    let first = true
    let settlePolls = 0
    async function poll() {
      try {
        const record = await api.case(caseId)
        const batch = await api.events(caseId, after)
        if (!active) return
        if (batch.length) {
          after = batch[batch.length - 1].seq
          setEvents(prev => mergeEvents(prev.filter(item => item.case_id === caseId), batch))
        }
        setCurrent(record)
        if (first) {
          first = false
          const [history, observed] = await Promise.all([api.reviews(caseId), api.fleet(record.run_id).catch(() => null)])
          if (!active) return
          setReviews(history)
          if (observed) setFleet(prev => prev ?? observed)
        }
        const running = ['queued', 'investigating'].includes(record.status)
        const finishedEvent = batch.some(item => item.event_type === 'case_finished')
        // After the status settles, read briefly for the final events written after the case.
        if (running || (!finishedEvent && record.status !== 'failed' && settlePolls++ < 2)) {
          timer = setTimeout(() => void poll(), POLL_MS)
        }
      } catch (e) { if (active) setError(message(e)) }
    }
    void poll()
    return () => { active = false; clearTimeout(timer) }
  }, [caseId])

  async function perform(action: () => Promise<void>) {
    setBusy(true); setError('')
    try { await action() } catch (e) { setError(message(e)) } finally { setBusy(false) }
  }

  function showCase(id: string) {
    setCurrent(null); setEvents([]); setReviews([]); setCaseId(id)
    localStorage.setItem(STORAGE_KEY, id); setTab('investigation')
  }

  async function createRun(scenario: Schema['Scenario'], seed: number) {
    await perform(async () => {
      const run = await api.createRun({ scenario, seed })
      setFleet(await api.fleet(run.id))
    })
  }

  async function investigate(system: 'multi' | 'single') {
    if (!fleet) return
    await perform(async () => {
      const record = await api.createCase({ run_id: fleet.run_id, system })
      showCase(record.id)
    })
  }

  const refreshCase = useCallback(async (id: string) => {
    const [record, history] = await Promise.all([api.case(id), api.reviews(id)])
    setCurrent(record); setReviews(history)
  }, [])

  async function review(body: Schema['ReviewRequest']) {
    if (!caseId) return
    await perform(async () => {
      await api.review(caseId, body)
      await refreshCase(caseId)
    })
  }

  async function openCase() {
    await perform(async () => {
      const id = openId.trim()
      const record = await api.case(id)
      setFleet(await api.fleet(record.run_id))
      setOpenId('')
      showCase(id)
    })
  }

  const fixture = fleet?.fixture_only ?? current?.fixture_only
  const selection = current?.selection && fleet && current.run_id === fleet.run_id ? current.selection : null

  return <div className="layout">
    <aside className="sidebar"><a className="brand" href="/"> <span className="brand-mark">J</span><span>JointGuard<span className="brand-ai"> AI</span><small>Laminar Flow · SLIIT</small></span></a>
      <div className="nav-label">WORKSPACE</div><nav aria-label="Main navigation">{(['fleet', 'investigation', 'benchmark'] as Tab[]).map(item => <button key={item} className={tab === item ? 'nav active' : 'nav'} aria-current={tab === item ? 'page' : undefined} onClick={() => setTab(item)}>{item === 'fleet' ? 'Fleet overview' : item === 'investigation' ? 'Investigation' : 'Evaluation'}</button>)}</nav>
      <div className="team"><div className="nav-label">MODULE OWNERS</div><p>Chathumini <span>Fleet & tools</span></p><p>Hamdhan <span>Investigation</span></p><p>Dilukshi <span>Risk & economics</span></p><p>Pubudini <span>Decision & app</span></p></div>
      <div className="sidebar-footer">JointGuard AI · v0.1<br />Simulation only</div>
    </aside>
    <main><header><div><p className="eyebrow">ROBOTIC FLEET INTELLIGENCE</p><h1>{TITLES[tab]}</h1><p className="subtitle">An auditable path from unusual readings to maintenance decisions.</p></div>
      <div className="mode-badges" aria-label="Data and model mode">
        <Badge status="neutral">Simulated data</Badge>
        {health ? <Badge status={health.llm_mode === 'live' ? 'good' : 'warning'}>{health.llm_mode === 'live' ? 'Live model' : 'Stub mode'}</Badge> : <Badge status="critical">API disconnected</Badge>}
        {fixture && <Badge status="warning">Wiring fixture</Badge>}
      </div></header>
      <div className="notice"><strong>Simulation only</strong><span>All sensor data is generated. Recommendations are advice for a maintenance engineer; no command is ever sent to a robot.{health?.llm_mode === 'stub' ? ' Stub mode uses explicit test fixtures and makes no model calls, so results are not model performance.' : ''}</span></div>
      <form className="open-case" onSubmit={e => { e.preventDefault(); void openCase() }}><label htmlFor="case-id">Reopen saved case</label><input id="case-id" placeholder="Paste case ID" value={openId} onChange={e => setOpenId(e.target.value)} /><button className="secondary" disabled={busy || !openId.trim()}>Open case</button></form>
      {error && <ErrorState message={error} />}
      {tab === 'fleet' && <FleetPage fleet={fleet} scenarios={scenarios} selection={selection} busy={busy} onCreate={createRun} onInvestigate={investigate} />}
      {tab === 'investigation' && <InvestigationPage current={current} events={events} reviews={reviews} busy={busy} onReview={review} />}
      {tab === 'benchmark' && <BenchmarkPage />}
      <footer>JointGuard AI · Innodata AI Catalyst ’26 · Human oversight at every maintenance decision</footer>
    </main>
  </div>
}
