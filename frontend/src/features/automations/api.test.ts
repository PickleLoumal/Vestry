import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getAutomationRunPreview, getUnreadAutomationRunCount, listAutomationRuns } from './api'

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api', () => ({ customFetch: apiMocks.customFetch }))

const runResponse = (evidence: unknown) => ({
  id: 'run-1',
  automation_id: 'automation-1',
  automation_name: 'Cash-flow monitor',
  user_id: 'user-1',
  trigger: 'event',
  status: 'succeeded',
  scheduled_for: null,
  reviewed_at: null,
  error: null,
  attempts: [],
  attempt_count: 0,
  coalesced_count: 1,
  trigger_evidence_snapshot: [evidence],
  contributing_event_ids: ['event-1'],
  created_at: '2026-07-20T00:00:00Z',
  updated_at: '2026-07-20T00:00:01Z',
})

describe('automation run evidence normalization', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('retains the canonical trigger evidence contract', async () => {
    apiMocks.customFetch.mockResolvedValue([
      runResponse({
        source: 'calc',
        kind: 'derived',
        label: 'Monthly surplus',
        display_value: 'HKD 8,000',
        locator: 'cashflow.monthly_surplus',
        numeric_value: '8000',
        currency: 'HKD',
        derivation: {
          expression: 'income - expenses',
          evaluator_version: 'vestry-expr-v1',
          inputs: [{ locator: 'cashflow.income' }, { alias: 'e_1234567890abcdef1234' }],
        },
      }),
    ])

    const runs = await listAutomationRuns('automation-1')

    expect(runs[0]?.trigger_evidence_snapshot).toEqual([
      expect.objectContaining({
        source: 'calc',
        kind: 'derived',
        locator: 'cashflow.monthly_surplus',
        derivation: {
          expression: 'income - expenses',
          evaluator_version: 'vestry-expr-v1',
          inputs: [{ locator: 'cashflow.income' }, { alias: 'e_1234567890abcdef1234' }],
        },
      }),
    ])
  })

  it('rejects unknown evidence identities instead of coercing them', async () => {
    apiMocks.customFetch.mockResolvedValue([
      runResponse({
        source: 'legacy_fact_table',
        kind: 'metric',
        label: 'Balance',
        display_value: '10',
        locator: 'balance',
      }),
    ])

    await expect(listAutomationRuns('automation-1')).rejects.toThrow(
      'Automation run contains invalid trigger evidence'
    )
  })

  it.each([
    { inputs: [] },
    { inputs: [{ locator: 'cashflow.income', alias: 'e_1234567890abcdef1234' }] },
    { inputs: [{ alias: 'income' }] },
  ])('rejects an invalid structured derivation: %j', async (derivationFields) => {
    apiMocks.customFetch.mockResolvedValue([
      runResponse({
        source: 'calc',
        kind: 'derived',
        label: 'Monthly surplus',
        display_value: 'HKD 8,000',
        locator: 'cashflow.monthly_surplus',
        derivation: {
          expression: 'income - expenses',
          evaluator_version: 'vestry-expr-v1',
          ...derivationFields,
        },
      }),
    ])

    await expect(listAutomationRuns('automation-1')).rejects.toThrow(
      'Automation run contains an invalid evidence derivation'
    )
  })
})

describe('automation unread count', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('reads the compact count response without hydrating run objects', async () => {
    apiMocks.customFetch.mockResolvedValue({ count: 4 })

    await expect(getUnreadAutomationRunCount()).resolves.toBe(4)
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/automation-runs/unread-count', {
      method: 'GET',
    })
  })
})

describe('automation run preview', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('uses the verified AnswerDocument text from the run session', async () => {
    apiMocks.customFetch.mockResolvedValue([
      {
        id: 'interaction-1',
        response_summary: 'Fallback summary',
        document: { plain_text: 'Verified automation output.' },
        created_at: '2026-07-27T00:01:00Z',
      },
    ])

    await expect(getAutomationRunPreview('session-1')).resolves.toEqual({
      interaction_id: 'interaction-1',
      summary: 'Verified automation output.',
      created_at: '2026-07-27T00:01:00Z',
    })
    expect(apiMocks.customFetch).toHaveBeenCalledWith(
      '/agents/sessions/session-1/history?limit=1',
      { method: 'GET' }
    )
  })
})
