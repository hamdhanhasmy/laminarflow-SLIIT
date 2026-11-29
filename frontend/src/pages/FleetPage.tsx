import { useState } from 'react'
import { api, type Fleet, type Schema, type Sensors } from '../api/client'
import { Badge, EmptyState, ErrorState, LoadingState } from '../components/States'
import { SensorCharts } from '../components/SensorCharts'
import { num } from '../lib/format'

interface Props {
  fleet: Fleet | null
  scenarios: Schema['ScenarioSummary'][]
  selection: Schema['Selection'] | null
  busy: boolean
  onCreate: (scenario: Schema['Scenario'], seed: number) => Promise<void>
  onInvestigate: (system: 'multi' | 'single') => Promise<void>
}

const validSeed = (seed: number) => Number.isInteger(seed) && seed >= 0 && seed <= 4294967295

export function FleetPage({ fleet, scenarios, selection, busy, onCreate, onInvestigate }: Props) {
  const [scenario, setScenario] = useState<Schema['Scenario']>('healthy')
  const [seed, setSeed] = useState(42)
  const [sensors, setSensors] = useState<Sensors | null>(null)
  const [loadingJoint, setLoadingJoint] = useState('')
  const [sensorError, setSensorError] = useState('')
  const [system, setSystem] = useState<'multi' | 'single'>('multi')
  const chosen = scenarios.find(item => item.id === scenario)

  async function inspect(robot: string, joint: string) {
    if (!fleet) return
    setSensorError(''); setLoadingJoint(`${robot}/${joint}`)
    try { setSensors(await api.sensors(fleet.run_id, robot, joint)) }
    catch (error) { setSensorError(error instanceof Error ? error.message : 'Sensor request failed') }
    finally { setLoadingJoint('') }
  }

  const isSelected = (robot: string, joint: string) =>
    selection?.robot_id === robot && selection?.joint_id === joint

  return <>
    <section className="panel controls">
      <label>Scenario<select value={scenario} onChange={e => setScenario(e.target.value as Schema['Scenario'])}>
        {scenarios.length ? scenarios.map(s => <option key={s.id} value={s.id} disabled={!s.implemented}>
          {s.display_name}{s.implemented ? '' : ' · not implemented'}
        </option>) : <option value="healthy">Healthy</option>}
      </select></label>
      <label>Simulation seed<input type="number" min="0" max="4294967295" value={seed} onChange={e => setSeed(Number(e.target.value))} /></label>
      <button disabled={busy || !validSeed(seed) || chosen?.implemented === false}
        onClick={() => { setSensors(null); void onCreate(scenario, seed) }}>Create simulated run</button>
    </section>
    {chosen && <p className="muted scenario-note">{chosen.description}</p>}

    {!fleet ? <EmptyState title="No simulated run yet">Choose a scenario and seed, then create a run to load nine monitored joints.</EmptyState> : <>
      <div className="section-title"><h2>Fleet overview</h2>
        <span className="muted">3 robotic arms · 9 monitored joints · run {fleet.run_id.slice(0, 8)}{fleet.fixture_only ? ' · wiring fixture' : ''}</span></div>
      <div className="fleet-grid">{['R1', 'R2', 'R3'].map(robot => <section className="panel robot" key={robot}>
        <div className="robot-heading"><span className="robot-icon" aria-hidden="true">⌁</span><h3>Robot {robot.slice(1)}</h3></div>
        <table className="joint-table">
          <thead><tr><th>Joint</th><th>Temp °C</th><th>Vib m/s²</th><th>Torque res. N·m</th><th>Payload kg</th><th>Priority</th></tr></thead>
          <tbody>{fleet.joints.filter(j => j.robot_id === robot).map(j => <tr key={j.joint_id} className={isSelected(robot, j.joint_id) ? 'selected-row' : ''}>
            <td><button className="link-button" aria-label={`Inspect ${robot} ${j.joint_id}`} disabled={loadingJoint !== ''}
              onClick={() => void inspect(robot, j.joint_id)}>{j.joint_id}</button>
              {isSelected(robot, j.joint_id) && <Badge status="neutral">Selected</Badge>}</td>
            <td>{num(j.temperature_mean_c, 1)}</td><td>{num(j.vibration_rms_ms2, 3)}</td>
            <td>{num(j.torque_residual_mean_nm, 3)}</td><td>{num(j.payload_kg, 1)}</td><td>{num(j.production_priority, 2)}</td>
          </tr>)}</tbody>
        </table>
        {fleet.joints.filter(j => j.robot_id === robot && j.quality_flags?.length).map(j =>
          <p className="muted flags" key={j.joint_id}>{j.joint_id} flags: {j.quality_flags?.join(', ')}</p>)}
      </section>)}</div>

      {selection && <section className="panel">
        <h3>Prioritized joint: {selection.robot_id} / {selection.joint_id}</h3>
        <p>{selection.rationale}</p>
        <p className="muted">Priority score {num(selection.priority_score, 2)} (fleet selector ranking, not a probability)</p>
      </section>}

      <section className="panel investigation-control"><div><h3>Start an investigation</h3>
        <p className="muted">Agents gather numerical evidence, then a fixed safety policy reviews the proposal. No command is sent to a robot.</p></div>
        <select aria-label="Investigation system" value={system} onChange={e => setSystem(e.target.value as 'multi' | 'single')}>
          <option value="multi">Six-role workflow</option><option value="single">Single-agent baseline</option>
        </select><button disabled={busy} onClick={() => void onInvestigate(system)}>Start investigation</button>
      </section>
    </>}
    {loadingJoint && <LoadingState message={`Loading ${loadingJoint} readings…`} />}
    {sensorError && <ErrorState message={sensorError} />}
    {sensors && fleet?.run_id === sensors.run_id && <section className="panel">
      <h3>{sensors.robot_id} / {sensors.joint_id} · simulated readings</h3>
      <SensorCharts sensors={sensors} />
    </section>}
  </>
}
