/** Display helpers only. Diagnosis, forecast and cost values always come from the backend. */
import type { Event, Schema } from '../api/client'

export type Status = 'good' | 'warning' | 'serious' | 'critical' | 'neutral'

export const label = (value: string | null | undefined) =>
  value ? value.replaceAll('_', ' ').replace(/^\w/, c => c.toUpperCase()) : '—'

export function num(value: unknown, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString(undefined, { maximumFractionDigits: digits })
    : '—'
}

export const percent = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '—'

/** Merge an incremental event batch: ordered by sequence, never duplicated. */
export function mergeEvents(existing: Event[], incoming: Event[]): Event[] {
  const bySeq = new Map(existing.map(event => [event.seq, event]))
  for (const event of incoming) bySeq.set(event.seq, event)
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq)
}

export const caseStatus: Record<Schema['CaseDetail']['status'], Status> = {
  queued: 'neutral',
  investigating: 'neutral',
  completed: 'good',
  needs_human_review: 'warning',
  failed: 'critical',
}

export const riskStatus: Record<Schema['RiskEstimate']['risk_band'], Status> = {
  low: 'good',
  medium: 'warning',
  high: 'critical',
  unknown: 'serious',
}

export const qualityStatus: Record<Schema['Evidence']['quality'], Status> = {
  good: 'good',
  suspect: 'warning',
  missing: 'critical',
}

export const shortId = (id: string | undefined) => (id ? id.slice(0, 8) : '—')

/** Safe nested read of untyped benchmark metrics. */
export function pick(source: unknown, ...path: string[]): unknown {
  let value = source
  for (const key of path) {
    if (value === null || typeof value !== 'object' || Array.isArray(value)) return undefined
    value = (value as Record<string, unknown>)[key]
  }
  return value
}
