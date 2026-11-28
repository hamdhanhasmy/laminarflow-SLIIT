import { useEffect, useState } from 'react'
import { api, ApiError, type Schema } from '../api/client'
import { EmptyState, ErrorState, LoadingState } from '../components/States'

export function BenchmarkPage() {
  const [result, setResult] = useState<Schema['BenchmarkSummary'] | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    let active = true
    api.benchmark().then(data => { if (active) setResult(data) }).catch(error => {
      if (active && !(error instanceof ApiError && error.status === 404)) setError(error.message)
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])
  if (loading) return <LoadingState />
  if (error) return <ErrorState message={error} />
  if (!result) return <EmptyState title="No benchmark results yet">Dilukshi owns evaluation. Saved results will appear here after the real runners and held-out cases are implemented. Foundation fixtures are excluded from performance claims.</EmptyState>
  return <section className="panel"><h2>Saved evaluation</h2><p>{result.case_count} cases · {result.llm_mode} mode</p><pre>{JSON.stringify(result.metrics, null, 2)}</pre><ul>{result.limitations.map(item => <li key={item}>{item}</li>)}</ul></section>
}
