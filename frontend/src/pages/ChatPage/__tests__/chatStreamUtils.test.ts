import type { AnalysisPart, FactRow, SourceRow, UsageSummary } from '@/shared/api/streaming'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  SESSION_STORAGE_KEY,
  analysisPartsFromMarkdown,
  appendAnalysisPart,
  createBatchedThrottle,
  deriveMarkdownFromParts,
  deriveSourceUrlsFromFacts,
  ensureAnalysisParts,
  estimateLlmRunCostUsd,
  factRowsFromRuntimeEvidence,
  formatReasoningTokenSummary,
  formatRunCostSummary,
  getStorageItem,
  hasAnalysisParts,
  indicatorValuesFromToolEvidence,
  isAbortError,
  mergeRunTimelineItems,
  metadataForRuntimeToolResult,
  metadataForToolEnd,
  normalizeStoredAnalysisParts,
  normalizeThinkingTimeline,
  setStorageItem,
  sourceRowsFromRuntimeProvenance,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
  upsertFactRows,
  upsertToolPermissions,
} from '../chatStreamUtils'

describe('mergeRunTimelineItems', () => {
  it('preserves existing continuation items and merges result metadata into the original tool slot', () => {
    const existing = [
      {
        kind: 'commentary' as const,
        itemId: 'message-1',
        phase: 'commentary' as const,
        text: 'Checking the ledger.',
      },
      {
        kind: 'tool' as const,
        callId: 'call-1',
        toolName: 'ledger_read',
        executionGroup: { id: 'parallel-1', mode: 'parallel' as const, index: 0, size: 2 },
        step: {
          type: 'log' as const,
          agent: 'orchestrator' as const,
          action: 'Calling Ledger Read',
          metadata: { arguments: { account_id: 'cash' } },
        },
      },
    ]
    const continuation = [
      {
        kind: 'tool' as const,
        callId: 'call-1',
        toolName: 'ledger_read',
        step: {
          type: 'log' as const,
          agent: 'orchestrator' as const,
          action: 'Finished Ledger Read',
          metadata: { status: 'success', summary: 'Ledger loaded.' },
        },
      },
      {
        kind: 'activity' as const,
        itemId: 'run-1:4:0',
        step: {
          type: 'log' as const,
          agent: 'guardian' as const,
          action: 'Verification passed',
          metadata: { status: 'passed' },
        },
      },
      {
        kind: 'commentary' as const,
        itemId: 'message-2',
        phase: 'commentary' as const,
        text: 'The result is ready.',
      },
    ]

    expect(mergeRunTimelineItems(existing, continuation)).toMatchObject([
      { kind: 'commentary', itemId: 'message-1' },
      {
        kind: 'tool',
        callId: 'call-1',
        executionGroup: { id: 'parallel-1', mode: 'parallel', index: 0, size: 2 },
        step: {
          action: 'Finished Ledger Read',
          metadata: {
            arguments: { account_id: 'cash' },
            status: 'success',
            summary: 'Ledger loaded.',
          },
        },
      },
      { kind: 'activity', itemId: 'run-1:4:0', step: { action: 'Verification passed' } },
      { kind: 'commentary', itemId: 'message-2' },
    ])
  })
})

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
    vi.stubGlobal('localStorage', {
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
    } as Storage)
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

