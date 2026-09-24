import { afterEach, expect, it, vi } from 'vitest'
import { getFinancialMissionBySession } from './api'

const telemetry = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: telemetry }))
vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: vi.fn(async () => 'test-token') }))

afterEach(() => vi.unstubAllGlobals())

it('returns an empty mission without reporting a request error', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('null', { status: 200 }))
  )
  expect(await getFinancialMissionBySession('ordinary-chat')).toBeNull()
  expect(telemetry).not.toHaveBeenCalled()
})

it.each([404, 503])('does not swallow a real HTTP %s failure', async (status) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify({ detail: 'unavailable' }), { status }))
  )
  await expect(getFinancialMissionBySession('ordinary-chat')).rejects.toMatchObject({ status })
  expect(telemetry).toHaveBeenCalledOnce()
})
