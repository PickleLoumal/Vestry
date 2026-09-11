import { ApiError, customFetch } from '@/shared/api/fetcher'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { type ReactNode, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  getSubscriptionAppStoreLookupUrl,
  getSubscriptionOccurrencesUrl,
  getSubscriptionsListUrl,
  subscriptionKeys,
  subscriptionOccurrenceItemsSchema,
  useUpdateSubscription,
} from './api'

vi.mock('@/shared/api/fetcher', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/fetcher')>()),
  customFetch: vi.fn(),
}))

describe('subscriptions api', () => {
  it('explicitly requests inactive subscriptions when activeOnly is false', () => {
    expect(getSubscriptionsListUrl(false, '2026-08-02')).toBe(
      '/subscriptions?active_only=false&as_of=2026-08-02'
    )
  })

  it('keeps active-only callers on the backend active filter', () => {
    expect(getSubscriptionsListUrl(true, '2026-08-02')).toBe(
      '/subscriptions?active_only=true&as_of=2026-08-02'
    )
  })

  it('builds the canonical occurrence window URL', () => {
    expect(getSubscriptionOccurrencesUrl('2026-08-01', '2026-08-31', '2026-08-02')).toBe(
      '/subscriptions/occurrences?start_date=2026-08-01&end_date=2026-08-31&as_of=2026-08-02&active_only=false'
    )
  })

  it('rejects occurrence response items that are not an array', () => {
    expect(() => subscriptionOccurrenceItemsSchema.parse({ items: {} })).toThrow()
  })

  it('builds an encoded App Store lookup URL', () => {
    expect(
      getSubscriptionAppStoreLookupUrl('https://apps.apple.com/us/app/chatgpt/id6448311069')
    ).toBe(
      '/subscriptions/app-store/lookup?url=https%3A%2F%2Fapps.apple.com%2Fus%2Fapp%2Fchatgpt%2Fid6448311069&country=us'
    )
  })
})

describe('subscription lifecycle', () => {
  beforeEach(() => {
    vi.mocked(customFetch).mockReset()
  })
  function setup() {
    const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    const list = subscriptionKeys.list(false, '2026-09-07')
    const occurrences = subscriptionKeys.occurrences('2026-09-01', '2026-09-30', '2026-09-07')
    client.setQueryData(list, { items: [] })
    client.setQueryData(occurrences, { items: [] })
    const hook = renderHook(() => useUpdateSubscription(), {
      wrapper: ({ children }: { children: ReactNode }) =>
        createElement(QueryClientProvider, { client }, children),
    })
    return { ...hook, client, list, occurrences }
  }
  it.each(['pause', 'resume'] as const)(
    'patches %s with a version and date, then refreshes every subscription view',
    async (action) => {
      vi.mocked(customFetch).mockResolvedValue({
        id: 'sub_1',
        active: action === 'resume',
        version: 3,
      })
      const { result, client, list, occurrences } = setup()
      await act(async () => {
        await result.current.mutateAsync({
          id: 'sub_1',
          active: action === 'resume',
          expected_version: 2,
          as_of: '2026-09-07',
        })
      })
      expect(customFetch).toHaveBeenCalledWith('/subscriptions/sub_1', {
        method: 'PATCH',
        body: { expected_version: 2, as_of: '2026-09-07', active: action === 'resume' },
      })
      expect(client.getQueryState(list)?.isInvalidated).toBe(true)
      expect(client.getQueryState(occurrences)?.isInvalidated).toBe(true)
      client.clear()
    }
  )
  it('refreshes stale data after a conflict without retrying the transition', async () => {
    vi.mocked(customFetch).mockRejectedValue(new ApiError(409, 'stale version'))
    const { result, client, list } = setup()
    await act(async () => {
      await expect(
        result.current.mutateAsync({
          id: 'sub_1',
          active: false,
          expected_version: 2,
          as_of: '2026-09-07',
        })
      ).rejects.toThrow('stale version')
    })
    expect(customFetch).toHaveBeenCalledTimes(1)
    expect(client.getQueryState(list)?.isInvalidated).toBe(true)
    client.clear()
  })
})
