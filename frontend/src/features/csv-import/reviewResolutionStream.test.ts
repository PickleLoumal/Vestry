import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { subscribeCsvReviewResolution } from './reviewResolutionStream'
import type {
  CsvReviewResolutionAction,
  CsvReviewResolutionItem,
  CsvReviewResolutionScope,
} from './types'

vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => '/api',
  isLocalAppMode: () => true,
}))

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: vi.fn(async () => null),
}))

class FakeWebSocket {
  static instances: FakeWebSocket[] = []

  readonly url: string
  readonly protocols: string[]
  sent: string[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: MessageEvent<string>) => void) | null = null
  onerror: (() => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null

  constructor(url: string, protocols: string[]) {
    this.url = url
    this.protocols = protocols
    FakeWebSocket.instances.push(this)
  }

  send(value: string) {
    this.sent.push(value)
  }

  close() {}

  open() {
    this.onopen?.()
  }

  message(value: unknown) {
    this.onmessage?.({ data: JSON.stringify(value) } as MessageEvent<string>)
  }

  disconnect(code: number, reason = '') {
    this.onclose?.({ code, reason } as CloseEvent)
  }
}

function workingRun(overrides: Record<string, unknown> = {}) {
  return {
    id: 'run-1',
    session_id: 'session-1',
    base_session_version: 1,
    selection_hash: 'selection',
    selected_row_ids: ['row-1'],
    status: 'working',
    provider: 'qwen',
    model: 'qwen3.6',
    provider_mode: 'chat_completions',
    stage: 'model',
    row_statuses: { 'row-1': 'working' },
    resolution_status_counts: {},
    token_usage: {},
    trajectory: [],
    prompt_version: 'csv-resolution-agent-v1',
    error: null,
    items: [],
    created_at: '2026-08-04T10:00:00Z',
    updated_at: '2026-08-04T10:00:00Z',
    ...overrides,
  }
}

function resolutionItem({
  id,
  action,
  rowId = 'row-1',
  scope = { kind: 'row', row_ids: ['row-1'], target_id: null },
  capabilityId,
}: {
  id: string
  action: CsvReviewResolutionAction | null
  rowId?: string | null
  scope?: CsvReviewResolutionScope
  capabilityId?: CsvReviewResolutionItem['capability_id']
}): CsvReviewResolutionItem {
  return {
    id,
    run_id: 'run-1',
    row_id: rowId,
    capability_id:
      capabilityId ?? (action?.kind === 'update_mapping' ? 'mapping_parser' : 'type_semantic'),
    scope,
    action,
    required_input: action
      ? null
      : { reason_code: 'exact_value_required', fields: ['amount'], prompt: 'Enter an amount.' },
    basis: { fingerprint: `basis-${id}`, snapshot: {} },
    contract_version: 'csv-review-action-v1',
    idempotency_key: `idempotency-${id}`,
    atomic_group_id: null,
    source: action ? 'resolution_agent' : 'deterministic',
    provider: action ? 'qwen' : null,
    model: action ? 'qwen3.6' : null,
    confidence: action ? 0.9 : null,
    evidence: action ? 'Evidence' : null,
    status: action ? 'resolved' : 'needs_user',
  }
}

