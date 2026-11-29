import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Sensors } from '../api/client'
import { num } from '../lib/format'

// Validated (dataviz validator, dark surface #111d31): series slots 1-2.
export const SERIES = ['#338ced', '#e76624', '#00a888'] as const
const AXIS = '#9fadc3'
const GRID = '#263248'

type Row = Record<string, number | null>
interface SeriesSpec { key: string; name: string }

function Chart({ title, unit, data, series, xKey = 't' }: {
  title: string; unit: string; data: Row[]; series: SeriesSpec[]; xKey?: string
}) {
  const missing = series.every(s => data.every(row => row[s.key] === null))
  return <figure className="mini-chart">
    <figcaption>{title} <span className="muted">({unit})</span></figcaption>
    {missing ? <p className="muted chart-missing">No usable readings in this window.</p> :
      <div role="img" aria-label={`${title} in ${unit} over simulated seconds`}>
        <ResponsiveContainer width="100%" height={170}>
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid stroke={GRID} strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey={xKey} stroke={AXIS} tick={{ fontSize: 11 }} unit="s" type="number" domain={['dataMin', 'dataMax']} />
            <YAxis stroke={AXIS} tick={{ fontSize: 11 }} width={52} domain={['auto', 'auto']} tickFormatter={v => num(v, 2)} />
            <Tooltip
              cursor={{ stroke: AXIS, strokeWidth: 1 }}
              contentStyle={{ background: '#0c1425', border: '1px solid #35445e', color: '#e4eaf4' }}
              labelFormatter={value => `t = ${num(value, 2)} s`}
              formatter={(value, name) => [`${num(value, 3)} ${unit}`, name]}
            />
            {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12, color: AXIS }} />}
            {series.map((s, i) => <Line key={s.key} dataKey={s.key} name={s.name} stroke={SERIES[i]} strokeWidth={2}
              dot={false} activeDot={{ r: 4 }} isAnimationActive={false} connectNulls={false} />)}
          </LineChart>
        </ResponsiveContainer>
      </div>}
  </figure>
}

export function SensorCharts({ sensors }: { sensors: Sensors }) {
  const main: Row[] = sensors.t_s.map((t, i) => ({
    t,
    temperature: sensors.temperature_c[i],
    measured: sensors.measured_torque_nm[i],
    expected: sensors.expected_torque_nm[i],
    payload: sensors.payload_kg[i],
    velocity: sensors.velocity_rad_s[i],
  }))
  const vibration: Row[] = sensors.vibration_t_s.map((t, i) => ({ t, vibration: sensors.vibration_ms2[i] }))
  return <>
    {!!sensors.quality_flags?.length && <p className="muted">Quality flags: {sensors.quality_flags.join(', ')}</p>}
    <div className="chart-grid">
      <Chart title="Temperature" unit="°C" data={main} series={[{ key: 'temperature', name: 'Temperature' }]} />
      <Chart title="Vibration" unit="m/s²" data={vibration} series={[{ key: 'vibration', name: 'Vibration' }]} />
      <Chart title="Torque" unit="N·m" data={main} series={[{ key: 'measured', name: 'Measured' }, { key: 'expected', name: 'Expected' }]} />
      <Chart title="Payload (context)" unit="kg" data={main} series={[{ key: 'payload', name: 'Payload' }]} />
      <Chart title="Joint velocity (context)" unit="rad/s" data={main} series={[{ key: 'velocity', name: 'Velocity' }]} />
    </div>
    <details className="data-table">
      <summary>Show readings as a table</summary>
      <div className="table-scroll"><table>
        <thead><tr><th>t (s)</th><th>Temperature (°C)</th><th>Measured torque (N·m)</th><th>Expected torque (N·m)</th><th>Payload (kg)</th><th>Velocity (rad/s)</th></tr></thead>
        <tbody>{main.map(row => <tr key={row.t}>
          <td>{num(row.t)}</td><td>{num(row.temperature, 3)}</td><td>{num(row.measured, 3)}</td>
          <td>{num(row.expected, 3)}</td><td>{num(row.payload, 3)}</td><td>{num(row.velocity, 3)}</td>
        </tr>)}</tbody>
      </table></div>
    </details>
  </>
}
