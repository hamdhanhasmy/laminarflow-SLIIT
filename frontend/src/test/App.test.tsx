import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import { api } from '../api/client'
import { mergeEvents } from '../lib/format'
import { benchmark, completeCase, event, fleet, pendingCase, time } from './fixtures'

vi.mock('../api/client', () => ({
  api: { health: vi.fn(), scenarios: vi.fn(), createRun: vi.fn(), fleet: vi.fn(), sensors: vi.fn(),
    createCase: vi.fn(), case: vi.fn(), events: vi.fn(), reviews: vi.fn(), review: vi.fn(), benchmark: vi.fn() },
  ApiError: class ApiError extends Error {
    status: number
    constructor(status: number, _code: string, message: string) { super(message); this.status = status }
  },
}))

const { ApiError } = await import('../api/client')

beforeEach(() => {
  vi.resetAllMocks(); localStorage.clear()
  vi.mocked(api.health).mockResolvedValue({ status: 'ok', llm_mode: 'stub', foundation_only: true, schema_version: '1.0' })
  vi.mocked(api.scenarios).mockResolvedValue([
    { id: 'healthy', display_name: 'Healthy', description: 'Healthy wiring fixture only.', implemented: true },
    { id: 'bearing_wear', display_name: 'Bearing Wear', description: 'Not implemented yet.', implemented: false },
  ])
  vi.mocked(api.createRun).mockResolvedValue({ schema_version: '1.0', id: 'run-1', seed: 42, status: 'ready', created_at: time, fixture_only: true })
  vi.mocked(api.fleet).mockResolvedValue(fleet)
  vi.mocked(api.createCase).mockResolvedValue({ ...pendingCase, status: 'queued' })
  vi.mocked(api.case).mockResolvedValue(pendingCase)
  vi.mocked(api.events).mockResolvedValue([])
  vi.mocked(api.reviews).mockResolvedValue([])
  vi.mocked(api.benchmark).mockRejectedValue(new ApiError(404, 'not_found', 'No benchmark has been recorded'))
})
afterEach(() => { cleanup(); vi.useRealTimers() })

async function startInvestigation() {
  render(<App />)
  await screen.findByText('Stub mode')
  fireEvent.click(screen.getByRole('button', { name: 'Create simulated run' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Start investigation' }))
}

describe('application shell', () => {
  it('always labels simulated data and stub mode, and loads all nine joints', async () => {
    render(<App />)
    expect(await screen.findByText('Stub mode')).toBeInTheDocument()
    expect(screen.getByText('Simulated data')).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Bearing Wear · not implemented' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Create simulated run' }))
    expect(await screen.findByText('Robot 3')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /^Inspect R\d J\d$/ })).toHaveLength(9)
    expect(screen.getByText('Wiring fixture')).toBeInTheDocument()
    expect(api.createRun).toHaveBeenCalledWith({ scenario: 'healthy', seed: 42 })
  })

  it('shows a useful API connection failure', async () => {
    vi.mocked(api.health).mockRejectedValue(new Error('Connection refused'))
    render(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Backend connection: Connection refused')
    expect(screen.getByText('API disconnected')).toBeInTheDocument()
  })

  it('shows API errors from actions', async () => {
    vi.mocked(api.createRun).mockRejectedValue(new Error('Scenario is not implemented'))
    render(<App />)
    await screen.findByText('Stub mode')
    fireEvent.click(screen.getByRole('button', { name: 'Create simulated run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Scenario is not implemented')
  })
})

describe('event polling', () => {
  it('merges batches in sequence order without duplicates', () => {
    const merged = mergeEvents([event(1), event(3)], [event(3), event(2), event(4)])
    expect(merged.map(item => item.seq)).toEqual([1, 2, 3, 4])
  })

  it('requests only events after the last seen sequence until the case settles', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(api.case)
      .mockResolvedValueOnce({ ...pendingCase, status: 'investigating' })
      .mockResolvedValue(pendingCase)
    vi.mocked(api.events)
      .mockResolvedValueOnce([event(1, 'case_started', 'Started'), event(2)])
      .mockResolvedValueOnce([event(2), event(3, 'case_finished', 'Finished')])
      .mockResolvedValue([])
    await startInvestigation()
    await screen.findByText('Started')
    await act(async () => { await vi.advanceTimersByTimeAsync(1100) })
    await screen.findByText('Finished')
    expect(vi.mocked(api.events).mock.calls.map(call => call[1])).toEqual([0, 2])
    const timeline = screen.getByRole('heading', { name: 'Agent conversation' }).closest('section')!
    expect(within(timeline).getAllByRole('listitem')).toHaveLength(3)
  })
})

