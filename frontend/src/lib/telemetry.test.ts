import { beforeEach, describe, expect, it, vi } from 'vitest'

const sentryMock = vi.hoisted(() => ({
  captureException: vi.fn(() => 'event-id'),
  init: vi.fn(),
  lastEventId: vi.fn(() => 'event-id'),
  metrics: {
    count: vi.fn(),
    distribution: vi.fn(),
  },
  setTags: vi.fn(),
  setUser: vi.fn(),
}))

vi.mock('@sentry/react', () => sentryMock)

describe('desktop telemetry', () => {
  beforeEach(() => {
    const values = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      clear: () => values.clear(),
      getItem: (key: string) => values.get(key) ?? null,
      removeItem: (key: string) => values.delete(key),
      setItem: (key: string, value: string) => values.set(key, value),
    })
    vi.clearAllMocks()
    vi.resetModules()
    vi.stubEnv('VITE_SENTRY_DSN', 'https://public@example.ingest.sentry.io/1')
    Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: undefined })
  })

  it('does not initialize Sentry before the privacy notice is accepted', async () => {
    const telemetry = await import('./telemetry')

    await telemetry.initializeTelemetry()

    expect(sentryMock.init).not.toHaveBeenCalled()
  })

  it('persists both consent purposes to Electron before initializing Sentry', async () => {
    const setDesktopPreferences = vi.fn(async () => undefined)
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: { setTelemetryPreferences: setDesktopPreferences },
    })
    const telemetry = await import('./telemetry')

    await telemetry.setTelemetryPreferences({
      productAnalytics: true,
      crashReports: true,
      includeDiagnosticsByDefault: false,
    })

    expect(setDesktopPreferences).toHaveBeenCalledWith({
      productAnalytics: true,
      crashReports: true,
      consentGranted: true,
    })
    expect(localStorage.getItem('vestry_privacy_notice_v1')).toBe('accepted')
    expect(sentryMock.init).toHaveBeenCalledOnce()
  })

  it('does not migrate cached renderer consent into a fresh Electron profile', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: true,
        includeDiagnosticsByDefault: false,
      })
    )
    const setDesktopPreferences = vi.fn(async () => undefined)
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: {
        getTelemetryPreferences: vi.fn(async () => ({
          productAnalytics: false,
          crashReports: false,
          consentGranted: false,
        })),
        setTelemetryPreferences: setDesktopPreferences,
        getAppInfo: vi.fn(async () => ({
          version: '0.1.0',
          platform: 'darwin',
          architecture: 'arm64',
          packaged: true,
        })),
      },
    })
    const telemetry = await import('./telemetry')

    await telemetry.initializeTelemetry()

    expect(setDesktopPreferences).not.toHaveBeenCalled()
    expect(sentryMock.init).not.toHaveBeenCalled()
    expect(telemetry.hasTelemetryConsent()).toBe(false)
  })

  it('does not fall back to cached consent when Electron IPC fails', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({ productAnalytics: true, crashReports: true })
    )
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: {
        getTelemetryPreferences: vi.fn(async () => {
          throw new Error('IPC unavailable')
        }),
      },
    })
    const telemetry = await import('./telemetry')
    await telemetry.initializeTelemetry()
    expect(sentryMock.init).not.toHaveBeenCalled()
    expect(telemetry.captureTelemetryError(new Error('private'), 'test')).toBeNull()
  })

  it('passes live API errors to the shared diagnostics boundary', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem('vestry_telemetry_preferences_v1', JSON.stringify({ crashReports: true }))
    const telemetry = await import('./telemetry')
    await telemetry.initializeTelemetry()
    const options = sentryMock.init.mock.calls[0][0] as {
      beforeSend: (
        event: Record<string, unknown>,
        hint: Record<string, unknown>
      ) => Record<string, unknown>
    }
    const originalException = Object.assign(new Error('private account'), {
      name: 'ApiError',
      status: 429,
      body: 'private account',
    })
    const result = options.beforeSend(
      { exception: { values: [{ type: 'ApiError', value: originalException.message }] } },
      { originalException }
    )
    expect(result).toMatchObject({
      tags: { http_status: 429 },
      exception: { values: [{ value: 'HTTP 429 (rate_limited)' }] },
    })
    expect(JSON.stringify(result)).not.toContain('private account')
  })

  it('rotates the pseudonymous installation id in Sentry', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: false,
        includeDiagnosticsByDefault: false,
      })
    )
    const telemetry = await import('./telemetry')
    await telemetry.initializeTelemetry()

    const nextId = telemetry.resetInstallationId()

    expect(sentryMock.setUser).toHaveBeenLastCalledWith({ id: nextId })
  })

  it('removes local paths and free-form values from renderer crash events', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: false,
        crashReports: true,
        includeDiagnosticsByDefault: false,
      })
    )
    const telemetry = await import('./telemetry')
    await telemetry.initializeTelemetry()
    const options = sentryMock.init.mock.calls[0]?.[0] as {
      beforeSend: (
        event: Record<string, unknown>,
        hint: { attachments?: unknown[] }
      ) => Record<string, unknown> | null
    }
    const hint = { attachments: [{ filename: 'private.csv', data: 'account data' }] }

    const scrubbed = options.beforeSend(
      {
        message: 'Balance import failed for Alex at /Users/alex/private.csv',
        extra: { prompt: 'private prompt' },
        contexts: {
          os: { name: 'macOS' },
          custom: { accountName: 'Private account' },
        },
        exception: {
          values: [
            {
              type: 'Error',
              value: 'Could not open /Users/alex/private.csv',
              stacktrace: {
                frames: [
                  {
                    filename: 'file:///Users/alex/Vestry/dist/app.js',
                    function: 'loadPrivateFile',
                    lineno: 42,
                    vars: { accountName: 'Private account' },
                  },
                ],
              },
            },
          ],
        },
      },
      hint
    )

    expect(scrubbed).toMatchObject({
      message: 'Application error',
      contexts: { os: { name: 'macOS' } },
      exception: {
        values: [
          {
            type: 'Error',
            value: 'Error in loadPrivateFile',
            stacktrace: {
              frames: [
                {
                  filename: 'app:///app.js',
                  function: 'loadPrivateFile',
                  lineno: 42,
                },
              ],
            },
          },
        ],
      },
    })
    expect(scrubbed).not.toHaveProperty('extra')
    expect(hint.attachments).toEqual([])
    expect(JSON.stringify(scrubbed)).not.toContain('/Users/alex')
    expect(JSON.stringify(scrubbed)).not.toContain('Private account')
  })

  it('sends allowlisted product and AI aggregates through Sentry Metrics', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: false,
        includeDiagnosticsByDefault: false,
      })
    )
    const telemetry = await import('./telemetry')
    await telemetry.initializeTelemetry()

    telemetry.captureTelemetryEvent('chat_run_completed', {
      result: 'completed',
      input_tokens: 12_345,
      cached_input_tokens: 10_000,
      output_tokens: 678,
      reasoning_tokens: 90,
    })

    expect(sentryMock.metrics.count).toHaveBeenCalledWith(
      'vestry.product.event',
      1,
      expect.objectContaining({
        attributes: expect.objectContaining({
          event_name: 'chat_run_completed',
          result: 'completed',
        }),
      })
    )
    const eventAttributes = sentryMock.metrics.count.mock.calls.at(-1)?.[2]?.attributes
    expect(eventAttributes).not.toHaveProperty('input_tokens')
    expect(eventAttributes).not.toHaveProperty('provider_model')
    expect(eventAttributes).not.toHaveProperty('prompt')
    expect(sentryMock.metrics.distribution).toHaveBeenCalledWith(
      'vestry.ai.run.input_tokens',
      12_345,
      expect.objectContaining({ unit: 'none' })
    )
  })

  it('stops all Sentry signals when the user opts out', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: true,
        includeDiagnosticsByDefault: false,
      })
    )
    const telemetry = await import('./telemetry')
    await telemetry.initializeTelemetry()
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: false,
      includeDiagnosticsByDefault: false,
    })
    sentryMock.metrics.count.mockClear()

    telemetry.captureTelemetryEvent('feedback_opened', { feature_area: 'settings' })

    expect(sentryMock.metrics.count).not.toHaveBeenCalled()
    expect(telemetry.captureTelemetryError(new Error('private'), 'test')).toBeNull()
  })
})
