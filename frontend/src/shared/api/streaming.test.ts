import { afterEach, describe, expect, it, vi } from 'vitest'

const getSupabaseAccessTokenMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: getSupabaseAccessTokenMock,
}))

import { createStreamRequest } from './streaming'

const ORIGINAL_FETCH = globalThis.fetch

describe('streaming API requests', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
    vi.unstubAllEnvs()
    getSupabaseAccessTokenMock.mockReset()
  })

  it('sends Supabase bearer auth on SSE requests without cookies', async () => {
    const calls: Array<{ url: string; init: RequestInit }> = []
    getSupabaseAccessTokenMock.mockResolvedValue('supabase-access-token')
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      calls.push({ url: typeof input === 'string' ? input : input.toString(), init })
      return new Response('', { status: 200 })
    }) as unknown as typeof globalThis.fetch

    await createStreamRequest(
      '/agents/analyze/sse',
      { query: 'run' },
      { baseUrl: 'https://railway.test' }
    )

    expect(calls[0]?.url).toBe('https://railway.test/agents/analyze/sse')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('Accept')).toBe('text/event-stream')
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.credentials).toBe('omit')
  })

  it('uses local cookie auth for SSE requests in local-app mode', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    const calls: Array<{ url: string; init: RequestInit }> = []
    getSupabaseAccessTokenMock.mockResolvedValue('supabase-access-token')
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      calls.push({ url: typeof input === 'string' ? input : input.toString(), init })
      return new Response('', { status: 200 })
    }) as unknown as typeof globalThis.fetch

    await createStreamRequest(
      '/agents/analyze/sse',
      { query: 'run' },
      { baseUrl: 'https://railway.test' }
    )

    expect(calls[0]?.url).toBe('/agents/analyze/sse')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBeNull()
    expect(headers.get('Accept')).toBe('text/event-stream')
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.credentials).toBe('include')
    expect(getSupabaseAccessTokenMock).not.toHaveBeenCalled()
  })
})
