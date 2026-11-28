/** Shared HTTP boundary. Public types come exclusively from generated OpenAPI. */
import type { components } from './schema'

export type Schema = components['schemas']
export type Run = Schema['RunSummary']
export type Case = Schema['CaseDetail']
export type Fleet = Schema['FleetSnapshot']
export type Sensors = Schema['SensorWindow']
export type Event = Schema['AgentEvent']
export type Review = Schema['Review']

const base = (import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000').replace(/\/$/, '')

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message)
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  const data = await response.json()
  if (!response.ok) throw new ApiError(response.status, data.code ?? 'http_error', data.message ?? 'Request failed')
  return data as T
}

const post = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) })
const id = encodeURIComponent

export const api = {
  health: () => request<Schema['HealthResponse']>('/health'),
  scenarios: () => request<Schema['ScenarioSummary'][]>('/api/v1/scenarios'),
  createRun: (body: Schema['CreateRunRequest']) => request<Run>('/api/v1/runs', post(body)),
  fleet: (runId: string) => request<Fleet>(`/api/v1/runs/${id(runId)}/fleet`),
  sensors: (runId: string, robot: string, joint: string) =>
    request<Sensors>(`/api/v1/runs/${id(runId)}/joints/${id(robot)}/${id(joint)}/sensors`),
  createCase: (body: Schema['CreateCaseRequest']) =>
    request<Schema['CaseSummary']>('/api/v1/cases', post(body)),
  case: (caseId: string) => request<Case>(`/api/v1/cases/${id(caseId)}`),
  events: (caseId: string, afterSeq = 0) =>
    request<Event[]>(`/api/v1/cases/${id(caseId)}/events?after_seq=${afterSeq}`),
  reviews: (caseId: string) => request<Review[]>(`/api/v1/cases/${id(caseId)}/reviews`),
  review: (caseId: string, body: Schema['ReviewRequest']) =>
    request<Review>(`/api/v1/cases/${id(caseId)}/reviews`, post(body)),
  benchmark: () => request<Schema['BenchmarkSummary']>('/api/v1/benchmarks/latest'),
}
