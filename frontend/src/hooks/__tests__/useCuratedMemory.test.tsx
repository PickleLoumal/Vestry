import { UserApiError } from '@/lib/userClient'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import {
  dreamProfileStatusRefetchInterval,
  shouldRetryMemoryQuery,
  useCuratedList,
  useDreamProfile,
} from '../useCuratedMemory'

const ORIGINAL_FETCH = globalThis.fetch

function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  })
}

function wrapper({ children }: PropsWithChildren) {
  return <QueryClientProvider client={makeQueryClient()}>{children}</QueryClientProvider>
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'content-type': 'application/json' },
  })
}

describe('useCuratedMemory', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('does not send user_id when listing current-user memories', async () => {
    const calls: string[] = []
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      calls.push(url)
      return jsonResponse({ user_id: 'alice', count: 0, memories: [] })
    }) as typeof globalThis.fetch

    const { result } = renderHook(() => useCuratedList({ memory_type: 'preference' }), { wrapper })

    await waitFor(() => expect(result.current.data?.memories).toHaveLength(0))
    expect(calls).toEqual(['/memory/curated?memory_type=preference'])
  })

  it('retains the current-user Dream profile query without a run channel', async () => {
    const calls: string[] = []
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      calls.push(url)
      return jsonResponse({
        id: null,
        user_id: 'alice',
        title: 'Dream profile',
        current_revision_id: null,
        exists: false,
        content_markdown: '',
      })
    }) as typeof globalThis.fetch

    const { result } = renderHook(() => useDreamProfile('alice'), { wrapper })

    await waitFor(() => expect(result.current.data?.user_id).toBe('alice'))
    expect(calls).toEqual(['/memory/dream/profile'])
  })

  it('stops retrying memory reads and polling when curated memory is disabled', () => {
    const disabled = new UserApiError(409, 'curated memory is disabled', {
      detail: 'curated memory is disabled',
    })

    expect(shouldRetryMemoryQuery(0, disabled)).toBe(false)
    expect(dreamProfileStatusRefetchInterval(disabled, 15_000)).toBe(false)
    expect(dreamProfileStatusRefetchInterval(null, 15_000)).toBe(15_000)
  })

  it('uses the non-retrying memory policy for profile and curated-list reads', () => {
    const disabled = new UserApiError(409, 'curated memory is disabled', {
      detail: 'curated memory is disabled',
    })
    const client = makeQueryClient()
    const localWrapper = ({ children }: PropsWithChildren) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    )

    renderHook(() => useCuratedList({}, { enabled: false }), { wrapper: localWrapper })
    renderHook(() => useDreamProfile('alice', { enabled: false }), { wrapper: localWrapper })

    const queries = client.getQueryCache().getAll()
    expect(queries).toHaveLength(2)
    for (const query of queries) {
      expect(query.options.retry).toBe(shouldRetryMemoryQuery)
      expect((query.options.retry as typeof shouldRetryMemoryQuery)(0, disabled)).toBe(false)
    }
  })
})
