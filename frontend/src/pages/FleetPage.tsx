import { useState } from 'react'
import { api, type Fleet, type Schema, type Sensors } from '../api/client'
import { EmptyState, ErrorState } from '../components/States'
import { SensorChart } from '../components/SensorChart'

interface Props {
  fleet: Fleet | null
  scenarios: Schema['ScenarioSummary'][]
  busy: boolean
  onCreate: (scenario: Schema['Scenario'], seed: number) => Promise<void>
  onInvestigate: (system: 'multi' | 'single') => Promise<void>
}

export function FleetPage({ fleet, scenarios, busy, onCreate, onInvestigate }: Props) {
  const [scenario, setScenario] = useState<Schema['Scenario']>('healthy')
  const [seed, setSeed] = useState(42)
  const [sensors, setSensors] = useState<Sensors | null>(null)
  const [sensorError, setSensorError] = useState('')
  const [system, setSystem] = useState<'multi' | 'single'>('multi')

  async function inspect(robot: string, joint: string) {
    if (!fleet) return
    setSensorError('')
    try { setSensors(await api.sensors(fleet.run_id, robot, joint)) }
    catch (error) { setSensorError(error instanceof Error ? error.message : 'Sensor request failed') }
  }

  return <>
    <section className="panel controls">
      <label>Scenario<select value={scenario} onChange={e => setScenario(e.target.value as Schema['Scenario'])}>
        {scenarios.length ? scenarios.map(s => <option key={s.id} value={s.id} disabled={!s.implemented}>
          {s.display_name}{s.implemented ? ' · fixture' : ' · coming next'}
        </option>) : <option value="healthy">Healthy · foundation fixture</option>}
      </select></label>
      <label>Simulation seed<input type="number" min="0" max="4294967295" value={seed} onChange={e => setSeed(Number(e.target.value))} /></label>
      <button disabled={busy || !Number.isInteger(seed) || seed < 0 || seed > 4294967295}
        onClick={() => { setSensors(null); void onCreate(scenario, seed) }}>Create fleet fixture</button>
    </section>
    {!fleet ? <EmptyState title="Start with a fleet fixture">Create a seeded, healthy fleet to verify the shared API. Fault scenarios are assigned to Chathumini.</EmptyState> : <>
      <div className="section-title"><h2>Fleet overview</h2><span className="muted">3 robotic arms · 9 monitored joints</span></div>
      <div className="fleet-grid">{['R1', 'R2', 'R3'].map(robot => <section className="panel robot" key={robot}>
        <div className="robot-heading"><span className="robot-icon">⌁</span><h3>Robot {robot.slice(1)}</h3><span className="tag">Fixture</span></div>
        <p className="muted">Select a joint to inspect its readings.</p>
        {fleet.joints.filter(j => j.robot_id === robot).map(j => <button className="joint" key={j.joint_id} onClick={() => void inspect(robot, j.joint_id)}>
          <strong>{j.joint_id}</strong><span>{j.temperature_mean_c?.toFixed(1) ?? '—'} °C</span>
          <span>{j.vibration_rms_ms2?.toFixed(3) ?? '—'} m/s²</span>
        </button>)}
      </section>)}</div>
      <section className="panel investigation-control"><div><h3>Start an investigation</h3><p className="muted">Agent implementations are pending. This checks workflow and review persistence.</p></div>
        <select aria-label="Investigation system" value={system} onChange={e => setSystem(e.target.value as 'multi' | 'single')}>
          <option value="multi">Six-role workflow</option><option value="single">Single-agent baseline</option>
        </select><button disabled={busy} onClick={() => void onInvestigate(system)}>Start investigation</button>
      </section>
    </>}
    {sensorError && <ErrorState message={sensorError} />}
    {sensors && fleet?.run_id === sensors.run_id && <section className="panel"><h3>{sensors.robot_id} / {sensors.joint_id} · Temperature</h3>
      <p className="muted">Synthetic wiring fixture · not diagnostic evidence</p><SensorChart sensors={sensors} />
    </section>}
  </>
}
