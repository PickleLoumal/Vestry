import { beforeEach, describe, expect, it, vi } from 'vitest'

const posthogMock = vi.hoisted(() => ({
  capture: vi.fn(),
  init: vi.fn(),
  opt_in_capturing: vi.fn(),
  opt_out_capturing: vi.fn(),
  register: vi.fn(),
  reset: vi.fn(),
}))

const sentryMock = vi.hoisted(() => ({
  captureException: vi.fn(() => 'event-id'),
  init: vi.fn(),
  lastEventId: vi.fn(() => 'event-id'),
  setTags: vi.fn(),
  setUser: vi.fn(),
}))

vi.mock('posthog-js/dist/module.no-external', () => ({ default: posthogMock }))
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
    vi.stubEnv('VITE_POSTHOG_KEY', 'phc_test')
    vi.stubEnv('VITE_POSTHOG_HOST', 'https://eu.i.posthog.com')
    vi.stubEnv('VITE_SENTRY_DSN', 'https://public@example.ingest.sentry.io/1')
    Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: undefined })
  })

  it('does not initialize telemetry vendors before the privacy notice is accepted', async () => {
    const telemetry = await import('./telemetry')

    await telemetry.initializeTelemetry()

    expect(posthogMock.init).not.toHaveBeenCalled()
    expect(sentryMock.init).not.toHaveBeenCalled()
  })

  it('persists consent to Electron before enabling telemetry vendors', async () => {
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
      crashReports: true,
      consentGranted: true,
    })
    expect(localStorage.getItem('vestry_privacy_notice_v1')).toBe('accepted')
    expect(posthogMock.init).toHaveBeenCalledOnce()
    expect(sentryMock.init).toHaveBeenCalledOnce()
  })

  it('reconciles an accepted renderer choice with a fresh Electron profile', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: false,
        crashReports: true,
        includeDiagnosticsByDefault: false,
      })
    )
    const setDesktopPreferences = vi.fn(async () => undefined)
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: {
        getTelemetryPreferences: vi.fn(async () => ({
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

    expect(setDesktopPreferences).toHaveBeenCalledWith({
      crashReports: true,
      consentGranted: true,
    })
    expect(sentryMock.init).toHaveBeenCalledOnce()
  })

  it('rotates the pseudonymous installation id in PostHog and Sentry', async () => {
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

    const nextId = telemetry.resetInstallationId()

    expect(posthogMock.reset).toHaveBeenCalledOnce()
    expect(posthogMock.register).toHaveBeenLastCalledWith(
      expect.objectContaining({ installation_id: nextId })
    )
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
        fingerprint: ['Private account'],
        threads: { values: [{ name: 'Alice private thread' }] },
        contexts: {
          os: { name: 'macOS' },
          custom: { accountName: 'Private account' },
          trace: { trace_id: 'private-trace' },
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
                    abs_path: '/Users/alex/Vestry/dist/app.js',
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
            value: 'Application error',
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
    expect(scrubbed).not.toHaveProperty('fingerprint')
    expect(scrubbed).not.toHaveProperty('threads')
    expect(hint.attachments).toEqual([])
    expect(JSON.stringify(scrubbed)).not.toContain('/Users/alex')
    expect(JSON.stringify(scrubbed)).not.toContain('Private account')
  })

  it('initializes privacy-first PostHog and Sentry settings', async () => {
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

    expect(posthogMock.init).toHaveBeenCalledWith(
      'phc_test',
      expect.objectContaining({
        autocapture: false,
        capture_exceptions: false,
        capture_pageview: false,
        capture_pageleave: false,
        disable_session_recording: true,
        disable_surveys: true,
        advanced_disable_feature_flags: true,
        person_profiles: 'never',
      })
    )
    const posthogOptions = posthogMock.init.mock.calls[0]?.[1] as {
      before_send: (event: {
        event: string
        properties: Record<string, unknown>
      }) => { event: string; properties: Record<string, unknown> } | null
    }
    expect(
      posthogOptions.before_send({
        event: '$pageview',
        properties: { $current_url: 'https://example.com/private' },
      })
    ).toBeNull()
    const productEvent = posthogOptions.before_send({
      event: 'feedback_opened',
      properties: {
        token: 'phc_test',
        distinct_id: 'install-id',
        installation_id: 'install-id',
        feature_area: 'settings',
        input_tokens: 12_345,
        cached_input_tokens: 10_000,
        output_tokens: 678,
        reasoning_tokens: 90,
        provider_model: 'glm-5.2',
        $current_url: 'https://example.com/private-session',
        prompt: 'private prompt',
      },
    })
    expect(productEvent?.properties).toEqual({
      token: 'phc_test',
      distinct_id: 'install-id',
      installation_id: 'install-id',
      feature_area: 'settings',
      input_tokens: 12_345,
      cached_input_tokens: 10_000,
      output_tokens: 678,
      reasoning_tokens: 90,
      provider_model: 'glm-5.2',
    })
    expect(sentryMock.init).toHaveBeenCalledWith(
      expect.objectContaining({
        enableLogs: false,
        profilesSampleRate: 0,
        replaysOnErrorSampleRate: 0,
        replaysSessionSampleRate: 0,
        sendClientReports: false,
        sendDefaultPii: false,
        tracesSampleRate: 0,
      })
    )

    const options = sentryMock.init.mock.calls[0]?.[0] as {
      beforeSend: (event: Record<string, unknown>) => Record<string, unknown> | null
    }
    const scrubbed = options.beforeSend({
      user: { id: 'install-id', email: 'private@example.com' },
      request: {
        url: 'http://127.0.0.1:8642/agents/sessions/Alice-private-session?token=secret',
        data: { prompt: 'private prompt' },
      },
      breadcrumbs: [{ category: 'console', message: 'account balance 1000' }],
    })

    expect(scrubbed).toEqual(
      expect.objectContaining({
        user: { id: 'install-id' },
        request: { url: 'http://127.0.0.1:8642/agents/sessions/:id' },
        breadcrumbs: [expect.objectContaining({ category: 'console' })],
      })
    )
    expect(scrubbed?.breadcrumbs?.[0]).not.toHaveProperty('message')
  })

  it('stops product capture when the user opts out', async () => {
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
    posthogMock.capture.mockClear()

    telemetry.captureTelemetryEvent('feedback_opened', { feature_area: 'settings' })

    expect(posthogMock.opt_out_capturing).toHaveBeenCalled()
    expect(posthogMock.capture).not.toHaveBeenCalled()
    expect(telemetry.captureTelemetryError(new Error('private'), 'test')).toBeNull()
  })
})
