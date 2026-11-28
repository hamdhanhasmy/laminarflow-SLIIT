import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Sensors } from '../api/client'

export function SensorChart({ sensors }: { sensors: Sensors }) {
  const data = sensors.t_s.map((time, i) => ({ time, temperature: sensors.temperature_c[i] }))
  return <div className="chart" role="img" aria-label="Simulated temperature in degrees Celsius over seconds">
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={data}>
        <CartesianGrid stroke="#263248" strokeDasharray="3 3" />
        <XAxis dataKey="time" stroke="#97a8c0" unit="s" />
        <YAxis stroke="#97a8c0" domain={['auto', 'auto']} unit="°C" width={60} />
        <Tooltip contentStyle={{ background: '#111d31', border: '1px solid #35445e' }} />
        <Line dataKey="temperature" stroke="#66dec3" dot={false} strokeWidth={2} isAnimationActive={false} connectNulls={false} />
      </LineChart>
    </ResponsiveContainer>
  </div>
}
