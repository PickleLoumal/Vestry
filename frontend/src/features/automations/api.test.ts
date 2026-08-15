import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getUnreadAutomationRunCount, listAutomationRuns } from './api'

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api', () => ({ customFetch: apiMocks.customFetch }))

const runResponse = (evidence: unknown) => ({
  id: '00000000-0000-0000-0000-000000000001',
  automation_id: '00000000-0000-0000-0000-000000000002',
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
  result: {
    schema_version: 2,
    title: 'Weekly cash-flow outlook',
    summary: 'Cash flow remains healthy.',
    full_text: '# Weekly cash-flow outlook\n\nCash flow remains healthy.',
    document_id: 'doc-run-1',
    document_digest: 'a'.repeat(64),
    publication_availability: 'available',
    publication_verification_status: 'passed',
    source: 'verified_answer_output',
  },
  created_at: '2026-07-20T00:00:00Z',
  updated_at: '2026-07-20T00:00:01Z',
})

const runListResponse = (run: ReturnType<typeof runResponse>) => ({
  runs: [run],
  total: 1,
})

describe('automation run evidence normalization', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('retains the canonical trigger evidence contract', async () => {
    apiMocks.customFetch.mockResolvedValue(
      runListResponse(
        runResponse({
          source: 'calc',
          kind: 'derived',
          label: 'Monthly surplus',
          display_value: 'HKD 8,000',
          locator: 'cashflow.monthly_surplus',
          source_revision: 'ledger:42',
          numeric_value: '8000',
          currency: 'HKD',
          metric_id: 'cashflow.monthly_surplus',
          entity_id: 'ledger:user-1',
          period_id: '2026-07',
          source_authority: 'current_run_derivation',
          derivation: {
            expression: 'income - expenses',
            evaluator_version: 'vestry-expr-v1',
            inputs: [{ locator: 'cashflow.income' }, { alias: 'e_1234567890abcdef1234' }],
          },
        })
      )
    )

    const runs = await listAutomationRuns('automation-1')

    expect(runs[0]?.trigger_evidence_snapshot).toEqual([
      expect.objectContaining({
        source: 'calc',
        kind: 'derived',
        locator: 'cashflow.monthly_surplus',
        source_revision: 'ledger:42',
        metric_id: 'cashflow.monthly_surplus',
        entity_id: 'ledger:user-1',
        period_id: '2026-07',
        source_authority: 'current_run_derivation',
        derivation: {
          expression: 'income - expenses',
          evaluator_version: 'vestry-expr-v1',
          inputs: [{ locator: 'cashflow.income' }, { alias: 'e_1234567890abcdef1234' }],
        },
      }),
    ])
    expect(runs[0]?.result).toEqual(
      expect.objectContaining({
        title: 'Weekly cash-flow outlook',
        summary: 'Cash flow remains healthy.',
        publication_verification_status: 'passed',
      })
    )
  })

  it('rejects unknown evidence identities instead of coercing them', async () => {
    apiMocks.customFetch.mockResolvedValue(
      runListResponse(
        runResponse({
          source: 'legacy_fact_table',
          kind: 'metric',
          label: 'Balance',
          display_value: '10',
          locator: 'balance',
        })
      )
    )

    await expect(listAutomationRuns('automation-1')).rejects.toThrow()
  })

  it('rejects the retired bare-array response shape', async () => {
    apiMocks.customFetch.mockResolvedValue([
      runResponse({
        source: 'calc',
        kind: 'metric',
        label: 'Balance',
        display_value: '10',
        locator: 'balance',
      }),
    ])

    await expect(listAutomationRuns('automation-1')).rejects.toThrow()
  })

  it.each([
    { title: undefined, summary: null },
    { title: null, summary: undefined },
    { title: 42, summary: null },
    { title: '', summary: '' },
  ])('rejects malformed publication fields: %j', async ({ title, summary }) => {
    const response = runResponse({
      source: 'calc',
      kind: 'metric',
      label: 'Balance',
      display_value: '10',
      locator: 'balance',
    })
    const malformedResult: Record<string, unknown> = {
      ...response.result,
      title,
      summary,
      publication_availability: 'unavailable',
      publication_verification_status: 'unavailable',
    }
    if (title === undefined) delete malformedResult.title
    if (summary === undefined) delete malformedResult.summary
    response.result = malformedResult as typeof response.result
    apiMocks.customFetch.mockResolvedValue(runListResponse(response))

    await expect(listAutomationRuns('automation-1')).rejects.toThrow()
  })

  it.each([
    { field: 'title', value: 'T'.repeat(121) },
    { field: 'summary', value: 'S'.repeat(401) },
  ])('enforces generated publication limits for $field', async ({ field, value }) => {
    const response = runResponse({
      source: 'calc',
      kind: 'metric',
      label: 'Balance',
      display_value: '10',
      locator: 'balance',
    })
    response.result = { ...response.result, [field]: value }
    apiMocks.customFetch.mockResolvedValue(runListResponse(response))

    await expect(listAutomationRuns('automation-1')).rejects.toThrow()
  })

  it.each([
    { inputs: [] },
    { inputs: [{ locator: 'cashflow.income', alias: 'e_1234567890abcdef1234' }] },
    { inputs: [{ alias: 'income' }] },
  ])('rejects an invalid structured derivation: %j', async (derivationFields) => {
    apiMocks.customFetch.mockResolvedValue(
      runListResponse(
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
        })
      )
    )

    await expect(listAutomationRuns('automation-1')).rejects.toThrow()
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
