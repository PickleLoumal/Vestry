import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AnalysisPart, FactRow, SourceRow, UsageSummary } from '@/shared/api/streaming'
import {
  SESSION_STORAGE_KEY,
  appendAnalysisPart,
  createBatchedThrottle,
  deriveMarkdownFromParts,
  deriveSourceUrlsFromFacts,
  ensureAnalysisParts,
  formatReasoningTokenSummary,
  getStorageItem,
  hasAnalysisParts,
  indicatorValuesFromToolEvidence,
  isAbortError,
  metadataForToolEnd,
  normalizeStoredAnalysisParts,
  normalizeStoredApprovals,
  normalizeThinkingTimeline,
  setStorageItem,
  upsertFactRows,
} from '../chatStreamUtils'

describe('isAbortError', () => {
  it('returns true for DOMException AbortError', () => {
    const err = new DOMException('aborted', 'AbortError')
    expect(isAbortError(err)).toBe(true)
  })

  it('returns true for Error with name AbortError', () => {
    const err = new Error('aborted')
    err.name = 'AbortError'
    expect(isAbortError(err)).toBe(true)
  })

  it('returns false for unrelated errors', () => {
    expect(isAbortError(new Error('fail'))).toBe(false)
    expect(isAbortError('string')).toBe(false)
    expect(isAbortError(null)).toBe(false)
  })
})

