import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import { api } from '../api/client'

vi.mock('../api/client', () => ({
  api: { health: vi.fn(), scenarios: vi.fn(), createRun: vi.fn(), fleet: vi.fn(),
    createCase: vi.fn(), case: vi.fn(), events: vi.fn(), reviews: vi.fn(), review: vi.fn(), benchmark: vi.fn() },
  ApiError: class ApiError extends Error {},
}))

const time = '2026-11-27T12:00:00Z'
const record = {
  schema_version: '1.0' as const, id: 'case-1', run_id: 'run-1', system: 'multi' as const,
  llm_mode: 'stub' as const, status: 'needs_human_review' as const, review_status: 'awaiting_review' as const,
  fixture_only: true, created_at: time, updated_at: time, errors: ['Agent not implemented'],
  recommendation: { diagnosis: 'uncertain' as const, action: 'urgent_human_review' as const,
    rationale: 'Review incomplete investigation', evidence_ids: [], uncertainty_notes: [], alternatives_considered: [] },
  evidence: [], hypotheses: [], action_costs: [], risk: null,
}

beforeEach(() => {
  vi.resetAllMocks(); localStorage.clear()
  vi.mocked(api.health).mockResolvedValue({ status: 'ok', llm_mode: 'stub', foundation_only: true, schema_version: '1.0' })
  vi.mocked(api.scenarios).mockResolvedValue([])
  vi.mocked(api.createRun).mockResolvedValue({ schema_version: '1.0', id: 'run-1', seed: 42, status: 'ready', created_at: time, fixture_only: true })
  vi.mocked(api.fleet).mockResolvedValue({ run_id: 'run-1', observed_at: time, fixture_only: true,
    joints: ['R1', 'R2', 'R3'].flatMap(robot_id => ['J1', 'J2', 'J3'].map(joint_id => ({
      robot_id, joint_id, temperature_mean_c: 35, vibration_rms_ms2: 0.1,
      torque_residual_mean_nm: 0, payload_kg: 2, production_priority: 0.5, quality_flags: ['foundation_fixture'],
    }))) })
  vi.mocked(api.createCase).mockResolvedValue({ ...record, status: 'queued' })
  vi.mocked(api.case).mockResolvedValue(record)
  vi.mocked(api.events).mockResolvedValue([])
  vi.mocked(api.reviews).mockResolvedValue([])
})
afterEach(cleanup)

describe('foundation application', () => {
  it('shows mode, labels fixture data, and loads all three robot cards', async () => {
    render(<App />)
    expect(await screen.findByText('API connected · stub')).toBeInTheDocument()
    expect(screen.getByText('Foundation preview')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Create fleet fixture' }))
    expect(await screen.findByText('Robot 3')).toBeInTheDocument()
    expect(api.createRun).toHaveBeenCalledWith({ scenario: 'healthy', seed: 42 })
  })

  it('submits a human review through the API', async () => {
    render(<App />)
    await screen.findByText('API connected · stub')
    fireEvent.click(screen.getByRole('button', { name: 'Create fleet fixture' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Start investigation' }))
    await screen.findByText('Review incomplete investigation')
    fireEvent.change(screen.getByLabelText('Reviewer'), { target: { value: 'Pubudini' } })
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'Implementation pending' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save review' }))
    await waitFor(() => expect(api.review).toHaveBeenCalledWith('case-1', {
      decision: 'defer', reason: 'Implementation pending', reviewer_name: 'Pubudini',
    }))
  })

  it('shows a useful API connection failure', async () => {
    vi.mocked(api.health).mockRejectedValue(new Error('Connection refused'))
    render(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Backend connection: Connection refused')
  })
})
