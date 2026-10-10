import { BrowserClient, defaultStackParser } from '@sentry/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const state = vi.hoisted(() => ({ client: undefined as unknown }))
vi.mock('@sentry/react', async (original) => ({
  ...(await original<typeof import('@sentry/react')>()),
  init: vi.fn(),
  getClient: () => state.client,
}))

const id = '00000000000040008000000000000002'
const reference = {
  id,
  ownerId: 'user-a',
  category: 'bug',
  source: 'settings',
  reasons: [],
}
let client: BrowserClient
let status: number | undefined
let pending: Promise<{ statusCode?: number }> | undefined
let envelopes: unknown[]

beforeEach(() => {
  vi.resetModules()
  localStorage.clear()
  vi.stubEnv('VITE_SENTRY_DSN', 'https://public@example.com/1')
  Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: undefined })
  status = 200
  pending = undefined
  envelopes = []
  client = new BrowserClient({
    dsn: 'https://public@example.com/1',
    stackParser: defaultStackParser,
    integrations: [],
    sendClientReports: false,
    transport: () => ({
      send: async (envelope) => {
        envelopes.push(envelope)
        return pending ?? { statusCode: status }
      },
      flush: async () => true,
    }),
  })
  state.client = client
})
afterEach(async () => {
  vi.useRealTimers()
  await client.close()
})

describe('manual feedback through the real Sentry transport', () => {
  it('sends when automatic telemetry is disabled and excludes ambient diagnostics', async () => {
    const telemetry = await import('./telemetry')
    telemetry.setTelemetryUser({ id: 'user-a', username: 'alice', name: 'Alice' })
    expect(telemetry.getTelemetryPreferences().crashReports).toBe(false)
    expect(
      await telemetry.sendTelemetryFeedback({
        message: 'Please fix this',
        ...reference,
        context: { session_id: 'not-opted-in' },
      })
    ).toBe(id.replaceAll('-', ''))
    const [header, items] = envelopes[0] as [
      Record<string, unknown>,
      [Record<string, unknown>, Record<string, unknown>][],
    ]
    expect(header.event_id).toBe(id.replaceAll('-', ''))
    expect(items).toHaveLength(1)
    expect(items[0][0]).toEqual({ type: 'feedback' })
    expect(items[0][1]).toMatchObject({
      user: { id: 'user-a', username: 'alice', name: 'Alice' },
      contexts: { feedback: { message: 'Please fix this', name: 'Alice' } },
    })
    expect(JSON.stringify(envelopes)).not.toContain('not-opted-in')
    expect(items[0][1]).not.toHaveProperty('breadcrumbs')
    expect(items[0][1]).not.toHaveProperty('request')
    expect(items[0][1]).not.toHaveProperty('contexts.feedback.associated_event_id', id)
    expect(telemetry.getTelemetryPreferences().crashReports).toBe(false)
  })

  it('includes opted-in references without borrowing another account name', async () => {
    const telemetry = await import('./telemetry')
    telemetry.setTelemetryUser({ id: 'user-b', username: 'bob', name: 'Bob' })
    await telemetry.sendTelemetryFeedback({
      message: 'Queued by A',
      ...reference,
      context: { session_id: 'session-a', call_id: 'call-a', tool_name: 'analysis_exec' },
      diagnostics: { schema_version: 1, sidecar_state: 'ready', sentry_event_id: id },
    })
    const [, items] = envelopes[0] as [unknown, [unknown, Record<string, unknown>][]]
    expect(items[0][1]).toMatchObject({
      user: { id: 'user-a' },
      tags: { session_id: 'session-a', call_id: 'call-a', tool_name: 'analysis_exec' },
      contexts: {
        diagnostics: { sidecar_state: 'ready' },
        feedback: { associated_event_id: id },
      },
    })
    expect(JSON.stringify(envelopes)).not.toContain('Bob')
    expect(items[0][1]).not.toHaveProperty('contexts.diagnostics.sentry_event_id')
  })

  it.each([undefined, 400, 403, 429, 500])(
    'does not report success for response %s',
    async (code) => {
      status = code
      const telemetry = await import('./telemetry')
      await expect(
        telemetry.sendTelemetryFeedback({ ...reference, message: 'Failure' })
      ).rejects.toBeInstanceOf(telemetry.FeedbackDeliveryError)
    }
  )

  it('waits for the transport receipt instead of treating an event ID as success', async () => {
    let acknowledge!: (response: { statusCode: number }) => void
    pending = new Promise((resolve) => {
      acknowledge = resolve
    })
    const telemetry = await import('./telemetry')
    const done = vi.fn()
    const sent = telemetry.sendTelemetryFeedback({ ...reference, message: 'Pending' }).then(done)
    await Promise.resolve()
    expect(done).not.toHaveBeenCalled()
    acknowledge({ statusCode: 200 })
    await sent
    expect(done).toHaveBeenCalledWith(id.replaceAll('-', ''))
  })

  it('turns a stalled delivery into a retryable timeout', async () => {
    vi.useFakeTimers()
    pending = new Promise(() => {})
    const telemetry = await import('./telemetry')
    const result = telemetry
      .sendTelemetryFeedback({ ...reference, message: 'Pending' })
      .catch((error) => error)
    await vi.advanceTimersByTimeAsync(15_000)
    expect(await result).toMatchObject({ name: 'FeedbackDeliveryError', retryable: true })
  })
})
