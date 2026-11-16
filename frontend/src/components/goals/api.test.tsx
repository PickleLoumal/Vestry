import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

const freshness = {
  status: 'fresh',
  as_of: '2026-08-07',
  captured_at: '2026-08-07T23:59:59Z',
  evaluator_version: 'goal-evaluator-v1',
}

const batchScope = {
  scope_kind: 'goal_health_series_batch',
  ledger_id: 'ledger-1',
  timezone: 'Asia/Shanghai',
  reporting_currency: 'HKD',
  goal_ids: [],
  factor_keys: [],
  start_date: '2026-05-07',
  end_date: '2026-08-07',
  as_of: '2026-08-07',
  include_partial: true,
  grain: 'month',
  evaluator_version: 'goal-evaluator-v1',
}

vi.mock('@/shared/api/fetcher', () => ({ customFetch: mocks.customFetch }))

import {
  useArchiveGoal,
  useBindGoalFunding,
  useCreateGoal,
  useGoalFactorCatalog,
  useGoalHealthSeries,
  useGoalHealthSeriesBatch,
  useGoalMetricSeries,
  useGoals,
  useMoveGoalFunds,
  usePreviewGoalArchive,
  usePreviewGoalFunds,
  useRebindGoalFunding,
  useUnbindGoalFunding,
} from './api'

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { mutations: { retry: false }, queries: { retry: false } },
  })
  return function Wrapper({ children }: PropsWithChildren) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  }
}