describe('getStorageItem / setStorageItem', () => {
  let store: Record<string, string>

  beforeEach(() => {
    store = {}
    vi.stubGlobal(
      'localStorage',
      {
        getItem: (key: string) => (Object.hasOwn(store, key) ? store[key] : null),
        setItem: (key: string, value: string) => {
          store[key] = value
        },
        removeItem: (key: string) => {
          delete store[key]
        },
        clear: () => {
          for (const key of Object.keys(store)) {
            delete store[key]
          }
        },
        key: () => null,
        get length() {
          return Object.keys(store).length
        },
      } as Storage
    )
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('round-trips a value', () => {
    setStorageItem(SESSION_STORAGE_KEY, 'sess-1')
    expect(getStorageItem(SESSION_STORAGE_KEY)).toBe('sess-1')
  })

  it('returns null when key missing', () => {
    expect(getStorageItem('missing-key')).toBe(null)
  })
})

describe('indicatorValuesFromToolEvidence', () => {
  it('returns empty for non-array', () => {
    expect(indicatorValuesFromToolEvidence(null)).toEqual([])
    expect(indicatorValuesFromToolEvidence({})).toEqual([])
  })

  it('filters, sorts by display_order, and maps fields', () => {
    const out = indicatorValuesFromToolEvidence([
      { label: 'b', display_value: '2', display_order: 20, group: '  g1  ' },
      { label: 'a', display_value: '1', display_order: 1 },
      { not: 'valid' },
    ])
    expect(out).toEqual([
      { indicator: 'a', value: '1', group: null },
      { indicator: 'b', value: '2', group: 'g1' },
    ])
  })
})

describe('metadataForToolEnd', () => {
  it('returns {} when tool_name missing', () => {
    expect(metadataForToolEnd({ evidence: [] })).toEqual({})
  })

  it('builds meta with summary and indicator_values', () => {
    const meta = metadataForToolEnd({
      tool_name: 'quant',
      call_id: 'c1',
      duration_ms: 10,
      summary: '  done  ',
      evidence: [{ label: 'x', display_value: 'y', display_order: 0 }],
    })
    expect(meta.tool).toBe('quant')
    expect(meta.call_id).toBe('c1')
    expect(meta.duration_ms).toBe(10)
    expect(meta.evidence_count).toBe(1)
    expect(meta.summary).toBe('done')
    expect(meta.indicator_values).toEqual([{ indicator: 'x', value: 'y', group: null }])
  })
})

describe('normalizeThinkingTimeline', () => {
  it('returns [] for non-array', () => {
    expect(normalizeThinkingTimeline(undefined)).toEqual([])
  })

  it('passes through log entries', () => {
    const log = {
      type: 'log' as const,
      agent: 'quant' as const,
      action: 'ok',
    }
    expect(normalizeThinkingTimeline([log])).toEqual([log])
  })

  it('normalizes reasoning_delta', () => {
    expect(
      normalizeThinkingTimeline([
        { type: 'reasoning_delta', text: 'hi', timestamp: 5, elapsed_ms: 2 },
      ])
    ).toEqual([
      { type: 'reasoning_delta', text: 'hi', timestamp: 5, elapsed_ms: 2 },
    ])
  })

  it('drops thinking with reasoning_tokens', () => {
    expect(
      normalizeThinkingTimeline([{ type: 'thinking', reasoning_tokens: 3 }])
    ).toEqual([])
  })

  it('maps tool_start and tool_end', () => {
    const steps = normalizeThinkingTimeline([
      { type: 'tool_start', tool_name: 't1', call_id: 'x', timestamp: 1 },
      {
        type: 'tool_end',
        tool_name: 't1',
        timestamp: 2,
        evidence: [],
      },
    ])
    expect(steps).toHaveLength(2)
    expect(steps[0]).toMatchObject({
      type: 'log',
      action: 'Calling t1',
      metadata: { tool: 't1', call_id: 'x' },
    })
    expect(steps[1]).toMatchObject({
      type: 'log',
      action: 'Completed t1',
    })
  })

  it('maps source chunks', () => {
    const steps = normalizeThinkingTimeline([
      { type: 'source', url: 'https://a', title: 'T', timestamp: 1 },
    ])
    expect(steps[0]).toMatchObject({
      type: 'log',
      agent: 'scout',
      metadata: { source_urls: ['https://a'], sources: ['https://a'] },
    })
  })
})

describe('normalizeStoredApprovals', () => {
  it('returns [] for non-array', () => {
    expect(normalizeStoredApprovals(null)).toEqual([])
  })

  it('normalizes valid approval rows', () => {
    const rows = normalizeStoredApprovals([
      {
        proposal_id: 'p1',
        summary: 's',
        action_type: 'ledger',
        status: 'approved',
        details: { a: 1 },
        impact: { b: 2 },
        executionResult: { ok: true },
      },
    ])
    expect(rows).toHaveLength(1)
    expect(rows[0].proposal_id).toBe('p1')
    expect(rows[0].status).toBe('approved')
    expect(rows[0].details).toEqual({ a: 1 })
    expect(rows[0].impact).toEqual({ b: 2 })
    expect(rows[0].executionResult).toEqual({ ok: true })
  })

  it('defaults invalid status to pending', () => {
    const rows = normalizeStoredApprovals([
      { proposal_id: 'p1', summary: 's', status: 'unknown' },
    ])
    expect(rows[0].status).toBe('pending')
  })
})

describe('createBatchedThrottle', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('flushes immediately when interval elapsed', () => {
    const fn = vi.fn()
    const { add } = createBatchedThrottle(fn, 50)
    const t0 = 1_000_000
    vi.setSystemTime(t0)
    add(1)
    expect(fn).toHaveBeenCalledWith([1])
  })

  it('batches then flushes on timeout', () => {
    const fn = vi.fn()
    const { add, flush } = createBatchedThrottle(fn, 100)
    vi.setSystemTime(0)
    add(1)
    expect(fn).not.toHaveBeenCalled()
    vi.advanceTimersByTime(40)
    vi.setSystemTime(40)
    add(2)
    expect(fn).not.toHaveBeenCalled()
    vi.advanceTimersByTime(60)
    expect(fn).toHaveBeenCalledTimes(1)
    expect(fn).toHaveBeenCalledWith([1, 2])
    fn.mockClear()
    flush()
    expect(fn).not.toHaveBeenCalled()
  })
})

describe('remaining extracted stream helpers', () => {
  it('appends thinking steps while preserving the first entry and newest tail', async () => {
    const { appendThinkingSteps } = (await import('../chatStreamUtils')) as unknown as {
      appendThinkingSteps: (
        existing: Array<{ type: 'log'; agent: 'quant'; action: string }>,
        next: Array<{ type: 'log'; agent: 'quant'; action: string }>,
        limit?: number,
      ) => Array<{ type: 'log'; agent: 'quant'; action: string }>
    }

    const step = (action: string) => ({ type: 'log' as const, agent: 'quant' as const, action })

    const next = appendThinkingSteps(
      [step('step-1'), step('step-2'), step('step-3')],
      [step('step-4'), step('step-5')],
      4,
    )

    expect(next.map((item) => item.action)).toEqual(['step-1', 'step-3', 'step-4', 'step-5'])
  })

  it('upserts sources by url', async () => {
    const { upsertSourceRows } = (await import('../chatStreamUtils')) as unknown as {
      upsertSourceRows: (existing: SourceRow[] | undefined, next: SourceRow) => SourceRow[]
    }

    const existing: SourceRow[] = [{ url: 'https://a.test', title: 'Old', source_type: 'web' }]

    expect(
      upsertSourceRows(existing, {
        url: 'https://a.test',
        title: 'New',
        source_type: 'filing',
      })
    ).toEqual([
      {
        url: 'https://a.test',
        title: 'New',
        source_type: 'filing',
      },
    ])
  })

  it('upserts approvals by proposal id', async () => {
    const { upsertApprovalRequests } = (await import('../chatStreamUtils')) as unknown as {
      upsertApprovalRequests: (
        existing:
          | Array<{
              proposal_id: string
              action_type: string
              summary: string
              details: Record<string, unknown>
              status?: 'pending' | 'approved' | 'rejected'
              executionResult?: Record<string, unknown> | null
            }>
          | undefined,
        next: {
          proposal_id: string
          action_type: string
          summary: string
          details: Record<string, unknown>
          status?: 'pending' | 'approved' | 'rejected'
          executionResult?: Record<string, unknown> | null
        },
      ) => Array<{
        proposal_id: string
        action_type: string
        summary: string
        details: Record<string, unknown>
        status?: 'pending' | 'approved' | 'rejected'
        executionResult?: Record<string, unknown> | null
      }>
    }

    expect(
      upsertApprovalRequests(
        [
          {
            proposal_id: 'proposal-1',
            action_type: 'proposal',
            summary: 'Old summary',
            details: {},
            status: 'pending',
            executionResult: null,
          },
        ],
        {
          proposal_id: 'proposal-1',
          action_type: 'proposal',
          summary: 'New summary',
          details: { amount: 42 },
          status: 'approved',
          executionResult: { ok: true },
        }
      )
    ).toEqual([
      {
        proposal_id: 'proposal-1',
        action_type: 'proposal',
        summary: 'New summary',
        details: { amount: 42 },
        status: 'approved',
        executionResult: { ok: true },
      },
    ])
  })

  it('builds chat history messages from stored session items', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Array<Record<string, unknown>>,
        startingMessageId?: number,
      ) => Array<{
        id: number
        role: 'user' | 'strategist' | 'system'
        content: string
        ref?: string
        sourceUrls?: string[]
        approvals?: Array<Record<string, unknown>>
        formulas?: Record<string, string>
        thinkingSteps?: Array<Record<string, unknown>>
        thinkingStartTime?: number
        reasoningText?: string
      }>
    }

    const facts: FactRow[] = [
      {
        id: 'fact-1',
        source: 'quant',
        kind: 'metric',
        label: 'Runway',
        display_value: 'USD 99',
        query_timestamp: '2026-03-24T00:00:00Z',
        fact_scope: 'user_financial',
      },
    ]

    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-1',
          query: 'What is my runway?',
          created_at: '2026-03-24T12:34:56Z',
          thinking_steps: [{ type: 'tool_start', tool_name: 'quant_scan', call_id: 'call-1', timestamp: 123 }],
          response_summary: 'Legacy fallback',
          source_urls: ['https://existing.test/source'],
          approvals: [{ proposal_id: 'proposal-1', summary: 'Approve transfer' }],
          reasoning_text: 'Stored reasoning',
          formulas: { runway_math: '120-21' },
          parts: [
            { type: 'text', text: 'Runway ' },
            { type: 'ref', fact_id: 'fact-1' },
          ],
          facts,
          formula_fact_ids: { runway_math: ['fact-1'] },
        },
      ],
      100,
    )

    expect(messages).toHaveLength(2)
    expect(messages[0]).toMatchObject({
      id: 100,
      role: 'user',
      content: 'What is my runway?',
    })
    expect(messages[1]).toMatchObject({
      id: 101,
      role: 'strategist',
      content: 'Runway USD 99',
      ref: 'HIST-HIST',
      sourceUrls: ['https://existing.test/source'],
      formulas: { runway_math: '120-21' },
      reasoningText: 'Stored reasoning',
      thinkingStartTime: 123,
    })
    expect(messages[1].thinkingSteps).toMatchObject([
      { type: 'log', action: 'Calling quant_scan' },
    ])
    expect(messages[1].approvals).toMatchObject([
      {
        proposal_id: 'proposal-1',
        action_type: 'proposal',
        summary: 'Approve transfer',
        status: 'pending',
        details: {},
      },
    ])
  })

  it('falls back to stored summary or generic completion when history parts do not resolve content', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Array<Record<string, unknown>>,
        startingMessageId?: number,
      ) => Array<{ role: 'user' | 'strategist' | 'system'; content: string }>
    }

    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-1',
          query: 'first',
          created_at: '2026-03-24T00:00:00Z',
          parts: [{ type: 'unknown', value: 'ignored' }],
          facts: [],
          response_summary: 'Summary fallback',
        },
        {
          id: 'hist-2',
          query: 'second',
          created_at: '2026-03-24T00:00:00Z',
          parts: [],
          facts: [],
          response_summary: null,
        },
      ],
      1,
    )

    expect(messages[1]).toMatchObject({ role: 'strategist', content: 'Summary fallback' })
    expect(messages[3]).toMatchObject({ role: 'strategist', content: 'Analysis complete.' })
  })
})