describe('factRowsFromRuntimeEvidence', () => {
  it('maps runtime evidence payloads into structured fact rows', () => {
    const rows = factRowsFromRuntimeEvidence({
      records: [
        {
          record_id: 'evidence-1',
          kind: 'metric',
          label: 'Runway',
          summary: 'Runway remains healthy.',
          value: { months: 7.5 },
          confidence: 0.95,
          provenance_ids: ['prov-1'],
          metadata: {
            unit: 'months',
            group: 'Liquidity',
            display_order: 0,
          },
        },
      ],
      provenance: [
        {
          provenance_id: 'prov-1',
          source_kind: 'web',
          title: 'Runway report',
          snippet: null,
          locator: {
            uri: 'https://example.com/runway-report',
            path: 'body',
            record_key: null,
            start_char: null,
            end_char: null,
          },
          metadata: {},
        },
      ],
    })

    expect(rows).toHaveLength(1)
    expect(rows[0]).toMatchObject({
      id: 'evidence-1',
      source: 'scout',
      kind: 'metric',
      label: 'Runway',
      numeric_value: 7.5,
      display_value: '7.5 months',
      unit: 'months',
      url: 'https://example.com/runway-report',
      fact_scope: 'external_market',
      group: 'Liquidity',
      display_order: 0,
      query_timestamp: expect.any(String),
    })
  })

  it('preserves display metadata from runtime evidence for hover cards', () => {
    const rows = factRowsFromRuntimeEvidence({
      records: [
        {
          record_id: 'q_014',
          kind: 'metric',
          label: 'Monthly Expense: 2026-04 (Groceries)',
          summary: '2,276.23 HKD',
          value: 2276.23,
          confidence: 1,
          provenance_ids: ['prov-ledger-1'],
          metadata: {
            display_value: '2,276.23 HKD',
            currency: 'HKD',
            tool_name: 'quant_get_expenses',
            field_path: 'expense_breakdown.trend.0.amount',
            group: 'expense_trend',
            metric_type: 'monthly_expense',
            period: '2026-04',
            category: 'Groceries',
          },
        },
      ],
      provenance: [
        {
          provenance_id: 'prov-ledger-1',
          source_kind: 'ledger',
          title: 'Monthly Expense: 2026-04 (Groceries)',
          snippet: null,
          locator: {
            uri: 'ledger://quant_get_expenses/q_014',
            path: 'expense_breakdown.trend.0.amount',
            record_key: 'q_014',
            start_char: null,
            end_char: null,
          },
          metadata: {},
        },
      ],
    })

    expect(rows[0]).toMatchObject({
      id: 'q_014',
      tool_name: 'quant_get_expenses',
      field_path: 'expense_breakdown.trend.0.amount',
      group: 'expense_trend',
      metadata: {
        metric_type: 'monthly_expense',
        period: '2026-04',
        category: 'Groceries',
      },
    })
  })

  it('backfills recent spending summary metadata from tool output when evidence is flat', () => {
    const rows = factRowsFromRuntimeEvidence(
      {
        records: [
          {
            record_id: 'q_001',
            kind: 'metric',
            label: 'Recent spending total (HKD)',
            summary: 'HKD 248.00',
            value: 248,
            confidence: 1,
            provenance_ids: ['prov-ledger-1'],
            metadata: {
              display_value: 'HKD 248.00',
              tool_name: 'ledger_recent_spending_read',
              field_path: 'currency_totals.0.amount',
              group: 'recent_spending_summary',
            },
          },
        ],
        provenance: [
          {
            provenance_id: 'prov-ledger-1',
            source_kind: 'ledger',
            title: 'Recent spending total (HKD)',
            snippet: null,
            locator: {
              uri: 'ledger://ledger_recent_spending_read/q_001',
              path: 'currency_totals.0.amount',
              record_key: 'q_001',
              start_char: null,
              end_char: null,
            },
            metadata: {},
          },
        ],
      },
      {
        toolName: 'ledger_recent_spending_read',
        toolOutput: {
          currency_totals: [{ currency: 'HKD', amount: 248, count: 7 }],
          period: {
            mode: 'this_week',
            start_date: '2026-06-08',
            end_date: '2026-06-10',
            timezone: 'Asia/Hong_Kong',
          },
          match: {
            query: 'coffee',
            matched_count: 7,
          },
        },
      }
    )

    expect(rows[0]?.metadata).toMatchObject({
      metric_type: 'recent_spending_total',
      currency: 'HKD',
      transaction_count: 7,
      period_mode: 'this_week',
      period_start_date: '2026-06-08',
      period_end_date: '2026-06-10',
      timezone: 'Asia/Hong_Kong',
      match_query: 'coffee',
      matched_count: 7,
    })
  })

  it('prefers preserved fact source and kind over market heuristics', () => {
    const rows = factRowsFromRuntimeEvidence({
      records: [
        {
          record_id: 'evidence-fx-1',
          kind: 'metric',
          label: 'FX USD_HKD',
          summary: 'Live FX quote',
          value: 7.8361,
          confidence: 1,
          provenance_ids: ['prov-market-fx-1'],
          metadata: {
            display_value: '7.836100',
            unit: 'rate',
            source: 'scout',
            fact_kind: 'metric',
            fact_scope: 'external_market',
            tool_name: 'market_fx_rates',
            field_path: 'rates.USD_HKD',
            url: 'https://example.com/fx/usd-hkd',
            display_order: 1,
          },
        },
      ],
      provenance: [
        {
          provenance_id: 'prov-market-fx-1',
          source_kind: 'market',
          title: 'FX USD_HKD',
          snippet: null,
          locator: {
            uri: 'https://example.com/fx/usd-hkd',
            path: 'rates.USD_HKD',
            record_key: null,
            start_char: null,
            end_char: null,
          },
          metadata: {},
        },
      ],
    })

    expect(rows).toHaveLength(1)
    expect(rows[0]).toMatchObject({
      id: 'evidence-fx-1',
      source: 'scout',
      kind: 'metric',
      display_value: '7.836100',
      fact_scope: 'external_market',
      tool_name: 'market_fx_rates',
      url: 'https://example.com/fx/usd-hkd',
    })
  })

  it('drops non-http provenance URIs from user-visible source rows', () => {
    const rows = sourceRowsFromRuntimeProvenance([
      {
        provenance_id: 'prov-memory',
        source_kind: 'memory',
        title: 'Previous session analysis',
        snippet: null,
        locator: {
          uri: 'memory://sessions/abc/interactions/def',
          path: null,
          record_key: null,
          start_char: null,
          end_char: null,
        },
        metadata: {},
      },
      {
        provenance_id: 'prov-web',
        source_kind: 'web',
        title: 'Runway report',
        snippet: null,
        locator: {
          uri: 'https://example.com/runway-report',
          path: null,
          record_key: null,
          start_char: null,
          end_char: null,
        },
        metadata: {},
      },
    ])

    expect(rows).toEqual([
      {
        url: 'https://example.com/runway-report',
        title: 'Runway report',
        source_type: 'web',
      },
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
      evidence: [
        {
          label: 'x',
          display_value: 'y',
          currency: 'HKD',
          display_order: 0,
          metadata: {
            metadata: {
              period_start_date: '2026-06-01',
              period_end_date: '2026-06-17',
            },
          },
        },
      ],
    })
    expect(meta.tool).toBe('quant')
    expect(meta.call_id).toBe('c1')
    expect(meta.duration_ms).toBe(10)
    expect(meta.evidence_count).toBe(1)
    expect(meta.summary).toBe('done')
    expect(meta.indicator_values).toEqual([
      {
        indicator: 'x',
        value: 'y',
        currency: 'HKD',
        group: null,
        metadata: {
          period_start_date: '2026-06-01',
          period_end_date: '2026-06-17',
        },
      },
    ])
  })
})

