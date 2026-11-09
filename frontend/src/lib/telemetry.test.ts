import { beforeEach, describe, expect, it, vi } from 'vitest'

const scopeMock = vi.hoisted(() => ({ clearBreadcrumbs: vi.fn(), setLastEventId: vi.fn() }))

const sentryMock = vi.hoisted(() => ({
  captureException: vi.fn(() => 'event-id'),
  getClient: vi.fn(),
  logger: { info: vi.fn(), error: vi.fn() },
  addBreadcrumb: vi.fn(),
  getIsolationScope: vi.fn(() => scopeMock),
  init: vi.fn(),
  makeBrowserOfflineTransport: vi.fn(() => () => ({})),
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

  it('uses the native origin lock for concurrent reporting and persists a single first sample', async () => {
    let tail = Promise.resolve<unknown>(undefined)
    const request = vi.fn((_name: string, action: () => unknown) => {
      const result = tail.then(action)
      tail = result
      return result
    })
    Object.defineProperty(navigator, 'locks', { configurable: true, value: { request } })
    try {
      const telemetry = await import('./telemetry')
      await telemetry.setTelemetryPreferences({ productAnalytics: false, crashReports: true, includeDiagnosticsByDefault: false })
      const options = sentryMock.init.mock.calls[0][0] as { beforeSend: (event: unknown, hint: unknown) => unknown }
      const results = await Promise.all(Array.from({ length: 100 }, (_, index) =>
        options.beforeSend({ message: 'shared fault', event_id: `event-${index}` }, {})))
      expect(results.filter(Boolean)).toHaveLength(1)
      expect(request).toHaveBeenCalledTimes(100)
      expect(localStorage.getItem('vestry_sentry_reported_v1')).toContain('event-0')
      expect(localStorage.getItem('vestry_sentry_reported_v1')).not.toContain('shared fault')
    } finally {
      Object.defineProperty(navigator, 'locks', { configurable: true, value: undefined })
    }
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
    const options = (
      sentryMock.init.mock.calls[0] as unknown as [
        {
          sampleRate: number
          integrations: (items: { name: string }[]) => { name: string }[]
        },
      ]
    )[0]
    expect(options.sampleRate).toBe(1)
    expect(
      options.integrations([
        { name: 'Dedupe' },
        { name: 'BrowserSession' },
        { name: 'EventFilters' },
        { name: 'InboundFilters' },
        { name: 'GlobalHandlers' },
      ])
    ).toEqual([{ name: 'GlobalHandlers' }])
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
    const result = await options.beforeSend(
      { exception: { values: [{ type: 'ApiError', value: originalException.message }] } },
      { originalException }
    )
    expect(result).toMatchObject({
      tags: { http_status: 429 },
      exception: { values: [{ value: 'private account' }] },
    })
    expect(result).toHaveProperty('contexts.exception_details')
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

  it('records operation breadcrumbs even when analytics is disabled', async () => {
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: true,
      includeDiagnosticsByDefault: false,
    })
    telemetry.captureTelemetryEvent('chat_run_failed', { run_id: 'run-123', stage: 'verification' })
    expect(sentryMock.addBreadcrumb).toHaveBeenLastCalledWith(
      expect.objectContaining({
        message: 'chat_run_failed',
        data: { run_id: 'run-123', stage: 'verification' },
      })
    )
    expect(sentryMock.metrics.count).not.toHaveBeenCalled()
  })

  it('retains the authenticated user across installation reset and clears on logout', async () => {
    const forward = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: {
        setTelemetryUser: forward,
        setTelemetryPreferences: vi.fn().mockResolvedValue(undefined),
      },
    })
    const telemetry = await import('./telemetry')
    telemetry.setTelemetryUser({ id: 'user-a', username: 'alice', name: 'Alice Chen' })
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: true,
      includeDiagnosticsByDefault: false,
    })
    expect(sentryMock.setUser).toHaveBeenLastCalledWith({
      id: 'user-a',
      username: 'alice',
      name: 'Alice Chen',
    })
    telemetry.captureTelemetryEvent('chat_run_started')
    telemetry.resetInstallationId()
    expect(sentryMock.setUser).toHaveBeenLastCalledWith({
      id: 'user-a',
      username: 'alice',
      name: 'Alice Chen',
    })
    expect(forward).toHaveBeenLastCalledWith({
      id: 'user-a',
      username: 'alice',
      name: 'Alice Chen',
    })
    telemetry.setTelemetryUser({ id: 'user-a', username: 'alice-renamed' })
    expect(sentryMock.setUser).toHaveBeenLastCalledWith({ id: 'user-a', username: 'alice-renamed' })
    telemetry.setTelemetryUser({ id: 'user-b', username: 'Bob' })
    expect(sentryMock.setUser).toHaveBeenLastCalledWith({ id: 'user-b', username: 'Bob' })
    expect(telemetry.getRecentTelemetryEvents()).toEqual([])
    expect(scopeMock.clearBreadcrumbs).toHaveBeenCalled()
    expect(scopeMock.setLastEventId).toHaveBeenLastCalledWith(undefined)
    telemetry.setTelemetryUser(null)
    expect(forward).toHaveBeenLastCalledWith(null)
    expect(sentryMock.setUser).toHaveBeenLastCalledWith({ id: telemetry.getInstallationId() })
  })

  it('passes component and request context to the SDK', async () => {
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: true,
      includeDiagnosticsByDefault: false,
    })
    const error = new Error('Cannot render proposal')
    telemetry.captureTelemetryError(error, 'renderer_tree_failed', {
      componentStack: 'ProposalReviewCard',
      request_id: 'request-123',
    })
    expect(sentryMock.captureException).toHaveBeenLastCalledWith(error, {
      captureContext: {
        tags: { error_code: 'renderer_tree_failed', request_id: 'request-123' },
        contexts: {
          operation: { componentStack: 'ProposalReviewCard', request_id: 'request-123' },
        },
      },
    })
    expect(sentryMock.captureException).toHaveBeenCalledTimes(1)
    expect(sentryMock.logger.error).not.toHaveBeenCalled()
  })

  it('makes API endpoint and backend state searchable without dropping diagnostic context', async () => {
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: true,
      includeDiagnosticsByDefault: false,
    })
    const error = new TypeError('Failed to fetch')
    const context = {
      request_id: 'renderer-18-request',
      endpoint: '/provider-credentials',
      method: 'GET',
      stage: 'transport',
      backend_state: 'failed',
      backend: { state: 'failed', pid: 123, lastError: 'sidecar exited' },
    }
    telemetry.captureTelemetryError(error, 'api_request_failed', context)
    expect(sentryMock.captureException).toHaveBeenLastCalledWith(error, {
      captureContext: {
        tags: {
          error_code: 'api_request_failed',
          request_id: context.request_id,
          endpoint: context.endpoint,
          method: context.method,
          stage: context.stage,
          backend_state: context.backend_state,
        },
        contexts: { operation: context },
      },
    })
  })

  it('preserves structured logs and drops them after diagnostic consent is revoked', async () => {
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: true,
      includeDiagnosticsByDefault: false,
    })
    const options = sentryMock.init.mock.calls[0][0] as { beforeSendLog: (log: unknown) => unknown }
    const log = {
      message: 'failed api_key=SECRET',
      attributes: { call_id: 'call-1', api_key: 'SECRET', prompt: 'PRIVATE_PROMPT' },
    }
    expect(options.beforeSendLog(log)).toEqual({
      message: 'failed api_key=SECRET',
      attributes: { call_id: 'call-1', api_key: 'SECRET', prompt: 'PRIVATE_PROMPT' },
    })
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: false,
      includeDiagnosticsByDefault: false,
    })
    expect(options.beforeSendLog(log)).toBeNull()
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
    const options = sentryMock.init.mock.calls[0][0] as {
      beforeSend: (event: object, hint: object) => unknown
    }
    expect(options.beforeSend({ message: 'private' }, {})).toBeNull()
  })
})
