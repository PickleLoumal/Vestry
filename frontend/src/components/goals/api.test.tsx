import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api/fetcher', () => ({ customFetch: mocks.customFetch }))

import {
  useArchiveSavingsGoal,
  useMoveGoalFunds,
  usePreviewGoalFunds,
  usePreviewSavingsGoalArchive,
} from './api'

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { mutations: { retry: false }, queries: { retry: false } },
  })
  return function Wrapper({ children }: PropsWithChildren) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  }
}

describe('savings Goal funds API', () => {
  beforeEach(() => mocks.customFetch.mockReset())

  it('maps contribution and release account roles onto their preview endpoints', async () => {
    mocks.customFetch.mockResolvedValue({})
    const contribution = renderHook(() => usePreviewGoalFunds('goal/one', 'contribution'), {
      wrapper: createWrapper(),
    })
    const release = renderHook(() => usePreviewGoalFunds('goal/one', 'release'), {
      wrapper: createWrapper(),
    })

    await act(() =>
      contribution.result.current.mutateAsync({ account_id: 'source-1', amount: 100 })
    )
    await act(() => release.result.current.mutateAsync({ account_id: 'destination-1', amount: 80 }))

    expect(mocks.customFetch).toHaveBeenNthCalledWith(
      1,
      '/goals/goal%2Fone/contributions/preview',
      {
        method: 'POST',
        body: { source_account_id: 'source-1', amount: 100 },
      }
    )
    expect(mocks.customFetch).toHaveBeenNthCalledWith(2, '/goals/goal%2Fone/releases/preview', {
      method: 'POST',
      body: { destination_account_id: 'destination-1', amount: 80 },
    })
  })

  it('posts a confirmed funds move with the quoted settlement and stable key', async () => {
    mocks.customFetch.mockResolvedValue({ success: true })
    const release = renderHook(() => useMoveGoalFunds('goal-1', 'release'), {
      wrapper: createWrapper(),
    })

    await act(() =>
      release.result.current.mutateAsync({
        account_id: 'destination-1',
        amount: 780,
        settled_amount: 100,
        executed_fx_rate: 0.128205,
        fx_fee_amount: 2.5,
        fx_fee_currency: 'HKD',
        idempotency_key: 'goal-release-stable-key',
      })
    )

    expect(mocks.customFetch).toHaveBeenCalledWith('/goals/goal-1/releases', {
      method: 'POST',
      body: {
        destination_account_id: 'destination-1',
        amount: 780,
        settled_amount: 100,
        executed_fx_rate: 0.128205,
        fx_fee_amount: 2.5,
        fx_fee_currency: 'HKD',
        idempotency_key: 'goal-release-stable-key',
      },
    })
  })

  it('previews archive replacements before posting per-source FX overrides', async () => {
    mocks.customFetch.mockResolvedValue({ success: true })
    const preview = renderHook(() => usePreviewSavingsGoalArchive('goal-1'), {
      wrapper: createWrapper(),
    })
    const archive = renderHook(() => useArchiveSavingsGoal('goal-1'), {
      wrapper: createWrapper(),
    })

    await act(() =>
      preview.result.current.mutateAsync({
        replacement_account_ids: { 'source-row': 'replacement-1' },
      })
    )
    await act(() =>
      archive.result.current.mutateAsync({
        replacement_account_ids: { 'source-row': 'replacement-1' },
        fx_overrides: {
          'source-row': { settled_amount: 1_580, executed_fx_rate: 0.1264 },
        },
      })
    )

    expect(mocks.customFetch).toHaveBeenNthCalledWith(1, '/goals/goal-1/archive/preview', {
      method: 'POST',
      body: { replacement_account_ids: { 'source-row': 'replacement-1' } },
    })
    expect(mocks.customFetch).toHaveBeenNthCalledWith(2, '/goals/goal-1/archive', {
      method: 'POST',
      body: {
        replacement_account_ids: { 'source-row': 'replacement-1' },
        fx_overrides: {
          'source-row': { settled_amount: 1_580, executed_fx_rate: 0.1264 },
        },
      },
    })
  })
})
