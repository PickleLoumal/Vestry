import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const getSupabaseAccessTokenMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: getSupabaseAccessTokenMock,
}))

import { UserApiError, onUserUnauthorized, userClient } from './userClient'

const ORIGINAL_FETCH = globalThis.fetch

interface FetchCallSpy {
  url: string
  init: RequestInit
}

function makeJsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

function captureFetch(impl: (url: string, init: RequestInit) => Promise<Response>) {
  const calls: FetchCallSpy[] = []
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === 'string' ? input : input.toString()
    calls.push({ url, init })
    return impl(url, init)
  })
  globalThis.fetch = fn as unknown as typeof globalThis.fetch
  return { fn, calls }
}

describe('userClient', () => {
  it('retains the full unexpected body when a successful response is not JSON', async () => {
    const body = `<html>${'evidence'.repeat(3000)}FINAL_CANARY</html>`
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () => new Response(body, { status: 200, headers: { 'content-type': 'text/html' } })
      )
    )
    await expect(userClient.get('/diagnostic')).rejects.toMatchObject({
      status: 200,
      body: { contentType: 'text/html', responseText: body },
    })
  })
  it('preserves a non-JSON error response instead of consuming the body twice', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('Upstream database unavailable', { status: 503 }))
    )
    const { userFetch } = await import('./userClient')
    await expect(userFetch('/diagnostic')).rejects.toMatchObject({
      status: 503,
      message: 'Upstream database unavailable',
      body: 'Upstream database unavailable',
    })
  })
  let storage: Map<string, string>

  beforeEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
    storage = new Map([['vestry_api_url', 'https://railway.test/']])
    vi.stubGlobal('localStorage', {
      getItem: vi.fn((key: string) => storage.get(key) ?? null),
      setItem: vi.fn((key: string, value: string) => storage.set(key, value)),
      removeItem: vi.fn((key: string) => storage.delete(key)),
      clear: vi.fn(() => storage.clear()),
    })
    getSupabaseAccessTokenMock.mockResolvedValue('supabase-access-token')
  })

  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    getSupabaseAccessTokenMock.mockReset()
  })

  it('sends product requests to the configured API base URL with Supabase bearer auth', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await userClient.get('/auth/me')

    expect(calls[0]?.url).toBe('https://railway.test/auth/me')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(calls[0]?.init.credentials).toBe('omit')
  })

  it('uses local session cookies and clears stale remote API base in local-app mode', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await userClient.get('/auth/me')

    expect(calls[0]?.url).toBe('/auth/me')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBeNull()
    expect(calls[0]?.init.credentials).toBe('include')
    expect(localStorage.removeItem).toHaveBeenCalledWith('vestry_api_url')
    expect(getSupabaseAccessTokenMock).not.toHaveBeenCalled()
  })

  it('exchanges the Supabase bearer through the explicit local session endpoint', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await userClient.syncLocalSession()

    expect(calls[0]?.url).toBe('/auth/session')
    expect(calls[0]?.init.method).toBe('POST')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('X-Vestry-Auth-Mode')).toBeNull()
    expect(calls[0]?.init.credentials).toBe('include')
  })

  it('does not set JSON content-type for avatar FormData upload', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    const body = new FormData()
    body.append('file', new Blob(['avatar']), 'avatar.png')

    await userClient.postForm('/auth/me/avatar', body)

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Content-Type')).toBeNull()
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.body).toBe(body)
  })

  it('dispatches user unauthorized on 401 by default', async () => {
    captureFetch(async () => makeJsonResponse(401, { detail: 'expired' }))
    const handler = vi.fn()
    const off = onUserUnauthorized(handler)

    await expect(userClient.get('/auth/me')).rejects.toBeInstanceOf(UserApiError)

    expect(handler).toHaveBeenCalledTimes(1)
    expect(handler.mock.calls[0]?.[0]).toMatchObject({ url: 'https://railway.test/auth/me' })
    off()
  })
})