describe('analysis parts and facts', () => {
  it('normalizeStoredAnalysisParts filters invalid entries', () => {
    expect(
      normalizeStoredAnalysisParts([
        { type: 'text', text: 'a' },
        { type: 'ref', fact_id: 'f1' },
        { type: 'ref', fact_id: '' },
        null,
      ] as unknown[])
    ).toEqual([
      { type: 'text', text: 'a' },
      { type: 'ref', fact_id: 'f1' },
    ])
  })

  it('hasAnalysisParts and ensureAnalysisParts clone', () => {
    const raw: AnalysisPart[] = [{ type: 'text', text: 'x' }]
    expect(hasAnalysisParts(raw)).toBe(true)
    const ensured = ensureAnalysisParts(raw)
    expect(ensured).toEqual(raw)
    expect(ensured[0]).not.toBe(raw[0])
  })

  it('upsertFactRows replaces by id', () => {
    const f1: FactRow = {
      id: '1',
      source: 'quant',
      kind: 'metric',
      label: 'L',
      display_value: 'v',
      query_timestamp: 't',
      fact_scope: 'user_financial',
    }
    const f1b = { ...f1, display_value: 'v2' }
    expect(upsertFactRows([f1], f1b)).toEqual([f1b])
    const f2 = { ...f1, id: '2' }
    expect(upsertFactRows([f1], f2)).toEqual([f1, f2])
  })

  it('appendAnalysisPart appends a clone', () => {
    const p: AnalysisPart = { type: 'text', text: 'a' }
    const next = appendAnalysisPart([], p)
    expect(next).toHaveLength(1)
    expect(next[0]).toEqual(p)
    expect(next[0]).not.toBe(p)
  })

  it('deriveMarkdownFromParts resolves refs', () => {
    const facts: FactRow[] = [
      {
        id: 'f',
        source: 'quant',
        kind: 'metric',
        label: 'L',
        display_value: '99',
        query_timestamp: 't',
        fact_scope: 'user_financial',
      },
    ]
    expect(
      deriveMarkdownFromParts(
        [{ type: 'text', text: 'x' }, { type: 'ref', fact_id: 'f' }, { type: 'ref', fact_id: 'missing' }],
        facts
      )
    ).toBe('x99[missing]')
  })
})

