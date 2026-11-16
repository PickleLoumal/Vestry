import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { planUsageQueryOptions } from './usePlanUsage'

const telemetry = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: telemetry }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'owner' } }) }))
vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: async () => null }))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => 'http://localhost',
  isLocalAppMode: () => true,
}))
vi.mock('@/shared/api', async () => import('@/shared/api/fetcher'))

const clients: QueryClient[] = []
function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  clients.push(client)
  return client
}
const options = (month = '2026-11') =>
  planUsageQueryOptions('owner', month, '2026-11-09', 'Asia/Hong_Kong')

afterEach(() => {
  for (const client of clients.splice(0)) client.clear()
  vi.unstubAllGlobals()
})

describe('plan usage request lifecycle', () => {
  it.each(['unmount', 'month change'])('aborts an obsolete request on %s', async (action) => {
    const signals: AbortSignal[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn((_url, init: RequestInit) => {
        const signal = init.signal as AbortSignal
        signals.push(signal)
        return new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () => reject(signal.reason), { once: true })
        })
      })
    )
    const client = setup()
    const observer = new QueryObserver(client, options())
    const unsubscribe = observer.subscribe(() => {})
    try {
      await vi.waitFor(() => expect(signals).toHaveLength(1))
      if (action === 'month change') observer.setOptions(options('2026-10'))
      else unsubscribe()
      expect(signals[0]?.aborted).toBe(true)
      await vi.waitFor(() =>
        expect(client.getQueryState(options().queryKey)?.fetchStatus).toBe('idle')
      )
      expect(client.getQueryData(options().queryKey)).toBeUndefined()
      expect(telemetry).not.toHaveBeenCalled()
    } finally {
      unsubscribe()
    }
  })

  it('preserves and reports a real 503, then recovers on retry', async () => {
    const body = { detail: 'Backend is unavailable' }
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify(body), { status: 503 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ total_tokens: 42 }), { status: 200 }))
    )
    const client = setup()
    await expect(client.fetchQuery(options())).rejects.toMatchObject({ status: 503, body })
    expect(client.getQueryData(options().queryKey)).toBeUndefined()
    expect(telemetry).toHaveBeenCalledWith(
      expect.objectContaining({ status: 503 }),
      'api_request_failed',
      expect.objectContaining({ endpoint: '/ai/usage', http_status: 503, response_body: body }),
      expect.any(Array)
    )
    await expect(client.fetchQuery(options())).resolves.toEqual({
      month: '2026-11',
      response: { total_tokens: 42 },
    })
  })
})
