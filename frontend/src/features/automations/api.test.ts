import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getUnreadAutomationRunCount, listAutomationRuns, markAutomationRunsRead, readAutomationOverview } from './api'
import type { AutomationRun } from './types'

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api', () => ({ customFetch: apiMocks.customFetch }))

const runResponse = (evidence: unknown) => ({
  id: '00000000-0000-4000-8000-000000000001',
  automation_id: '00000000-0000-4000-8000-000000000002',
  user_id: 'user-1',
  trigger: 'event',
  status: 'succeeded',
  scheduled_for: null,
  read_state: null,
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

describe('automation overview projection', () => {
  it('preserves the same verified result without requesting historical runs', async () => {
    const run = { ...runResponse(null), trigger_evidence_snapshot: [] }
    apiMocks.customFetch.mockResolvedValue({ automations: [], runs: [run] })
    const response = await readAutomationOverview()
    expect(response.runs[0]?.result).toMatchObject({ title: run.result.title, summary: run.result.summary })
    expect(apiMocks.customFetch).toHaveBeenLastCalledWith('/automations/overview', { method: 'GET' }, undefined)
  })

  it('retains publication validation on the compact read', async () => {
    apiMocks.customFetch.mockResolvedValue({
      automations: [],
      runs: [{ ...runResponse(null), trigger_evidence_snapshot: [], result: { ...runResponse(null).result, title: '' } }],
    })
    await expect(readAutomationOverview()).rejects.toThrow()
  })
})

describe('mark all automation runs read', () => {
  beforeEach(() => {
    apiMocks.customFetch.mockReset()
  })

  const runs: AutomationRun[] = Array.from({ length: 6 }, (_, index) => ({
    ...runResponse(null),
    trigger: 'event',
    status: 'succeeded',
    result: null,
    id: `run-${index}`,
    trigger_evidence_snapshot: [],
    read_state: {
      session_id: `session-${index}`,
      last_read_global_seq: index === 0 ? 4 : 0,
      latest_attention_global_seq: 4,
      is_unread: index !== 0,
    },
  }))
  const ack = (session_id: string, last_read_global_seq = 4) => ({
    session_id,
    last_read_global_seq,
    latest_attention_global_seq: 5,
    is_unread: true,
  })

  it('acknowledges only displayed cursors, skips read runs, and leaves newer events unread', async () => {
    apiMocks.customFetch.mockImplementation(async (url: string) => ack(url.split('/')[3]))
    await markAutomationRunsRead(runs)
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(5)
    for (const run of runs.slice(1)) {
      expect(apiMocks.customFetch).toHaveBeenCalledWith(
        `/agents/sessions/${run.read_state!.session_id}/read-state`,
        { method: 'PUT', body: { through_global_seq: 4 } }
      )
    }
  })

  it('finishes remaining batches after a failure and rejects a lagging acknowledgement', async () => {
    apiMocks.customFetch.mockImplementation(async (url: string) => {
      if (url.includes('session-1')) throw new Error('Network error')
      return ack(url.split('/')[3], url.includes('session-2') ? 3 : 4)
    })
    await expect(markAutomationRunsRead(runs)).rejects.toThrow('2 run(s)')
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(5)
  })

  it('does not invent read state for a missing session', async () => {
    await markAutomationRunsRead([{ ...runs[0], read_state: null }])
    expect(apiMocks.customFetch).not.toHaveBeenCalled()
  })
})

describe('automation run evidence normalization', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it.each(['runs', 'overview'] as const)('retains the canonical trigger evidence contract on %s', async (surface) => {
    const response = runListResponse(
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
            evaluator_version: 'decimal-expression-v1',
            precision: 28,
            rounding_mode: 'ROUND_HALF_EVEN',
            inputs: [{ locator: 'cashflow.income' }, { evidence_id: 'cashflow-expenses' }],
          },
        })
    )
    apiMocks.customFetch.mockResolvedValue(surface === 'runs' ? response : { ...response, automations: [] })
    const runs = surface === 'runs'
      ? await listAutomationRuns('automation-1')
      : (await readAutomationOverview()).runs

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
          evaluator_version: 'decimal-expression-v1',
          precision: 28,
          rounding_mode: 'ROUND_HALF_EVEN',
          inputs: [{ locator: 'cashflow.income' }, { evidence_id: 'cashflow-expenses' }],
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
    { inputs: [{ locator: '' }] },
    { inputs: [{ evidence_id: '' }] },
    { inputs: [{ evidence_id: 42 }] },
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
            evaluator_version: 'decimal-expression-v1',
            precision: 28,
            rounding_mode: 'ROUND_HALF_EVEN',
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
    apiMocks.customFetch.mockResolvedValue({
      count: 4,
      by_automation: { '00000000-0000-4000-8000-000000000001': 4 },
    })

    await expect(getUnreadAutomationRunCount()).resolves.toEqual({
      count: 4,
      by_automation: { '00000000-0000-4000-8000-000000000001': 4 },
    })
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/automation-runs/unread-count', {
      method: 'GET',
    })
  })
})