describe('formatReasoningTokenSummary', () => {
  it('returns undefined when zero or missing', () => {
    expect(formatReasoningTokenSummary(null)).toBeUndefined()
    expect(formatReasoningTokenSummary({} as UsageSummary)).toBeUndefined()
  })

  it('formats positive reasoning_tokens', () => {
    expect(
      formatReasoningTokenSummary({
        input_tokens: 0,
        output_tokens: 0,
        reasoning_tokens: 1200,
      })
    ).toMatch(/1,?200/)
  })
})

describe('deriveSourceUrlsFromFacts', () => {
  const factWithUrl = (url: string): FactRow => ({
    id: '1',
    source: 'scout',
    kind: 'metric',
    label: 'L',
    display_value: 'v',
    query_timestamp: 't',
    fact_scope: 'external_market',
    url,
  })

  it('prefers existing non-empty', () => {
    expect(deriveSourceUrlsFromFacts(undefined, ['https://a'], [])).toEqual(['https://a'])
  })

  it('uses sources when no existing', () => {
    const sources: SourceRow[] = [{ url: 'https://b', source_type: 'web' }]
    expect(deriveSourceUrlsFromFacts(undefined, undefined, sources)).toEqual(['https://b'])
  })

  it('falls back to fact urls', () => {
    expect(deriveSourceUrlsFromFacts([factWithUrl('https://c')], undefined, undefined)).toEqual([
      'https://c',
    ])
  })
})
