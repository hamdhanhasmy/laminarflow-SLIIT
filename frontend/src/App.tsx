import { useCallback, useEffect, useState } from 'react'
import { api, type Case, type Event, type Fleet, type Review, type Schema } from './api/client'
import { ErrorState } from './components/States'
import { BenchmarkPage } from './pages/BenchmarkPage'
import { FleetPage } from './pages/FleetPage'
import { InvestigationPage } from './pages/InvestigationPage'

type Tab = 'fleet' | 'investigation' | 'benchmark'
const message = (error: unknown) => error instanceof Error ? error.message : 'Request failed'

export default function App() {
  const [tab, setTab] = useState<Tab>('fleet')
  const [health, setHealth] = useState<Schema['HealthResponse'] | null>(null)
  const [scenarios, setScenarios] = useState<Schema['ScenarioSummary'][]>([])
  const [fleet, setFleet] = useState<Fleet | null>(null)
  const [caseId, setCaseId] = useState(() => localStorage.getItem('jointguard.case') ?? '')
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

  const refreshCase = useCallback(async (id: string) => {
    const [record, activity, history] = await Promise.all([api.case(id), api.events(id), api.reviews(id)])
    return { record, activity, history }
  }, [])

  useEffect(() => {
    if (!caseId) return
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const { record, activity, history } = await refreshCase(caseId)
        if (!active) return
        setCurrent(record); setEvents(activity); setReviews(history)
        if (['queued', 'investigating'].includes(record.status)) timer = setTimeout(() => void poll(), 1000)
      } catch (e) { if (active) setError(message(e)) }
    }
    void poll()
    return () => { active = false; clearTimeout(timer) }
  }, [caseId, refreshCase])

  async function perform(action: () => Promise<void>) {
    setBusy(true); setError('')
    try { await action() } catch (e) { setError(message(e)) } finally { setBusy(false) }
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
      setCurrent(null); setEvents([]); setReviews([]); setCaseId(record.id)
      localStorage.setItem('jointguard.case', record.id); setTab('investigation')
    })
  }

  async function review(body: Schema['ReviewRequest']) {
    if (!caseId) return
    await perform(async () => {
      await api.review(caseId, body)
      const { record, activity, history } = await refreshCase(caseId)
      setCurrent(record); setEvents(activity); setReviews(history)
    })
  }

  async function openCase() {
    await perform(async () => {
      const id = openId.trim()
      const { record, activity, history } = await refreshCase(id)
      const observations = await api.fleet(record.run_id)
      setFleet(observations); setCurrent(record); setEvents(activity); setReviews(history)
      setCaseId(id); localStorage.setItem('jointguard.case', id); setTab('investigation')
    })
  }

  return <div className="layout">
    <aside className="sidebar"><a className="brand" href="/"> <span className="brand-mark">J</span><span>JointGuard<span className="brand-ai"> AI</span><small>Laminar Flow · SLIIT</small></span></a>
      <div className="nav-label">WORKSPACE</div><nav aria-label="Main navigation">{(['fleet', 'investigation', 'benchmark'] as Tab[]).map(item => <button key={item} className={tab === item ? 'nav active' : 'nav'} onClick={() => setTab(item)}>{item === 'fleet' ? 'Fleet overview' : item === 'investigation' ? 'Investigation' : 'Evaluation'}</button>)}</nav>
      <div className="team"><div className="nav-label">MODULE OWNERS</div><p>Chathumini <span>Fleet & tools</span></p><p>Hamdhan <span>Investigation</span></p><p>Dilukshi <span>Risk & economics</span></p><p>Pubudini <span>Decision & app</span></p></div>
      <div className="sidebar-footer">Shared foundation · v0.1<br />Simulation only</div>
    </aside>
    <main><header><div><p className="eyebrow">ROBOTIC FLEET INTELLIGENCE</p><h1>{tab === 'fleet' ? 'Fleet overview' : tab === 'investigation' ? 'Investigate with evidence' : 'Measure the difference'}</h1><p className="subtitle">An auditable path from unusual readings to maintenance decisions.</p></div><span className="connection">{health ? `API connected · ${health.llm_mode}` : 'API disconnected'}</span></header>
      <div className="notice"><strong>Foundation preview</strong><span>Healthy fixture data verifies integration. Six agents, fault scenarios, and evaluation are still assigned for implementation.</span></div>
      <form className="open-case" onSubmit={e => { e.preventDefault(); void openCase() }}><label htmlFor="case-id">Reopen saved case</label><input id="case-id" placeholder="Paste case ID" value={openId} onChange={e => setOpenId(e.target.value)} /><button className="secondary" disabled={busy || !openId.trim()}>Open case</button></form>
      {error && <ErrorState message={error} />}
      {tab === 'fleet' && <FleetPage fleet={fleet} scenarios={scenarios} busy={busy} onCreate={createRun} onInvestigate={investigate} />}
      {tab === 'investigation' && <InvestigationPage current={current} events={events} reviews={reviews} busy={busy} onReview={review} />}
      {tab === 'benchmark' && <BenchmarkPage />}
      <footer>JointGuard AI · Innodata AI Catalyst ’26 · Human oversight at every maintenance decision</footer>
    </main>
  </div>
}