function generatedJsonRequest(body: unknown) {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

describe('Goal API', () => {
  beforeEach(() => mocks.customFetch.mockReset())

  it('keeps React Query mutation context out of HTTP request options', async () => {
    const request = {
      idempotency_key: 'goal-create-test',
      definition: { title: 'Save', effective_from: '2026-11-16' },
    }
    mocks.customFetch.mockResolvedValue({})
    const { result } = renderHook(() => useCreateGoal(), { wrapper: createWrapper() })
    await act(() => result.current.mutateAsync(request))
    expect(mocks.customFetch).toHaveBeenCalledWith('/goals', generatedJsonRequest(request))
  })

  it('uses the canonical portfolio and factor catalog routes', async () => {
    mocks.customFetch.mockResolvedValueOnce({ goals: [] }).mockResolvedValueOnce({ factors: [] })

    renderHook(() => useGoals(['draft', 'active', 'paused']), { wrapper: createWrapper() })
    renderHook(() => useGoalFactorCatalog(), { wrapper: createWrapper() })

    await waitFor(() => expect(mocks.customFetch).toHaveBeenCalledTimes(2))
    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      1,
      '/goals/portfolio?lifecycle_states=draft&lifecycle_states=active&lifecycle_states=paused',
      { method: 'GET' }
    )
    expect(mocks.customFetch).toHaveBeenNthCalledWith(2, '/goals/factors/catalog', {
      method: 'GET',
    })
  })

  it('reads all chart series in one batch request', async () => {
    mocks.customFetch.mockResolvedValue({
      series: [],
      grain: 'month',
      scope_payload: batchScope,
      scope_fingerprint: 'a'.repeat(64),
      as_of: '2026-08-07',
      freshness,
    })

    renderHook(
      () =>
        useGoalHealthSeriesBatch(['goal-1', 'goal-2'], {
          startDate: '2026-05-07',
          endDate: '2026-08-07',
        }),
      { wrapper: createWrapper() }
    )

    await waitFor(() => expect(mocks.customFetch).toHaveBeenCalledOnce())
    expect(mocks.customFetch).toHaveBeenCalledWith(
      '/goals/health-series?goal_ids=goal-1&goal_ids=goal-2&start_date=2026-05-07&end_date=2026-08-07&include_partial=true',
      { method: 'GET' }
    )
  })

  it('reads a single Goal chart through the canonical batch endpoint', async () => {
    mocks.customFetch.mockResolvedValue({
      series: [
        {
          goal_id: 'goal-one',
          title: 'Goal one',
          lifecycle_state: 'active',
          priority: 'medium',
          current_or_last_health: null,
          weakest_factor_rule_id: null,
          points: [],
        },
      ],
      grain: 'month',
      scope_payload: { ...batchScope, goal_ids: ['goal-one'] },
      scope_fingerprint: 'b'.repeat(64),
      as_of: '2026-08-07',
      freshness,
    })

    const series = renderHook(() => useGoalHealthSeries('goal-one'), {
      wrapper: createWrapper(),
    })

    await waitFor(() => expect(series.result.current.data?.goal_id).toBe('goal-one'))
    expect(mocks.customFetch).toHaveBeenCalledWith(
      '/goals/health-series?goal_ids=goal-one&include_partial=true',
      { method: 'GET' }
    )
  })

  it('reads Goal analytics from metric history instead of revision health history', async () => {
    mocks.customFetch.mockResolvedValue({ goal_id: 'goal-one', series: [] })

    renderHook(
      () =>
        useGoalMetricSeries('goal-one', {
          startDate: '2026-05-07',
          endDate: '2026-08-07',
        }),
      { wrapper: createWrapper() }
    )

    await waitFor(() => expect(mocks.customFetch).toHaveBeenCalledOnce())
    expect(mocks.customFetch).toHaveBeenCalledWith(
      '/goals/goal-one/metric-series?start_date=2026-05-07&end_date=2026-08-07&include_partial=true',
      { method: 'GET' }
    )
  })

  it('maps contribution and release account roles onto their endpoints', async () => {
    mocks.customFetch.mockResolvedValue({})
    const contribution = renderHook(() => usePreviewGoalFunds('goal-one', 'contribution'), {
      wrapper: createWrapper(),
    })
    const release = renderHook(() => usePreviewGoalFunds('goal-one', 'release'), {
      wrapper: createWrapper(),
    })

    await act(() =>
      contribution.result.current.mutateAsync({ account_id: 'source-1', amount: '100' })
    )
    await act(() =>
      release.result.current.mutateAsync({ account_id: 'destination-1', amount: '80' })
    )

    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      1,
      '/goals/goal-one/contributions/preview',
      generatedJsonRequest({ source_account_id: 'source-1', amount: '100' })
    )
    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      2,
      '/goals/goal-one/releases/preview',
      generatedJsonRequest({ destination_account_id: 'destination-1', amount: '80' })
    )
  })

  it('keeps funding bind, rebind, and unbind as distinct operational commands', async () => {
    mocks.customFetch.mockResolvedValue({ success: true })
    const bind = renderHook(() => useBindGoalFunding(), { wrapper: createWrapper() })
    const rebind = renderHook(() => useRebindGoalFunding('goal-one'), {
      wrapper: createWrapper(),
    })
    const unbind = renderHook(() => useUnbindGoalFunding('goal-one'), {
      wrapper: createWrapper(),
    })
    const expectedState = {
      definition_revision_id: 'definition-1',
      lifecycle_state: 'active' as const,
      funding_binding_revision: 2,
    }

    await act(() =>
      bind.result.current.mutateAsync({
        goal_id: 'goal-one',
        binding: {
          funding_mode: 'virtual',
          idempotency_key: 'bind-command-0001',
          expected_state: expectedState,
        },
      })
    )
    await act(() =>
      rebind.result.current.mutateAsync({
        funding_mode: 'existing',
        existing_account_id: 'account-hkd',
        idempotency_key: 'rebind-command-0001',
        expected_state: expectedState,
        reason: 'Use the dedicated account',
      })
    )
    await act(() =>
      unbind.result.current.mutateAsync({
        idempotency_key: 'unbind-command-0001',
        expected_state: expectedState,
        reason: 'Pause funding',
      })
    )

    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      1,
      '/goals/goal-one/funding-bindings',
      generatedJsonRequest({
        funding_mode: 'virtual',
        idempotency_key: 'bind-command-0001',
        expected_state: expectedState,
      })
    )
    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      2,
      '/goals/goal-one/funding-bindings/rebind',
      generatedJsonRequest({
        funding_mode: 'existing',
        existing_account_id: 'account-hkd',
        idempotency_key: 'rebind-command-0001',
        expected_state: expectedState,
        reason: 'Use the dedicated account',
      })
    )
    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      3,
      '/goals/goal-one/funding-bindings/unbind',
      generatedJsonRequest({
        idempotency_key: 'unbind-command-0001',
        expected_state: expectedState,
        reason: 'Pause funding',
      })
    )
  })

  it('posts a confirmed funds move with frozen settlement terms', async () => {
    mocks.customFetch.mockResolvedValue({ success: true })
    const release = renderHook(() => useMoveGoalFunds('goal-1', 'release'), {
      wrapper: createWrapper(),
    })

    const writePayload = {
      goal_id: 'goal-1',
      direction: 'release' as const,
      counterparty_account_id: 'destination-1',
      amount: '780',
      expected_definition_revision_id: 'definition-2',
      expected_lifecycle_state: 'active' as const,
      expected_funding_account_id: 'goal-account-1',
      expected_binding_revision: 2,
      expected_funding_amount: '1000',
      expected_source_available_balance: '1000',
      expected_source_currency: 'HKD',
      expected_destination_currency: 'USD',
      expected_quote_date: '2026-08-07',
      expected_system_fx_rate: '0.128205',
      settled_amount: '100',
      executed_fx_rate: '0.128205',
      fx_fee_amount: '2.5',
      fx_fee_currency: 'HKD',
    }
    await act(() =>
      release.result.current.mutateAsync({
        write_payload: writePayload,
        idempotency_key: 'goal-release-stable-key',
      })
    )

    expect(mocks.customFetch).toHaveBeenCalledWith(
      '/goals/goal-1/releases',
      generatedJsonRequest({
        write_payload: writePayload,
        idempotency_key: 'goal-release-stable-key',
      })
    )
  })

  it('previews and posts atomic funded-Goal archive data', async () => {
    mocks.customFetch.mockResolvedValue({ success: true })
    const preview = renderHook(() => usePreviewGoalArchive('goal-1'), {
      wrapper: createWrapper(),
    })
    const archive = renderHook(() => useArchiveGoal('goal-1'), {
      wrapper: createWrapper(),
    })

    const body = { replacement_account_ids: { 'source-row': 'replacement-1' } }
    const writePayload = {
      goal_id: 'goal-1',
      replacement_account_ids: body.replacement_account_ids,
      fx_overrides: {},
      expected_definition_revision_id: 'definition-2',
      expected_lifecycle_state: 'active' as const,
      expected_funding_account_id: 'goal-account-1',
      expected_binding_revision: 2,
      expected_funding_amount: '1000',
      expected_source_outstanding_amounts: { 'source-row': '1000' },
      expected_replacement_currencies: { 'source-row': 'HKD' },
      expected_quote_date: '2026-08-07',
      expected_system_fx_rates: {},
    }
    await act(() => preview.result.current.mutateAsync(body))
    await act(() =>
      archive.result.current.mutateAsync({
        idempotency_key: 'archive-command-0001',
        write_payload: writePayload,
      })
    )

    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      1,
      '/goals/goal-1/archive/preview',
      generatedJsonRequest(body)
    )
    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      2,
      '/goals/goal-1/archive',
      generatedJsonRequest({
        idempotency_key: 'archive-command-0001',
        write_payload: writePayload,
      })
    )
  })
})