describe('subscribeCsvReviewResolution', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket)
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('delivers one unified resolution result without waiting for a terminal snapshot', async () => {
    const onResult = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult,
    })
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))

    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({
      type: 'snapshot',
      run: workingRun(),
    })
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'ready' },
        items: [],
        resolution_status_counts: {
          unprocessed: 9,
          resolved: 1,
          applied: 0,
          needs_user: 0,
          failed: 0,
        },
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })

    expect(onResult).toHaveBeenCalledWith(
      expect.objectContaining({
        event: 'resolution_result',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'ready' },
      })
    )
  })

  it('accepts every typed action kind and a structured Needs you outcome', async () => {
    const onResult = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult,
    })
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({ type: 'snapshot', run: workingRun() })
    const items = [
      resolutionItem({
        id: 'classify',
        action: { kind: 'classify_row', transaction_type: 'expense' },
      }),
      resolutionItem({
        id: 'disposition',
        action: { kind: 'set_disposition', decision: 'include' },
      }),
      resolutionItem({ id: 'currency', action: { kind: 'set_currency', currency: 'CNY' } }),
      resolutionItem({
        id: 'settlement',
        action: {
          kind: 'set_settlement',
          settled_amount: '10.00',
          settled_currency: 'CNY',
          confirmed: true,
        },
      }),
      resolutionItem({
        id: 'duplicate',
        scope: {
          kind: 'duplicate_match',
          row_ids: ['row-1'],
          target_id: 'transaction-1',
        },
        action: {
          kind: 'decide_duplicate',
          match_transaction_id: 'transaction-1',
          decision: 'not_duplicate',
        },
      }),
      resolutionItem({
        id: 'recurring',
        scope: {
          kind: 'recurring_candidate',
          row_ids: ['row-1'],
          target_id: 'candidate-1',
        },
        action: {
          kind: 'review_recurring',
          candidate_id: 'candidate-1',
          classification: 'installment',
          details: {
            name: 'Installment plan',
            currency: 'CNY',
            frequency: 'monthly',
            amount_basis: 'repayment_per_period',
            amount: '10.00',
            fee_basis: 'none',
            installments_total: 12,
            installments_paid: 2,
          },
          confirmed_fields: [
            'recurring_type',
            'frequency',
            'amount_basis',
            'amount',
            'fee_basis',
            'fee_amount',
            'installments_total',
            'installments_paid',
          ],
        },
      }),
      resolutionItem({
        id: 'mapping',
        rowId: null,
        scope: { kind: 'session', row_ids: [], target_id: null },
        action: { kind: 'update_mapping', mapping: {}, reanalyze: true },
      }),
      resolutionItem({
        id: 'entities',
        action: {
          kind: 'confirm_entities',
          entity_kind: 'account',
          assignments: [
            {
              row_id: 'row-1',
              field: 'account',
              source_value: 'Wallet',
              entity: {
                reference_kind: 'pending_account',
                proposal_key: 'pending-account-1',
                name: 'New wallet',
                currency: 'CNY',
                account_type: 'asset',
              },
            },
          ],
        },
      }),
      resolutionItem({ id: 'needs-user', action: null }),
    ]
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'ready' },
        items,
        resolution_status_counts: { resolved: 1 },
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })

    expect(onResult).toHaveBeenCalledWith(expect.objectContaining({ items }))
  })

  it('keeps the registered unsupported capability visible only as Needs you', async () => {
    const onResult = vi.fn()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult,
      onProtocolError,
    })
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({ type: 'snapshot', run: workingRun() })
    const items = [
      resolutionItem({
        id: 'unsupported',
        action: null,
        capabilityId: 'unsupported_review_capability',
      }),
    ]
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'needs_user' },
        items,
        resolution_status_counts: { needs_user: 1 },
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })

    expect(onResult).toHaveBeenCalledWith(expect.objectContaining({ items }))
    expect(onProtocolError).not.toHaveBeenCalled()
  })

  it('rejects write actions from the fail-closed unsupported capability', async () => {
    const onResult = vi.fn()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult,
      onProtocolError,
    })
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({ type: 'snapshot', run: workingRun() })
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'ready' },
        items: [
          resolutionItem({
            id: 'unsafe-future-capability',
            action: { kind: 'set_disposition', decision: 'exclude' },
            capabilityId: 'unsupported_review_capability',
          }),
        ],
        resolution_status_counts: { resolved: 1 },
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })

    expect(onResult).not.toHaveBeenCalled()
    expect(onProtocolError).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'CSV resolution stream returned an invalid resolution result',
      })
    )
  })

  it('rejects an unregistered future capability even when it carries Needs you', async () => {
    const onResult = vi.fn()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult,
      onProtocolError,
    })
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({ type: 'snapshot', run: workingRun() })
    const futureItem = resolutionItem({ id: 'future-capability', action: null })
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'needs_user' },
        items: [{ ...futureItem, capability_id: 'future_tax_review' }],
        resolution_status_counts: { needs_user: 1 },
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })

    expect(onResult).not.toHaveBeenCalled()
    expect(onProtocolError).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'CSV resolution stream returned an invalid resolution result',
      })
    )
  })

  it('rejects an unknown entity reference variant instead of exposing a write action', async () => {
    const onResult = vi.fn()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult,
      onProtocolError,
    })
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({ type: 'snapshot', run: workingRun() })
    const item = resolutionItem({
      id: 'unknown-reference-variant',
      action: {
        kind: 'confirm_entities',
        entity_kind: 'account',
        assignments: [
          {
            row_id: 'row-1',
            field: 'account',
            source_value: 'Wallet',
            entity: {
              reference_kind: 'existing_account',
              id: 'account-1',
              name: 'Wallet',
              currency: 'CNY',
            },
          },
        ],
      },
    })
    const action = item.action
    if (!action || action.kind !== 'confirm_entities') throw new Error('Expected entity action')
    ;(action.assignments[0] as unknown as { entity: Record<string, unknown> }).entity = {
      reference_kind: 'future_account',
      id: 'account-1',
      name: 'Wallet',
      currency: 'CNY',
    }
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'ready' },
        items: [item],
        resolution_status_counts: { resolved: 1 },
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })

    expect(onResult).not.toHaveBeenCalled()
    expect(onProtocolError).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'CSV resolution stream returned an invalid resolution result',
      })
    )
  })

  it('rejects removed recurring detail aliases instead of reviving the old contract', async () => {
    const onResult = vi.fn()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult,
      onProtocolError,
    })
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({ type: 'snapshot', run: workingRun() })
    const item = resolutionItem({
      id: 'removed-recurring-alias',
      action: {
        kind: 'review_recurring',
        candidate_id: 'candidate-1',
        classification: 'installment',
        details: {
          frequency: 'monthly',
          amount_basis: 'repayment_per_period',
          amount: '10.00',
          fee_basis: 'none',
          installments_total: 12,
          installments_paid: 2,
        },
        confirmed_fields: ['recurring_type'],
      },
    })
    const action = item.action
    if (!action || action.kind !== 'review_recurring') throw new Error('Expected recurring action')
    ;(action.details as unknown as Record<string, unknown>).installment_amount = '10.00'
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'ready' },
        items: [item],
        resolution_status_counts: { resolved: 1 },
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })

    expect(onResult).not.toHaveBeenCalled()
    expect(onProtocolError).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'CSV resolution stream returned an invalid resolution result',
      })
    )
  })

  it.each([4400, 4401, 4402, 4403, 4404, 4500])(
    'does not reconnect after permanent close %i',
    async (closeCode) => {
      vi.useFakeTimers()
      const onProtocolError = vi.fn()
      subscribeCsvReviewResolution('session-1', 'run-1', {
        onSnapshot: vi.fn(),
        onResult: vi.fn(),
        onProtocolError,
      })
      await vi.advanceTimersByTimeAsync(0)
      const socket = FakeWebSocket.instances[0]
      socket.open()
      socket.disconnect(closeCode, `Permanent stream failure ${closeCode}`)
      await vi.advanceTimersByTimeAsync(20_000)

      expect(FakeWebSocket.instances).toHaveLength(1)
      expect(onProtocolError).toHaveBeenCalledWith(
        expect.objectContaining({ message: `Permanent stream failure ${closeCode}` })
      )
    }
  )

  it('reports a permanent error-frame detail only after its 4402 close', async () => {
    vi.useFakeTimers()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult: vi.fn(),
      onProtocolError,
    })
    await vi.advanceTimersByTimeAsync(0)
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({
      type: 'error',
      code: 'resolution_transport_contract_error',
      detail: 'Resolution event contract mismatch',
    })
    expect(onProtocolError).not.toHaveBeenCalled()

    socket.disconnect(4402)

    expect(onProtocolError).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'Resolution event contract mismatch' })
    )
  })

  it('reconnects after a transient close and restores from the next durable snapshot', async () => {
    vi.useFakeTimers()
    const onSnapshot = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot,
      onResult: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    const first = FakeWebSocket.instances[0]
    first.open()
    const run = workingRun()
    first.message({ type: 'snapshot', run })
    first.disconnect(1006)
    await vi.advanceTimersByTimeAsync(500)

    expect(FakeWebSocket.instances).toHaveLength(2)
    const restored = FakeWebSocket.instances[1]
    restored.open()
    restored.message({
      type: 'snapshot',
      run: {
        ...run,
        row_statuses: { 'row-1': 'ready' },
        updated_at: '2026-08-04T10:00:02Z',
      },
    })
    expect(onSnapshot).toHaveBeenLastCalledWith(
      expect.objectContaining({ row_statuses: { 'row-1': 'ready' } })
    )
  })

  it('reconnects after a close-only 1011 and restores a durable terminal snapshot', async () => {
    vi.useFakeTimers()
    const onSnapshot = vi.fn()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot,
      onResult: vi.fn(),
      onProtocolError,
    })
    await vi.advanceTimersByTimeAsync(0)
    const first = FakeWebSocket.instances[0]
    first.open()
    first.message({ type: 'snapshot', run: workingRun() })
    first.disconnect(1011, 'CSV resolution transport unavailable')
    await vi.advanceTimersByTimeAsync(500)

    expect(FakeWebSocket.instances).toHaveLength(2)
    const restored = FakeWebSocket.instances[1]
    restored.open()
    restored.message({
      type: 'snapshot',
      run: workingRun({
        status: 'ready',
        stage: 'ready',
        row_statuses: { 'row-1': 'ready' },
        updated_at: '2026-08-04T10:00:02Z',
      }),
    })
    restored.disconnect(1000, 'CSV review resolution stream is complete')
    await vi.advanceTimersByTimeAsync(20_000)

    expect(FakeWebSocket.instances).toHaveLength(2)
    expect(onSnapshot).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: 'ready', row_statuses: { 'row-1': 'ready' } })
    )
    expect(onProtocolError).not.toHaveBeenCalled()
  })

  it('stops on normal close after every selected row reaches a terminal status', async () => {
    vi.useFakeTimers()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult: vi.fn(),
      onProtocolError,
    })
    await vi.advanceTimersByTimeAsync(0)
    const socket = FakeWebSocket.instances[0]
    socket.open()
    socket.message({
      type: 'snapshot',
      run: workingRun({
        selected_row_ids: ['row-1', 'row-2'],
        row_statuses: { 'row-1': 'working', 'row-2': 'working' },
      }),
    })
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-1'],
        row_statuses: { 'row-1': 'ready' },
        items: [],
        resolution_status_counts: {},
        persisted_at: '2026-08-04T10:00:01Z',
        published_at: '2026-08-04T10:00:01.010Z',
      },
    })
    socket.message({
      type: 'event',
      data: {
        event: 'resolution_result',
        contract_version: 'csv-review-action-v1',
        run_id: 'run-1',
        session_id: 'session-1',
        affected_row_ids: ['row-2'],
        row_statuses: { 'row-2': 'needs_user' },
        items: [],
        resolution_status_counts: {},
        persisted_at: '2026-08-04T10:00:02Z',
        published_at: '2026-08-04T10:00:02.010Z',
      },
    })
    socket.disconnect(1000, 'CSV review resolution stream is complete')
    await vi.advanceTimersByTimeAsync(20_000)

    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(onProtocolError).not.toHaveBeenCalled()
  })

  it('terminates a working subscription when its initial snapshot is not acknowledged', async () => {
    vi.useFakeTimers()
    const onProtocolError = vi.fn()
    subscribeCsvReviewResolution('session-1', 'run-1', {
      onSnapshot: vi.fn(),
      onResult: vi.fn(),
      onProtocolError,
    })
    await vi.advanceTimersByTimeAsync(0)
    FakeWebSocket.instances[0].open()
    await vi.advanceTimersByTimeAsync(15_000)

    expect(onProtocolError).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'CSV resolution stream did not acknowledge the run' })
    )
    expect(FakeWebSocket.instances).toHaveLength(1)
  })
})
