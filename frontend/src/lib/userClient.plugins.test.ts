import { captureTelemetryError } from '@/lib/telemetry'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { userClient } from './userClient'

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: async () => null,
  getSupabaseAccessContext: async () => null,
  getSupabaseStoredUserId: () => null,
}))
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: vi.fn() }))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('plugin configuration transport', () => {
  it('sends ZIP bytes without JSON serialization', async () => {
    const fetch = vi.fn(async () => new Response('{}', { status: 201 }))
    vi.stubGlobal('fetch', fetch)
    const body = new Blob(['synthetic-archive'], { type: 'application/zip' })
    await userClient.post('/plugins/packages', body, {
      headers: { 'Content-Type': 'application/zip' },
    })
    expect(fetch.mock.calls[0]?.[1].body).toBe(body)
  })

  it('never attaches arbitrary manifest environment values to failure telemetry', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{"detail":"invalid_plugin_request"}', { status: 422 }))
    )
    await expect(
      userClient.post('/plugins/installations', {
        manifest: { connectors: [{ env: { CUSTOM_VALUE: 'SECRET_CANARY' } }] },
      })
    ).rejects.toThrow()
    const call = vi.mocked(captureTelemetryError).mock.calls[0]
    expect(call?.[2].request_body).toEqual({ redacted: 'plugin_configuration' })
    expect(call?.[3]).toEqual([])
    expect(JSON.stringify(call)).not.toContain('SECRET_CANARY')
  })
})