describe('metadataForRuntimeToolResult', () => {
  it('summarizes remember results with the saved memory title', () => {
    const meta = metadataForRuntimeToolResult({
      event: 'tool_result',
      run_id: 'run-remember',
      sequence: 1,
      node: 'tool_permission',
      call_id: 'call-memory',
      tool_name: 'remember',
      status: 'success',
      summary: 'Completed remember',
      output: {
        ok: true,
        op: 'create',
        memory_id: '46ef1177-2685-41dc-affc-152206c88799',
        memory_type: 'feedback',
        title: '影音订阅无需去重',
        message: 'Updating Memory',
      },
      provenance: [],
      evidence: [],
      artifacts: [],
      duration_ms: 15,
      display: {
        schema_version: 2,
        user_facing_name: 'Remember',
        group: 'memory',
        capability_kind: 'action',
        interaction_kind: 'none',
        activity_surface: 'work',
        result_surface: 'work',
        collapse_kind: 'default',
        result_kind: 'text',
        transparent_wrapper: false,
        render_grouped: false,
        state: 'success',
        label: 'Updating Memory',
      },
    })

    expect(meta.summary).toBe('Saved 影音订阅无需去重')
    expect(meta.display).toMatchObject({
      schema_version: 2,
      user_facing_name: 'Remember',
      capability_kind: 'action',
      activity_surface: 'work',
      label: 'Saved 影音订阅无需去重',
    })
  })

  it('projects runtime evidence through canonical fact rows', () => {
    const meta = metadataForRuntimeToolResult({
      event: 'tool_result',
      run_id: 'run-1',
      sequence: 1,
      node: 'synthesis',
      call_id: 'call-1',
      tool_name: 'quant_get_expenses',
      status: 'success',
      summary: 'Expense breakdown ready.',
      output: null,
      provenance: [],
      evidence: [
        {
          record_id: 'q_001',
          kind: 'metric',
          label: 'Total Expense',
          summary: '16,743.69 HKD',
          value: 16743.69,
          confidence: null,
          provenance_ids: [],
          metadata: {
            unit: 'currency',
            group: 'expense_total',
            currency: 'HKD',
            display_value: '16,743.69 HKD',
            query_timestamp: '2026-06-17T12:23:57.911576Z',
            display_order: 1,
            source: 'quant',
            fact_kind: 'metric',
            fact_scope: 'user_financial',
            metadata: {
              period: 'this_month',
              period_start_date: '2026-06-01',
              period_end_date: '2026-06-17',
            },
          },
        },
        {
          record_id: 'q_002',
          kind: 'metric',
          label: 'Expense: 住房',
          summary: '5,200.00 HKD',
          value: 5200,
          confidence: null,
          provenance_ids: [],
          metadata: {
            unit: 'currency',
            group: 'expense_category',
            currency: 'HKD',
            display_value: '5,200.00 HKD',
            query_timestamp: '2026-06-17T12:23:57.911836Z',
            display_order: 2,
            source: 'quant',
            fact_kind: 'metric',
            fact_scope: 'user_financial',
            metadata: {
              period: 'this_month',
              category: '住房',
              period_start_date: '2026-06-01',
              period_end_date: '2026-06-17',
            },
          },
        },
      ],
      artifacts: [],
      duration_ms: 59,
      display: null,
    })

    expect(meta.indicator_values).toEqual([
      {
        indicator: 'Total Expense',
        value: 16743.69,
        currency: 'HKD',
        group: 'expense_total',
        metadata: {
          period: 'this_month',
          period_start_date: '2026-06-01',
          period_end_date: '2026-06-17',
        },
      },
      {
        indicator: 'Expense: 住房',
        value: 5200,
        currency: 'HKD',
        group: 'expense_category',
        metadata: {
          period: 'this_month',
          category: '住房',
          period_start_date: '2026-06-01',
          period_end_date: '2026-06-17',
        },
      },
    ])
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

  it('drops stored reasoning_delta entries', () => {
    expect(
      normalizeThinkingTimeline([
        { type: 'reasoning_delta', text: 'hi', timestamp: 5, elapsed_ms: 2 },
      ])
    ).toEqual([])
  })

  it('drops thinking with reasoning_tokens', () => {
    expect(normalizeThinkingTimeline([{ type: 'thinking', reasoning_tokens: 3 }])).toEqual([])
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

  it('maps stored runtime events into the existing log timeline format', () => {
    const steps = normalizeThinkingTimeline([
      {
        event: 'run_started',
        run_id: 'run-1',
        sequence: 0,
        node: 'bootstrap',
        graph: 'vestry_langgraph',
        input: 'How is my runway?',
        thread_id: 'session-1',
      },
      {
        event: 'phase',
        run_id: 'run-1',
        sequence: 1,
        node: 'planning',
        phase: 'planning',
        status: 'completed',
        message: 'Prepared retrieval-first execution plan.',
      },
      {
        event: 'retrieval',
        run_id: 'run-1',
        sequence: 2,
        node: 'retrieval',
        source: 'web',
        query: 'runway context',
        items: [
          {
            provenance: {
              provenance_id: 'prov-1',
              source_kind: 'web',
              title: 'Runway report',
              locator: { uri: 'https://example.com/report' },
            },
            score: 0.82,
          },
        ],
        duration_ms: 14,
      },
      {
        event: 'tool_call',
        run_id: 'run-1',
        sequence: 3,
        node: 'tool_execution',
        call_id: 'call-1',
        tool_name: 'context_preflight',
        arguments: { selected_context_items: 1 },
      },
      {
        event: 'tool_result',
        run_id: 'run-1',
        sequence: 4,
        node: 'tool_execution',
        call_id: 'call-1',
        tool_name: 'context_preflight',
        status: 'success',
        summary: 'Prepared retrieved context for synthesis.',
        output: { selected_context_items: 1 },
        provenance: [
          {
            provenance_id: 'prov-1',
            source_kind: 'web',
            title: 'Runway report',
            locator: { uri: 'https://example.com/report' },
          },
        ],
        evidence: [
          {
            record_id: 'evidence-1',
            kind: 'metric',
            label: 'Runway',
            summary: 'Runway remains healthy.',
            value: { months: 7.5 },
            provenance_ids: ['prov-1'],
          },
        ],
        artifacts: [],
        duration_ms: 42,
      },
      {
        event: 'verification',
        run_id: 'run-1',
        sequence: 5,
        node: 'verification',
        verifier: 'guardian',
        status: 'flagged',
        summary: 'Deterministic post-answer verification is not yet implemented.',
        issues: [
          {
            severity: 'info',
            message: 'Verification remains advisory for now.',
            evidence_id: 'evidence-1',
          },
        ],
      },
      {
        event: 'run_completed',
        run_id: 'run-1',
        sequence: 6,
        node: null,
        output: {
          answer: { format: 'markdown', text: '## Runway\n\nHealthy.' },
          usage: { input_tokens: 10, output_tokens: 20, reasoning_tokens: 30 },
          duration_ms: 1200,
        },
      },
    ])

    expect(steps).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ type: 'log', action: 'Starting analysis pipeline' }),
        expect.objectContaining({
          type: 'log',
          action: 'Completed context_preflight',
          metadata: expect.objectContaining({
            source_urls: ['https://example.com/report'],
          }),
        }),
        expect.objectContaining({ type: 'log', action: 'Response ready' }),
      ])
    )
  })

  it('drops unknown runtime events instead of leaking invalid timeline entries', () => {
    expect(
      normalizeThinkingTimeline([
        {
          event: 'future_event',
          timestamp: 123,
        },
      ])
    ).toEqual([])
  })

  it('maps tool permission events into orchestrator timeline logs', () => {
    const steps = normalizeThinkingTimeline([
      {
        event: 'tool_permission_request',
        run_id: 'run-1',
        sequence: 3,
        node: 'tool_execution',
        call_id: 'call-1',
        tool_name: 'propose_transaction',
        arguments: { amount: 88.2 },
        reason: 'Approval required.',
        matched_rule: 'requires-user-interaction',
      },
      {
        event: 'tool_permission_resolved',
        run_id: 'run-1',
        sequence: 4,
        node: 'tool_execution',
        call_id: 'call-1',
        tool_name: 'propose_transaction',
        decision: 'deny',
        reason: 'Policy denied the request.',
        matched_rule: 'deny-ledger-write',
      },
    ])

    expect(steps).toEqual([
      expect.objectContaining({
        type: 'log',
        agent: 'orchestrator',
        action: 'Permission required for propose_transaction',
        metadata: expect.objectContaining({
          tool: 'propose_transaction',
          call_id: 'call-1',
          permission_status: 'pending',
          matched_rule: 'requires-user-interaction',
        }),
      }),
      expect.objectContaining({
        type: 'log',
        agent: 'orchestrator',
        action: 'Permission denied for propose_transaction',
        metadata: expect.objectContaining({
          tool: 'propose_transaction',
          call_id: 'call-1',
          permission_status: 'denied',
          matched_rule: 'deny-ledger-write',
        }),
      }),
    ])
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
  it('does not expose legacy approval helpers', async () => {
    const chatStreamUtils = await import('../chatStreamUtils')

    expect(chatStreamUtils).not.toHaveProperty('normalizeStoredApprovals')
    expect(chatStreamUtils).not.toHaveProperty('approvalRequestFromProposalToolOutput')
    expect(chatStreamUtils).not.toHaveProperty('upsertApprovalRequests')
  })

  it('appends thinking steps while preserving the first entry and newest tail', async () => {
    const { appendThinkingSteps } = (await import('../chatStreamUtils')) as unknown as {
      appendThinkingSteps: (
        existing: { type: 'log'; agent: 'quant'; action: string }[],
        next: { type: 'log'; agent: 'quant'; action: string }[],
        limit?: number
      ) => { type: 'log'; agent: 'quant'; action: string }[]
    }

    const step = (action: string) => ({ type: 'log' as const, agent: 'quant' as const, action })

    const next = appendThinkingSteps(
      [step('step-1'), step('step-2'), step('step-3')],
      [step('step-4'), step('step-5')],
      4
    )

    expect(next.map((item) => item.action)).toEqual(['step-1', 'step-3', 'step-4', 'step-5'])
  })

  it('coalesces adjacent reasoning deltas before applying the retention limit', async () => {
    const { appendThinkingSteps } = (await import('../chatStreamUtils')) as unknown as {
      appendThinkingSteps: (
        existing: Array<{
          type: 'reasoning_delta'
          text: string
          timestamp: number
          elapsed_ms: number
        }>,
        next: Array<{
          type: 'reasoning_delta'
          text: string
          timestamp: number
          elapsed_ms: number
        }>,
        limit?: number
      ) => Array<{ type: 'reasoning_delta'; text: string; timestamp: number; elapsed_ms: number }>
    }

    const delta = (text: string, elapsedMs: number) => ({
      type: 'reasoning_delta' as const,
      text,
      timestamp: elapsedMs,
      elapsed_ms: elapsedMs,
    })

    const next = appendThinkingSteps(
      [delta('first ', 10), delta('second ', 20)],
      [delta('third ', 30), delta('fourth', 40)],
      2
    )

    expect(next).toEqual([
      {
        type: 'reasoning_delta',
        text: 'first second third fourth',
        timestamp: 10,
        elapsed_ms: 40,
      },
    ])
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

  it('upserts tool permissions by call id and preserves prior arguments on resolution', () => {
    const pending = toolPermissionFromRuntimeRequest({
      event: 'tool_permission_request',
      run_id: 'run-1',
      sequence: 1,
      node: 'tool_execution',
      call_id: 'call-1',
      tool_name: 'propose_transaction',
      arguments: { amount: 88.2 },
      reason: 'Approval required.',
      matched_rule: 'requires-user-interaction',
      display: {
        user_facing_name: 'Transaction proposal',
        group: 'Ledger',
        collapse_kind: 'default',
        result_kind: 'approval',
        transparent_wrapper: false,
        render_grouped: false,
        state: 'ask',
        label: null,
        tag: null,
        artifact_ref: null,
      },
    })
    const resolved = toolPermissionFromRuntimeResolved({
      event: 'tool_permission_resolved',
      run_id: 'run-1',
      sequence: 2,
      node: 'tool_execution',
      call_id: 'call-1',
      tool_name: 'propose_transaction',
      decision: 'deny',
      reason: 'Policy denied the request.',
      matched_rule: 'deny-ledger-write',
      display: {
        user_facing_name: 'Transaction proposal',
        group: 'Ledger',
        collapse_kind: 'default',
        result_kind: 'approval',
        transparent_wrapper: false,
        render_grouped: false,
        state: 'deny',
        label: null,
        tag: null,
        artifact_ref: null,
      },
    })

    expect(upsertToolPermissions(undefined, pending)).toEqual([pending])
    expect(upsertToolPermissions([pending], resolved)).toEqual([
      {
        ...pending,
        status: 'denied',
        decision: 'deny',
        reason: 'Policy denied the request.',
        matchedRule: 'deny-ledger-write',
      },
    ])
  })

  it('does not reopen a resolved permission when a late request is replayed', () => {
    const resolved = {
      callId: 'call-question-1',
      toolName: 'ask_user_question',
      arguments: { answers: { 'question-1': 'Stable' } },
      decision: 'allow' as const,
      status: 'allowed' as const,
      reason: 'Answered.',
      matchedRule: 'user-decision',
    }
    const lateRequest = {
      callId: 'call-question-1',
      toolName: 'ask_user_question',
      arguments: {
        questions: [
          {
            question_id: 'question-1',
            question: 'How stable is your income?',
          },
        ],
      },
      decision: 'ask' as const,
      status: 'pending' as const,
      reason: 'Waiting for an answer.',
      matchedRule: 'requires-user-interaction',
    }

    expect(upsertToolPermissions([resolved], lateRequest)).toEqual([
      {
        ...resolved,
        arguments: {
          answers: { 'question-1': 'Stable' },
          questions: lateRequest.arguments.questions,
        },
      },
    ])
  })

  it('builds chat history messages from stored session items', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Record<string, unknown>[],
        startingMessageId?: number
      ) => {
        id: number
        role: 'user' | 'strategist' | 'system'
        content: string
        ref?: string
        sourceUrls?: string[]
        formulas?: Record<string, string>
        thinkingSteps?: Record<string, unknown>[]
        thinkingStartTime?: number
        reasoningText?: string
        interactionId?: string
        feedback?: 'up' | 'down' | null
      }[]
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
          thinking_steps: [
            { type: 'tool_start', tool_name: 'quant_scan', call_id: 'call-1', timestamp: 123 },
          ],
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
          feedback_vote: 1,
        },
      ],
      100
    )

    expect(messages).toHaveLength(2)
    expect(messages[0]).toMatchObject({
      id: 100,
      role: 'user',
      content: 'What is my runway?',
      interactionId: 'hist-1',
    })
    expect(messages[1]).toMatchObject({
      id: 101,
      role: 'strategist',
      content: 'Runway USD 99',
      ref: 'HIST-HIST',
      sourceUrls: ['https://existing.test/source'],
      formulas: { runway_math: '120-21' },
      thinkingStartTime: 123,
      interactionId: 'hist-1',
      feedback: 'up',
    })
    expect(messages[1]).not.toHaveProperty('reasoningText')
    expect(messages[1].thinkingSteps).toMatchObject([{ type: 'log', action: 'Calling quant_scan' }])
    expect(messages[1]).not.toHaveProperty('approvals')
  })

  it('replays stored tool permission continuations and patches the original permission card status', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Record<string, unknown>[],
        startingMessageId?: number
      ) => {
        id: number
        role: 'user' | 'strategist' | 'system'
        content: string
        toolPermissions?: Record<string, unknown>[]
        runTimeline?: Record<string, unknown>[]
      }[]
    }

    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-ask-1',
          query: 'Please record this transaction.',
          created_at: '2026-03-31T12:00:00Z',
          response_summary: 'Please review and approve the pending request before we continue.',
          markdown: 'Please review and approve the pending request before we continue.',
          parts: [
            {
              type: 'text',
              text: 'Please review and approve the pending request before we continue.',
            },
          ],
          facts: [],
          tool_permissions: [
            {
              call_id: 'call-ask-1',
              tool_name: 'propose_transaction',
              arguments: { amount: 88.2 },
              decision: 'ask',
              status: 'pending',
              reason: 'Approval required.',
              matched_rule: 'requires-user-interaction',
            },
          ],
        },
        {
          id: 'hist-resume-1',
          query: 'this synthetic query should not render',
          created_at: '2026-03-31T12:00:10Z',
          interaction_kind: 'tool_permission_decision',
          interaction_metadata: {
            call_id: 'call-ask-1',
            tool_name: 'propose_transaction',
            decision: 'allow',
            approved: true,
          },
          response_summary: 'Transaction recorded.',
          markdown: 'Transaction recorded.',
          parts: [{ type: 'text', text: 'Transaction recorded.' }],
          facts: [],
          tool_permissions: [
            {
              call_id: 'call-ask-1',
              tool_name: 'propose_transaction',
              arguments: {},
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matched_rule: 'user-decision',
            },
          ],
        },
      ],
      1
    )

    expect(messages).toHaveLength(4)
    expect(messages[1]).toMatchObject({
      role: 'strategist',
      content: 'Analysis complete.',
      toolPermissions: [
        {
          callId: 'call-ask-1',
          toolName: 'propose_transaction',
          status: 'allowed',
          decision: 'allow',
          reason: 'User approved the action.',
          matchedRule: 'user-decision',
        },
      ],
    })
    expect(messages[2]).toMatchObject({
      role: 'user',
      content: 'Approved tool permission for propose_transaction.',
    })
    expect(messages[3]).toMatchObject({
      role: 'strategist',
      content: 'Transaction recorded.',
      toolPermissions: [
        {
          callId: 'call-ask-1',
          toolName: 'propose_transaction',
          status: 'allowed',
          decision: 'allow',
        },
      ],
    })
  })

  it('falls back to stored summary or generic completion when history parts do not resolve content', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Record<string, unknown>[],
        startingMessageId?: number
      ) => { role: 'user' | 'strategist' | 'system'; content: string }[]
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
      1
    )

    expect(messages[1]).toMatchObject({ role: 'strategist', content: 'Summary fallback' })
    expect(messages[3]).toMatchObject({ role: 'strategist', content: 'Analysis complete.' })
  })

  it('hides the synthetic ask-user-question approval row while keeping the follow-up strategist reply', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Record<string, unknown>[],
        startingMessageId?: number
      ) => {
        id: number
        role: 'user' | 'strategist' | 'system'
        content: string
        toolPermissions?: Record<string, unknown>[]
        runTimeline?: Record<string, unknown>[]
      }[]
    }

    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-ask-pending',
          query: 'Please record this transaction.',
          created_at: '2026-04-14T12:00:00Z',
          response_summary: 'Please clarify.',
          markdown: 'Please clarify.',
          parts: [{ type: 'text', text: 'Please clarify.' }],
          facts: [],
          tool_permissions: [
            {
              call_id: 'call-ask-1',
              tool_name: 'ask_user_question',
              arguments: {
                request_id: 'request-account',
                questions: [
                  {
                    question_id: 'question-account',
                    header: 'Account',
                    question: 'Which account?',
                    multiSelect: false,
                    options: [
                      { label: 'Checking', description: 'Main' },
                      { label: 'Credit', description: 'Card' },
                    ],
                  },
                ],
              },
              decision: 'ask',
              status: 'pending',
              reason: 'User must choose.',
              matched_rule: 'requires-user-interaction',
            },
          ],
        },
        {
          id: 'hist-ask-resolved',
          query: 'this synthetic query should not render',
          created_at: '2026-04-14T12:00:10Z',
          interaction_kind: 'tool_permission_decision',
          interaction_metadata: {
            call_id: 'call-ask-1',
            tool_name: 'ask_user_question',
            decision: 'allow',
            approved: true,
          },
          response_summary: 'Thanks.',
          markdown: 'Thanks.',
          parts: [{ type: 'text', text: 'Thanks.' }],
          facts: [],
          tool_permissions: [
            {
              call_id: 'call-ask-1',
              tool_name: 'ask_user_question',
              arguments: {
                answers: { 'question-account': 'Checking' },
              },
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matched_rule: 'user-decision',
            },
          ],
        },
      ],
      1
    )

    expect(messages).toHaveLength(2)
    expect(messages[1]).toMatchObject({
      role: 'strategist',
      content: 'Thanks.',
      toolPermissions: [
        {
          callId: 'call-ask-1',
          toolName: 'ask_user_question',
          status: 'allowed',
          decision: 'allow',
          arguments: {
            request_id: 'request-account',
            questions: [
              expect.objectContaining({
                question_id: 'question-account',
                header: 'Account',
                question: 'Which account?',
              }),
            ],
            answers: {
              'question-account': 'Checking',
            },
          },
        },
      ],
      runTimeline: [
        {
          kind: 'ask_question',
          callId: 'call-ask-1',
          permission: {
            status: 'allowed',
            arguments: {
              request_id: 'request-account',
              questions: [
                expect.objectContaining({
                  question_id: 'question-account',
                  header: 'Account',
                  question: 'Which account?',
                }),
              ],
              answers: {
                'question-account': 'Checking',
              },
            },
          },
        },
      ],
    })
  })

  it('does not leave stale pending ask-user-question cards on earlier strategist history rows', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Record<string, unknown>[],
        startingMessageId?: number
      ) => {
        id: number
        role: 'user' | 'strategist' | 'system'
        content: string
        toolPermissions?: Record<string, unknown>[]
      }[]
    }

    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-ask-1',
          query: 'Please record this transaction.',
          created_at: '2026-04-14T12:00:00Z',
          response_summary: 'Please clarify the account.',
          markdown: 'Please clarify the account.',
          parts: [{ type: 'text', text: 'Please clarify the account.' }],
          facts: [],
          tool_permissions: [
            {
              call_id: 'call-ask-1',
              tool_name: 'ask_user_question',
              arguments: {
                questions: [
                  {
                    header: 'Account',
                    question: 'Which account?',
                    multiSelect: false,
                    options: [
                      { label: 'Checking', description: 'Main' },
                      { label: 'Credit', description: 'Card' },
                    ],
                  },
                ],
              },
              decision: 'ask',
              status: 'pending',
              reason: 'User must choose.',
              matched_rule: 'requires-user-interaction',
            },
          ],
        },
        {
          id: 'hist-ask-2',
          query: 'synthetic approval row one',
          created_at: '2026-04-14T12:00:10Z',
          interaction_kind: 'tool_permission_decision',
          interaction_metadata: {
            call_id: 'call-ask-1',
            tool_name: 'ask_user_question',
            decision: 'allow',
            approved: true,
          },
          response_summary: 'One more detail.',
          markdown: 'One more detail.',
          parts: [{ type: 'text', text: 'One more detail.' }],
          facts: [],
          tool_permissions: [
            {
              call_id: 'call-ask-1',
              tool_name: 'ask_user_question',
              arguments: {
                answers: { 'Which account?': 'Checking' },
              },
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matched_rule: 'user-decision',
            },
            {
              call_id: 'call-ask-2',
              tool_name: 'ask_user_question',
              arguments: {
                questions: [
                  {
                    header: 'Category',
                    question: 'Which category?',
                    multiSelect: false,
                    options: [
                      { label: 'Dining', description: 'Meals' },
                      { label: 'Transport', description: 'Travel' },
                    ],
                  },
                ],
              },
              decision: 'ask',
              status: 'pending',
              reason: 'User must choose.',
              matched_rule: 'requires-user-interaction',
            },
          ],
        },
        {
          id: 'hist-ask-3',
          query: 'synthetic approval row two',
          created_at: '2026-04-14T12:00:20Z',
          interaction_kind: 'tool_permission_decision',
          interaction_metadata: {
            call_id: 'call-ask-2',
            tool_name: 'ask_user_question',
            decision: 'allow',
            approved: true,
          },
          response_summary: 'All set.',
          markdown: 'All set.',
          parts: [{ type: 'text', text: 'All set.' }],
          facts: [],
          tool_permissions: [
            {
              call_id: 'call-ask-2',
              tool_name: 'ask_user_question',
              arguments: {
                answers: { 'Which category?': 'Dining' },
              },
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matched_rule: 'user-decision',
            },
          ],
        },
      ],
      1
    )

    const pendingAskQuestions = messages.flatMap((message) =>
      (message.toolPermissions ?? []).filter(
        (permission) =>
          permission.toolName === 'ask_user_question' && permission.status === 'pending'
      )
    )

    expect(messages).toHaveLength(2)
    expect(messages[1]).toMatchObject({
      role: 'strategist',
      content: 'All set.',
      toolPermissions: expect.arrayContaining([
        expect.objectContaining({
          callId: 'call-ask-1',
          status: 'allowed',
          decision: 'allow',
          arguments: expect.objectContaining({
            questions: [
              expect.objectContaining({
                question: 'Which account?',
              }),
            ],
            answers: {
              'Which account?': 'Checking',
            },
          }),
        }),
        expect.objectContaining({
          callId: 'call-ask-2',
          status: 'allowed',
          decision: 'allow',
          arguments: expect.objectContaining({
            questions: [
              expect.objectContaining({
                question: 'Which category?',
              }),
            ],
            answers: {
              'Which category?': 'Dining',
            },
          }),
        }),
      ]),
    })
    expect(pendingAskQuestions).toHaveLength(0)
  })

  it('prefers stored markdown for langgraph history replay when canonical parts are absent', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Record<string, unknown>[],
        startingMessageId?: number
      ) => {
        role: 'user' | 'strategist' | 'system'
        content: string
        thinkingSteps?: Record<string, unknown>[]
      }[]
    }

    const facts: FactRow[] = [
      {
        id: 'evidence-1',
        source: 'scout',
        kind: 'metric',
        label: 'Runway',
        display_value: '7.5 months',
        query_timestamp: '2026-03-24T12:34:56Z',
        fact_scope: 'external_market',
        url: 'https://example.com/runway-report',
      },
    ]

    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-2',
          query: 'How is my runway?',
          created_at: '2026-03-24T12:34:56Z',
          markdown: '## Runway\n\nHealthy.',
          response_summary: 'Healthy.',
          parts: null,
          facts,
          thinking_steps: [
            {
              event: 'run_started',
              run_id: 'run-1',
              sequence: 0,
              node: 'bootstrap',
              graph: 'vestry_langgraph',
              input: 'How is my runway?',
              thread_id: 'session-1',
            },
            {
              event: 'run_completed',
              run_id: 'run-1',
              sequence: 1,
              node: null,
              output: {
                answer: { format: 'markdown', text: '## Runway\n\nHealthy.' },
                usage: { input_tokens: 10, output_tokens: 20, reasoning_tokens: 30 },
                duration_ms: 1200,
              },
            },
          ],
        },
      ],
      1
    )

    expect(messages[1]).toMatchObject({
      role: 'strategist',
      content: '## Runway\n\nHealthy.',
      durationMs: 1200,
      facts,
      thinkingSteps: expect.arrayContaining([
        expect.objectContaining({ type: 'log', action: 'Starting analysis pipeline' }),
        expect.objectContaining({ type: 'log', action: 'Response ready' }),
      ]),
    })
  })

  it('replays failed history turns as system errors instead of strategist answers', async () => {
    const { buildChatHistoryFromHistory } = (await import('../chatStreamUtils')) as unknown as {
      buildChatHistoryFromHistory: (
        history: Record<string, unknown>[],
        startingMessageId?: number
      ) => {
        role: 'user' | 'strategist' | 'system'
        content: string
        parts?: Record<string, unknown>[]
        facts?: FactRow[]
        sources?: SourceRow[]
      }[]
    }

    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-failed',
          query: 'Why did this fail?',
          created_at: '2026-03-24T12:34:56Z',
          success: false,
          markdown: '## Run failed\n\nProvider is unavailable.',
          response_summary: 'Provider is unavailable.',
          parts: [{ type: 'text', text: 'should be ignored' }],
          facts: [
            {
              id: 'fact-1',
              source: 'scout',
              kind: 'metric',
              label: 'Runway',
              display_value: '7.5 months',
              query_timestamp: '2026-03-24T12:34:56Z',
              fact_scope: 'external_market',
            },
          ],
          source_urls: ['https://example.com/runway-report'],
        },
      ],
      1
    )

    expect(messages[1]).toMatchObject({
      role: 'system',
      content: 'Error: Provider is unavailable.',
      parts: [],
      facts: [],
      sources: [],
    })
  })
})

