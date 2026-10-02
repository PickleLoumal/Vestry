import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { useDreamProfile } from '../useDreamProfile'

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

describe('useDreamProfile', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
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

})
