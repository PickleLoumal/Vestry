import { renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useApi } from './useApi'

const getSupabaseAccessTokenMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: getSupabaseAccessTokenMock,
}))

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

describe('useApi', () => {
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
    getSupabaseAccessTokenMock.mockReset()
  })

  it('sends Supabase bearer auth and omits cookies on health checks', async () => {
    const { calls } = captureFetch(async () =>
      makeJsonResponse(200, { status: 'ok', timestamp: 'now', ledger_db_ok: true })
    )
    const { result } = renderHook(() => useApi())

    await result.current.healthCheck()

    expect(calls[0]?.url).toBe('https://railway.test/health')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(calls[0]?.init.credentials).toBe('omit')
  })

  it('sends Supabase bearer auth on quant deepscan requests', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    const { result } = renderHook(() => useApi())

    await result.current.deepScan()

    expect(calls[0]?.url).toBe('https://railway.test/quant/deepscan')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(calls[0]?.init.credentials).toBe('omit')
  })
})
