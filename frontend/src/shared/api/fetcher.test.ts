import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const captureTelemetryErrorMock = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: captureTelemetryErrorMock }))

const getSupabaseAccessTokenMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: getSupabaseAccessTokenMock,
}))

import { type ApiError, customFetch } from './fetcher'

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
  return { calls }
}

describe('customFetch', () => {
  it('reports handled HTTP failures with the same request id sent to the backend', async () => {
    const { calls } = captureFetch(async () =>
      makeJsonResponse(503, { detail: 'Database unavailable' })
    )
    await expect(
      customFetch('/accounts', { method: 'POST', body: { password: 'never-log' } })
    ).rejects.toThrow('Database unavailable')
    expect(captureTelemetryErrorMock).toHaveBeenCalledWith(
      expect.any(Error),
      'api_request_failed',
      expect.objectContaining({
        request_id: new Headers(calls[0].init.headers).get('X-Request-ID'),
        method: 'POST',
        url: '/accounts',
        http_status: 503,
      })
    )
    expect(JSON.stringify(captureTelemetryErrorMock.mock.calls.at(-1)?.[2])).not.toContain(
      'never-log'
    )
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

  it('adds Supabase bearer auth to generated REST calls', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/quant/deepscan', { method: 'POST', body: { horizon: 12 } })

    expect(calls[0]?.url).toBe('https://railway.test/quant/deepscan')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.credentials).toBe('omit')
    expect(calls[0]?.init.cache).toBeUndefined()
  })

  it('uses the admin CSRF header for generated admin mutations', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/admin/accounts/reconcile-opening', { method: 'POST' })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('X-Vestry-Admin')).toBe('1')
    expect(headers.get('X-Vestry-User')).toBeNull()
  })

  it('keeps local-app generated REST calls on local origin with cookie auth', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/quant/deepscan', { method: 'POST', body: { horizon: 12 } })

    expect(calls[0]?.url).toBe('/quant/deepscan')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBeNull()
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.credentials).toBe('include')
    expect(localStorage.removeItem).toHaveBeenCalledWith('vestry_api_url')
    expect(getSupabaseAccessTokenMock).not.toHaveBeenCalled()
  })

  it('does not add the user write header to generated reads', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/memory/curated', { method: 'GET' })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Accept')).toBe('application/json')
    expect(headers.get('X-Vestry-User')).toBeNull()
    expect(headers.get('Content-Type')).toBeNull()
    expect(calls[0]?.init.cache).toBe('no-store')
  })

  it('preserves explicit response and cache preferences', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/memory/curated', {
      method: 'GET',
      headers: { accept: 'application/vnd.vestry+json' },
      cache: 'reload',
    })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Accept')).toBe('application/vnd.vestry+json')
    expect(calls[0]?.init.cache).toBe('reload')
  })

  it('does not force JSON content-type for FormData uploads', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    const body = new FormData()
    body.append('file', new Blob(['avatar']), 'avatar.png')

    await customFetch('/auth/me/avatar', { method: 'POST', body })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('Content-Type')).toBeNull()
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.body).toBe(body)
  })

  it('does not force JSON content-type for URLSearchParams bodies', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    const body = new URLSearchParams({ scope: 'ledger' })

    await customFetch('/auth/token', { method: 'POST', body })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Content-Type')).toBeNull()
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.body).toBe(body)
  })

  it('parses non-JSON error bodies without reading the response stream twice', async () => {
    captureFetch(
      async () =>
        new Response('plain failure', {
          status: 500,
          headers: { 'content-type': 'text/plain' },
        })
    )

    await expect(customFetch('/agents/proposal-groups/group-1/approve-all')).rejects.toMatchObject({
      name: 'ApiError',
      status: 500,
      message: 'API Error 500',
      body: 'plain failure',
    } satisfies Partial<ApiError>)
  })

  it('reports a successful SPA fallback as an invalid API response', async () => {
    captureFetch(
      async () =>
        new Response('<!doctype html><title>Vestry</title>', {
          status: 200,
          headers: { 'content-type': 'text/html; charset=utf-8' },
        })
    )

    await expect(customFetch('/automation-runs/unread-count')).rejects.toMatchObject({
      name: 'ApiError',
      status: 200,
      message:
        'Expected a JSON API response from /automation-runs/unread-count but received text/html; charset=utf-8',
      body: {
        contentType: 'text/html; charset=utf-8',
        responseExcerpt: '<!doctype html><title>Vestry</title>',
      },
    } satisfies Partial<ApiError>)
  })
})