describe('investigation view', () => {
  it('shows evidence-linked hypotheses, risk, costs, and the policy outcome', async () => {
    vi.mocked(api.case).mockResolvedValue(completeCase)
    vi.mocked(api.sensors).mockRejectedValue(new Error('sensor unavailable'))
    await startInvestigation()
    expect(await screen.findByText('Selected joint: R1 / J1')).toBeInTheDocument()
    expect(screen.getByText('Highest vibration in the fleet')).toBeInTheDocument()

    const hypotheses = screen.getByRole('heading', { name: 'Hypotheses' }).closest('section')!
    const lead = within(hypotheses).getAllByRole('listitem')[0]
    expect(lead).toHaveTextContent('Bearing wear')
    expect(within(lead).getByRole('link', { name: 'Vibration analysis · good' })).toHaveAttribute('href', '#evidence-ev-vib')
    expect(within(lead).getByRole('link', { name: 'Thermal analysis · suspect' })).toHaveClass('contra')

    expect(screen.getByText('High risk')).toBeInTheDocument()
    expect(screen.getByText('0.6')).toBeInTheDocument()
    expect(screen.getByText('0.85')).toBeInTheDocument()
    const costs = screen.getByRole('heading', { name: 'Maintenance cost comparison' }).closest('section')!
    expect(within(costs).getAllByRole('row').map(row => row.textContent)).toEqual([
      expect.stringContaining('Action'), expect.stringContaining('Inspect now'), expect.stringContaining('Continue monitoring'),
    ])

    const decision = screen.getByRole('heading', { name: 'Decision and safety policy' }).closest('section')!
    expect(within(decision).getByText('Human review required')).toBeInTheDocument()
    expect(within(decision).getByText('high_risk_monitoring')).toBeInTheDocument()
    const [proposal, , final] = decision.querySelectorAll('.decision-grid > div')
    expect(proposal).toHaveTextContent('Continue monitoring')
    expect(final).toHaveTextContent('Urgent human review')
    expect(await screen.findByText('sensor unavailable')).toBeInTheDocument()
  })

  it('disables review until the investigation finishes', async () => {
    vi.mocked(api.case).mockResolvedValue({ ...pendingCase, status: 'investigating' })
    await startInvestigation()
    expect(await screen.findByText('Reviews open when the investigation finishes.')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Reviewer'), { target: { value: 'Pubudini' } })
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'Too early' } })
    expect(screen.getByRole('button', { name: 'Save review' })).toBeDisabled()
  })

  it('submits a trimmed, valid review and shows the saved history', async () => {
    const saved = { id: 'r1', case_id: 'case-1', decision: 'approve' as const, reason: 'Inspection is reasonable', reviewer_name: 'Pubudini', created_at: time }
    vi.mocked(api.review).mockResolvedValue(saved)
    await startInvestigation()
    await screen.findByText('Review incomplete investigation')
    fireEvent.change(screen.getByLabelText('Reviewer'), { target: { value: '  Pubudini ' } })
    fireEvent.change(screen.getByLabelText('Decision'), { target: { value: 'approve' } })
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'Inspection is reasonable ' } })
    vi.mocked(api.reviews).mockResolvedValue([saved])
    vi.mocked(api.case).mockResolvedValue({ ...pendingCase, review_status: 'approved' })
    fireEvent.click(screen.getByRole('button', { name: 'Save review' }))
    await waitFor(() => expect(api.review).toHaveBeenCalledWith('case-1', {
      decision: 'approve', reason: 'Inspection is reasonable', reviewer_name: 'Pubudini',
    }))
    expect(await screen.findByText('Pubudini · Approve')).toBeInTheDocument()
    expect(screen.getByText('Approved')).toBeInTheDocument()
  })

  it('reopens a saved case by ID', async () => {
    render(<App />)
    await screen.findByText('Stub mode')
    fireEvent.change(screen.getByLabelText('Reopen saved case'), { target: { value: ' case-1 ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Open case' }))
    expect(await screen.findByText('Case case-1')).toBeInTheDocument()
    expect(api.case).toHaveBeenCalledWith('case-1')
    expect(localStorage.getItem('jointguard.case')).toBe('case-1')
  })
})

describe('benchmark view', () => {
  it('shows an honest empty state when nothing has been saved', async () => {
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Evaluation' }))
    expect(await screen.findByText('No benchmark results yet')).toBeInTheDocument()
  })

  it('reports non-404 failures as errors', async () => {
    vi.mocked(api.benchmark).mockRejectedValue(new ApiError(500, 'error', 'Database unavailable'))
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Evaluation' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Database unavailable')
  })

  it('compares saved systems and marks non-eligible runs', async () => {
    vi.mocked(api.benchmark).mockResolvedValue(benchmark)
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Evaluation' }))
    expect(await screen.findByText('Not a performance claim')).toBeInTheDocument()
    const accuracy = screen.getByRole('rowheader', { name: 'Diagnosis accuracy' }).closest('tr')!
    expect(accuracy).toHaveTextContent('50.0%')
    expect(accuracy).toHaveTextContent('25.0%')
    const tokens = screen.getByRole('rowheader', { name: 'Input tokens (mean)' }).closest('tr')!
    expect(tokens).toHaveTextContent('not measured')
    expect(screen.getByText('Stub wiring results carry no live-performance claim.')).toBeInTheDocument()
  })
})
