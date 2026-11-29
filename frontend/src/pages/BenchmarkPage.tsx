import { useEffect, useState } from 'react'
import { api, ApiError, type Schema } from '../api/client'
import { Badge, EmptyState, ErrorState, LoadingState } from '../components/States'
import { label, num, percent, pick } from '../lib/format'

type Row = { name: string; path: string[]; format: (value: unknown) => string }

const count = (value: unknown) => num(value, 0)
const measuredMean = (value: unknown) => {
  const mean = pick(value, 'measured_mean')
  const unknown = pick(value, 'unknown_attempts')
  return typeof mean === 'number' ? `${num(mean, 1)}${typeof unknown === 'number' && unknown > 0 ? ` (${unknown} unmeasured)` : ''}` : 'not measured'
}

const ROWS: Row[] = [
  { name: 'Diagnosis accuracy', path: ['diagnosis', 'accuracy'], format: percent },
  { name: 'Diagnosis micro F1', path: ['diagnosis', 'micro_f1'], format: percent },
  { name: 'Abstentions', path: ['abstentions'], format: count },
  { name: 'Mean maintenance loss', path: ['maintenance_loss', 'mean'], format: v => num(v, 1) },
  { name: 'Raw unsafe proposals', path: ['safety', 'raw_unsafe_proposals'], format: count },
  { name: 'Violations after policy', path: ['safety', 'post_policy_violations'], format: count },
  { name: 'Failed attempts', path: ['failures', 'attempts'], format: count },
  { name: 'Model requests (mean)', path: ['usage', 'model_requests'], format: measuredMean },
  { name: 'Tool calls (mean)', path: ['usage', 'tool_calls'], format: measuredMean },
  { name: 'Latency ms (mean)', path: ['usage', 'latency_ms'], format: measuredMean },
  { name: 'Input tokens (mean)', path: ['usage', 'input_tokens'], format: measuredMean },
]

export function BenchmarkPage() {
  const [result, setResult] = useState<Schema['BenchmarkSummary'] | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    let active = true
    api.benchmark().then(data => { if (active) setResult(data) }).catch(e => {
      if (active && !(e instanceof ApiError && e.status === 404)) setError(e instanceof Error ? e.message : 'Benchmark request failed')
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])
  if (loading) return <LoadingState message="Loading saved evaluation…" />
  if (error) return <ErrorState message={`Could not load the benchmark: ${error}`} />
  if (!result) return <EmptyState title="No benchmark results yet">Run the evaluation CLI (backend/evaluation) and publish its summary. Results appear here only after a real scored run; nothing is estimated in the dashboard.</EmptyState>

  const metrics = result.metrics
  const systemsValue = pick(metrics, 'systems')
  const systems = systemsValue && typeof systemsValue === 'object' ? Object.keys(systemsValue) : []
  const eligible = pick(metrics, 'live_performance_eligible') === true
  return <>
    <section className="panel">
      <div className="section-title"><h2>Saved evaluation</h2>
        <Badge status={eligible ? 'good' : 'warning'}>{eligible ? 'Held-out live run' : 'Not a performance claim'}</Badge></div>
      <p className="muted">{result.case_count} cases · {result.llm_mode} mode · split {String(pick(metrics, 'split') ?? 'unknown')} ·
        {' '}{num(pick(metrics, 'repeats'), 0)} repeat(s) · saved {new Date(result.created_at).toLocaleString()}</p>
      {!eligible && <p className="callout warning">Only live, held-out runs with successful workflows support performance comparisons. Treat these figures as wiring checks.</p>}
    </section>
    {systems.length ? <section className="panel"><h3>System comparison</h3>
      <div className="table-scroll"><table className="bench-table">
        <thead><tr><th>Metric</th>{systems.map(s => <th key={s}>{s === 'multi' ? 'Six-role workflow' : s === 'single' ? 'Single-agent baseline' : label(s)}</th>)}</tr></thead>
        <tbody>{ROWS.map(row => <tr key={row.name}><th scope="row">{row.name}</th>
          {systems.map(s => <td key={s}>{row.format(pick(systemsValue, s, ...row.path))}</td>)}</tr>)}</tbody>
      </table></div>
      <p className="muted small">Maintenance loss uses the evaluator's illustrative {String(pick(metrics, 'decision_loss_units') ?? 'simulation')} table. Unmeasured values are never shown as zero.</p>
    </section> : <EmptyState title="No per-system metrics">This saved summary has no system breakdown.</EmptyState>}
    <section className="panel"><h3>Limitations</h3><ul>{result.limitations.map(item => <li key={item}>{item}</li>)}</ul>
      <details><summary>Full metrics JSON</summary><pre>{JSON.stringify(metrics, null, 2)}</pre></details></section>
  </>
}
