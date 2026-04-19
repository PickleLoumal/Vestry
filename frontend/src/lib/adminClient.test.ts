import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  AdminApiError,
  __ADMIN_UNAUTHORIZED_EVENT,
  adminClient,
  adminFetch,
  onAdminUnauthorized,
} from './adminClient'

const ORIGINAL_FETCH = globalThis.fetch

interface FetchCallSpy {
  url: string
  init: RequestInit
}

function makeJsonResponse(
  status: number,
  body: unknown,
  headers: Record<string, string> = {}
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json', ...headers },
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

describe('adminClient', () => {
  beforeEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('always sends credentials: include', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    await adminClient.get('/admin/auth/me')
    expect(calls[0]?.init.credentials).toBe('include')
  })

  it('does NOT add X-Vestry-Admin header to GET requests', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    await adminClient.get('/admin/memory/users')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.has('X-Vestry-Admin')).toBe(false)
  })

  it('adds X-Vestry-Admin: 1 to POST/PATCH/DELETE requests', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, {}))
    await adminClient.post('/admin/memory/curated', { foo: 'bar' })
    await adminClient.patch('/admin/memory/curated/abc', { new_title: 'x', new_body: 'y' })
    await adminClient.delete('/admin/memory/curated/abc')
    for (const call of calls) {
      const headers = new Headers(call.init.headers)
      expect(headers.get('X-Vestry-Admin')).toBe('1')
    }
  })

  it('JSON-encodes the request body and sets content-type', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, {}))
    await adminClient.post('/admin/memory/curated', { title: 'hello' })
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(calls[0]?.init.body).toBe(JSON.stringify({ title: 'hello' }))
  })

  it('throws AdminApiError with parsed detail on non-2xx', async () => {
    captureFetch(async () =>
      makeJsonResponse(409, { detail: 'user_profile delete requires force=true' })
    )
    let thrown: AdminApiError | null = null
    try {
      await adminClient.delete('/admin/memory/curated/abc')
    } catch (err) {
      thrown = err as AdminApiError
    }
    expect(thrown).toBeInstanceOf(AdminApiError)
    expect(thrown?.status).toBe(409)
    expect(thrown?.message).toBe('user_profile delete requires force=true')
  })

  it('returns undefined on 204 No Content', async () => {
    captureFetch(async () => new Response(null, { status: 204 }))
    const result = await adminClient.post('/admin/auth/logout')
    expect(result).toBeUndefined()
  })

  it('dispatches admin:unauthorized on 401 by default', async () => {
    captureFetch(async () => makeJsonResponse(401, { detail: 'not authenticated' }))
    const handler = vi.fn()
    const off = onAdminUnauthorized(handler)
    await expect(adminClient.get('/admin/memory/users')).rejects.toBeInstanceOf(AdminApiError)
    expect(handler).toHaveBeenCalledTimes(1)
    expect(handler.mock.calls[0]?.[0]).toMatchObject({ reason: 'expired' })
    off()
  })

  it('does NOT dispatch admin:unauthorized when silentOn401 is set', async () => {
    captureFetch(async () => makeJsonResponse(401, { detail: 'not authenticated' }))
    const handler = vi.fn()
    const off = onAdminUnauthorized(handler)
    await expect(
      adminFetch('/admin/auth/me', { method: 'GET', silentOn401: true })
    ).rejects.toBeInstanceOf(AdminApiError)
    expect(handler).not.toHaveBeenCalled()
    off()
  })

  it('exposes the event name constant for cross-module subscribers', () => {
    expect(__ADMIN_UNAUTHORIZED_EVENT).toBe('admin:unauthorized')
  })
})