describe('analysis parts and facts', () => {
  it('analysisPartsFromMarkdown splits FACT tokens into text and ref parts', () => {
    expect(analysisPartsFromMarkdown('Runway {{FACT:q_001}} remains {{FACT:q_002}}.')).toEqual([
      { type: 'text', text: 'Runway ' },
      { type: 'ref', fact_id: 'q_001' },
      { type: 'text', text: ' remains ' },
      { type: 'ref', fact_id: 'q_002' },
      { type: 'text', text: '.' },
    ])
  })

  it('analysisPartsFromMarkdown accepts spaced, lowercase, and fullwidth FACT tokens', () => {
    expect(
      analysisPartsFromMarkdown('钻石防线（基于历史平均开销 ｛｛ fact : q_007 ｝｝）')
    ).toEqual([
      { type: 'text', text: '钻石防线（基于历史平均开销 ' },
      { type: 'ref', fact_id: 'q_007' },
      { type: 'text', text: '）' },
    ])
  })

  it('analysisPartsFromMarkdown splits ARTIFACT tokens into artifact ref parts', () => {
    expect(analysisPartsFromMarkdown('Intro\n\n{{ARTIFACT:table_001}}\n\nAnalysis')).toEqual([
      { type: 'text', text: 'Intro\n\n' },
      { type: 'artifact_ref', artifact_id: 'table_001' },
      { type: 'text', text: '\n\nAnalysis' },
    ])
  })

  it('analysisPartsFromMarkdown keeps a proposal anchor between surrounding narrative text', () => {
    expect(
      analysisPartsFromMarkdown(
        '请在下方查看提案。｛｛ PROPOSAL：proposal-group-1 ｝｝审批后继续。'
      )
    ).toEqual([
      { type: 'text', text: '请在下方查看提案。' },
      { type: 'proposal_ref', group_id: 'proposal-group-1' },
      { type: 'text', text: '审批后继续。' },
    ])
  })

  it('analysisPartsFromMarkdown leaves incomplete FACT tokens as text', () => {
    expect(analysisPartsFromMarkdown('Runway {{FACT:q_0')).toEqual([
      { type: 'text', text: 'Runway {{FACT:q_0' },
    ])
  })

  it('normalizeStoredAnalysisParts filters invalid entries', () => {
    expect(
      normalizeStoredAnalysisParts([
        { type: 'text', text: 'a' },
        { type: 'ref', fact_id: 'f1' },
        { type: 'artifact_ref', artifact_id: 'table_001' },
        { type: 'proposal_ref', group_id: 'proposal-group-1' },
        { type: 'text', text: 'before {{PROPOSAL:proposal-group-legacy}} after' },
        { type: 'ref', fact_id: '' },
        { type: 'proposal_ref', group_id: '' },
        null,
      ] as unknown[])
    ).toEqual([
      { type: 'text', text: 'a' },
      { type: 'ref', fact_id: 'f1' },
      { type: 'artifact_ref', artifact_id: 'table_001' },
      { type: 'proposal_ref', group_id: 'proposal-group-1' },
      { type: 'text', text: 'before ' },
      { type: 'proposal_ref', group_id: 'proposal-group-legacy' },
      { type: 'text', text: ' after' },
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

  it('upsertFactRows preserves richer existing metadata when the next fact omits it', () => {
    const original: FactRow = {
      id: 'fact-1',
      source: 'scout',
      kind: 'metric',
      label: 'Runway',
      display_value: '7.5 months',
      query_timestamp: '2026-03-24T12:34:56Z',
      fact_scope: 'external_market',
      tool_name: 'context_preflight',
      url: 'https://example.com/runway-report',
    }
    const terminal = {
      ...original,
      tool_name: undefined,
      url: undefined,
    }

    expect(upsertFactRows([original], terminal)).toEqual([
      expect.objectContaining({
        id: 'fact-1',
        tool_name: 'context_preflight',
        url: 'https://example.com/runway-report',
      }),
    ])
  })

  it('upsertFactRows preserves fact identity fields on duplicate ids', () => {
    const original: FactRow = {
      id: 'fact-1',
      source: 'scout',
      kind: 'metric',
      label: 'FX USD_HKD',
      display_value: '7.836100',
      query_timestamp: '2026-03-31T00:38:00Z',
      fact_scope: 'external_market',
      tool_name: 'market_fx_rates',
      url: 'https://example.com/fx/usd-hkd',
    }
    const weaker: FactRow = {
      ...original,
      source: 'quant',
      kind: 'price',
      fact_scope: 'derived',
      tool_name: undefined,
      url: undefined,
    }

    expect(upsertFactRows([original], weaker)).toEqual([
      expect.objectContaining({
        id: 'fact-1',
        source: 'scout',
        kind: 'metric',
        fact_scope: 'external_market',
        tool_name: 'market_fx_rates',
        url: 'https://example.com/fx/usd-hkd',
      }),
    ])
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
        [
          { type: 'text', text: 'x' },
          { type: 'ref', fact_id: 'f' },
          { type: 'ref', fact_id: 'missing' },
        ],
        facts
      )
    ).toBe('x99[missing]')
  })
})

describe('reasoningDeltaToTimelineEvent', () => {
  it('maps wire reasoning_delta to internal ReasoningDeltaEvent shape (full toEqual)', async () => {
    const { reasoningDeltaToTimelineEvent } = await import('../chatStreamUtils')
    const result = reasoningDeltaToTimelineEvent(
      {
        event: 'reasoning_delta',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        delta: 'I need to check the ledger.',
      },
      { timestamp: 1000, elapsedMs: 200 }
    )
    expect(result).toEqual({
      type: 'reasoning_delta',
      text: 'I need to check the ledger.',
      timestamp: 1000,
      elapsed_ms: 200,
    })
  })

  it('uses zero defaults when context is omitted', async () => {
    const { reasoningDeltaToTimelineEvent } = await import('../chatStreamUtils')
    const result = reasoningDeltaToTimelineEvent({
      event: 'reasoning_delta',
      run_id: 'run-1',
      sequence: 1,
      node: null,
      delta: 'hi',
    })
    expect(result).toEqual({
      type: 'reasoning_delta',
      text: 'hi',
      timestamp: 0,
      elapsed_ms: 0,
    })
  })

  it('handles empty delta string', async () => {
    const { reasoningDeltaToTimelineEvent } = await import('../chatStreamUtils')
    const result = reasoningDeltaToTimelineEvent({
      event: 'reasoning_delta',
      run_id: 'run-1',
      sequence: 1,
      node: null,
      delta: '',
    })
    expect(result).toEqual({
      type: 'reasoning_delta',
      text: '',
      timestamp: 0,
      elapsed_ms: 0,
    })
  })
})

describe('reasoningTokensFromEvent', () => {
  it('returns token count from wire reasoning event', async () => {
    const { reasoningTokensFromEvent } = await import('../chatStreamUtils')
    expect(
      reasoningTokensFromEvent({
        event: 'reasoning',
        run_id: 'run-1',
        sequence: 1,
        node: null,
        reasoning_tokens: 512,
      })
    ).toBe(512)
  })

  it('returns 0 when reasoning_tokens is 0', async () => {
    const { reasoningTokensFromEvent } = await import('../chatStreamUtils')
    expect(
      reasoningTokensFromEvent({
        event: 'reasoning',
        run_id: 'run-1',
        sequence: 1,
        node: null,
        reasoning_tokens: 0,
      })
    ).toBe(0)
  })
})

describe('runtimeEventToThinkingTimeline — reasoning events', () => {
  it('drops reasoning_delta wire events from the visible timeline', async () => {
    const { runtimeEventToThinkingTimeline } = await import('../chatStreamUtils')
    const steps = runtimeEventToThinkingTimeline(
      {
        event: 'reasoning_delta',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        delta: 'Checking burn rate...',
      },
      { timestamp: 5000, elapsedMs: 300 }
    )
    expect(steps).toEqual([])
  })

  it('keeps the reasoningDeltaToTimelineEvent helper isolated from visible timeline mapping', async () => {
    const { runtimeEventToThinkingTimeline, reasoningDeltaToTimelineEvent } = await import(
      '../chatStreamUtils'
    )
    const event = {
      event: 'reasoning_delta' as const,
      run_id: 'run-1',
      sequence: 1,
      node: 'synthesis' as string | null,
      delta: 'Consistent output.',
    }
    const context = { timestamp: 2000, elapsedMs: 100 }
    const fromTimeline = runtimeEventToThinkingTimeline(event, context)
    const fromDirect = reasoningDeltaToTimelineEvent(event, context)
    expect(fromTimeline).toEqual([])
    expect(fromDirect).toMatchObject({
      type: 'reasoning_delta',
      text: 'Consistent output.',
    })
  })

  it('maps reasoning (token summary) wire event to empty timeline steps', async () => {
    const { runtimeEventToThinkingTimeline } = await import('../chatStreamUtils')
    const steps = runtimeEventToThinkingTimeline({
      event: 'reasoning',
      run_id: 'run-1',
      sequence: 2,
      node: 'synthesis',
      reasoning_tokens: 1024,
    })
    expect(steps).toEqual([])
  })
})

describe('runtimeEventToThinkingTimeline — skill discovery retrieval', () => {
  it('renders a skill-source retrieval event as a "Matched N skills" log step with skill ids', async () => {
    const { runtimeEventToThinkingTimeline } = await import('../chatStreamUtils')
    const steps = runtimeEventToThinkingTimeline(
      {
        event: 'retrieval',
        run_id: 'run-1',
        sequence: 3,
        node: 'synthesis',
        source: 'skill',
        query: 'evaluate AAPL',
        items: [
          {
            provenance: {
              provenance_id: 'skill:inv-stock-eval',
              source_kind: 'system',
              title: 'inv-stock-eval',
            },
          },
          {
            provenance: {
              provenance_id: 'skill:fs-dcf-model',
              source_kind: 'system',
              title: 'fs-dcf-model',
            },
          },
        ],
      },
      { timestamp: 1000, elapsedMs: 50 }
    )
    expect(steps).toHaveLength(1)
    expect(steps[0]).toMatchObject({
      type: 'log',
      agent: 'orchestrator',
      action: 'Matched 2 skills',
      metadata: {
        source: 'skill',
        skills: ['inv-stock-eval', 'fs-dcf-model'],
      },
    })
  })

  it('suppresses non-skill (RAG) retrieval events', async () => {
    const { runtimeEventToThinkingTimeline } = await import('../chatStreamUtils')
    const steps = runtimeEventToThinkingTimeline({
      event: 'retrieval',
      run_id: 'run-1',
      sequence: 3,
      node: 'retrieval',
      source: 'web',
      query: 'AAPL news',
      items: [],
    })
    expect(steps).toEqual([])
  })

  it('suppresses a skill retrieval event with no items', async () => {
    const { runtimeEventToThinkingTimeline } = await import('../chatStreamUtils')
    const steps = runtimeEventToThinkingTimeline({
      event: 'retrieval',
      run_id: 'run-1',
      sequence: 3,
      node: 'synthesis',
      source: 'skill',
      query: 'hello',
      items: [],
    })
    expect(steps).toEqual([])
  })
})

describe('normalizeThinkingTimeline — reasoning events round-trip', () => {
  it('drops reasoning_delta entries stored in session history', () => {
    const steps = normalizeThinkingTimeline([
      { type: 'reasoning_delta', text: 'First thought.', timestamp: 100, elapsed_ms: 50 },
      { type: 'reasoning_delta', text: 'Second thought.', timestamp: 200, elapsed_ms: 150 },
    ])
    expect(steps).toEqual([])
  })

  it('drops stored runtime reasoning_delta events from timeline steps', () => {
    const steps = normalizeThinkingTimeline([
      {
        event: 'reasoning_delta',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        delta: 'Thinking about runway...',
      },
    ])
    expect(steps).toEqual([])
  })

  it('drops stored runtime reasoning (token-only) events from the timeline', () => {
    const steps = normalizeThinkingTimeline([
      {
        event: 'reasoning',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        reasoning_tokens: 256,
      },
    ])
    expect(steps).toEqual([])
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

describe('estimateLlmRunCostUsd', () => {
  it('prices Gemini 3.5 Flash with reasoning billed as output', () => {
    const cost = estimateLlmRunCostUsd(
      { input_tokens: 17_530, output_tokens: 16, reasoning_tokens: 340 },
      'gemini-3.5-flash'
    )
    expect(cost).not.toBeNull()
    expect(cost ?? 0).toBeCloseTo(0.0295, 3)
  })

  it('returns null when usage is empty', () => {
    expect(estimateLlmRunCostUsd(null, 'gemini-3.5-flash')).toBeNull()
    expect(
      estimateLlmRunCostUsd(
        { input_tokens: 0, output_tokens: 0, reasoning_tokens: 0 },
        'gemini-3.5-flash'
      )
    ).toBeNull()
  })

  it('formats sub-cent estimates', () => {
    expect(
      formatRunCostSummary(
        { input_tokens: 17_530, output_tokens: 16, reasoning_tokens: 340 },
        'gemini-3.5-flash'
      )
    ).toBe('~$0.03')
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

  it('ignores non-http existing entries and falls back to facts', () => {
    expect(
      deriveSourceUrlsFromFacts([factWithUrl('https://c')], ['', 'not-a-url', '  '], undefined)
    ).toEqual(['https://c'])
  })

  it('dedupes repeated https URLs', () => {
    expect(
      deriveSourceUrlsFromFacts(undefined, ['https://a', 'https://a', 'https://b'], [])
    ).toEqual(['https://a', 'https://b'])
  })
})
