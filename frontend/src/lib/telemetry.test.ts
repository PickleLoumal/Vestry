import { beforeEach, describe, expect, it, vi } from 'vitest'

const scopeMock = vi.hoisted(() => ({ clearBreadcrumbs: vi.fn() }))

const sentryMock = vi.hoisted(() => ({
  captureException: vi.fn(() => 'event-id'),
  getClient: vi.fn(),
  logger: { info: vi.fn(), error: vi.fn() },
  addBreadcrumb: vi.fn(),
  getIsolationScope: vi.fn(() => scopeMock),
  init: vi.fn(),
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
      await telemetry.setTelemetryPreferences({ productAnalytics: false, crashReports: true })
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
    ).toEqual([{ name: 'EventFilters' }, { name: 'InboundFilters' }, { name: 'GlobalHandlers' }])
  })

  it('does not migrate cached renderer consent into a fresh Electron profile', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: true,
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
      exception: { values: [{ value: 'rate_limited' }] },
    })
    expect(JSON.stringify(result)).not.toContain('private account')
  })

  it('ignores the exact expected rejection when it reaches the global SDK handler', async () => {
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({ crashReports: true, productAnalytics: false })
    const { setApiFailureReporting } = await import('./apiFailureReporting')
    const { beforeSend } = sentryMock.init.mock.calls[0][0] as {
      beforeSend: (event: object, hint: object) => unknown
    }
    const expected = new Error('Backend is unavailable')
    setApiFailureReporting(expected, 'expected')
    const event = { exception: { values: [{ type: 'Error', value: expected.message }] } }
    expect(await beforeSend(event, { originalException: expected })).toBeNull()
    expect(await beforeSend(event, { originalException: new Error(expected.message) })).toBeTruthy()
  })

  it('links feedback to the acknowledged SDK envelope after 99 drops and a failed delivery', async () => {
    const { BrowserClient, Scope, defaultStackParser } = await vi.importActual<typeof import('@sentry/react')>('@sentry/react')
    const delivered: string[] = []
    let statusCode = 200
    const client = new BrowserClient({
      dsn: 'https://public@example.com/1',
      integrations: [],
      stackParser: defaultStackParser,
      sendClientReports: false,
      beforeSend: (event, hint) => sentryMock.init.mock.calls[0][0].beforeSend(event, hint),
      transport: () => ({
        send: async envelope => {
          if (statusCode === 200) delivered.push(envelope[0].event_id!)
          return { statusCode }
        },
        flush: async () => true,
      }),
    })
    client.init()
    sentryMock.getClient.mockReturnValueOnce(client)
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({ crashReports: true, productAnalytics: false })
    const scope = new Scope()
    scope.setClient(client)
    scope.setUser({ id: telemetry.getInstallationId() })
    for (let index = 0; index < 100; index++) {
      scope.captureEvent({ event_id: String(index + 1).padStart(32, '0'), message: 'same failure' })
    }
    await client.flush()
    expect(delivered).toEqual([String(1).padStart(32, '0')])
    expect(telemetry.getLastSentryEventId()).toBe(delivered[0])
    statusCode = 429
    scope.captureEvent({ message: 'independent failure' })
    await client.flush()
    expect(telemetry.getLastSentryEventId()).toBe(delivered[0])
    await client.close()
  })

  it('invalidates in-flight feedback links across identity, installation ID and consent changes', async () => {
    const on = vi.fn()
    sentryMock.getClient.mockReturnValueOnce({ on })
    const telemetry = await import('./telemetry')
    const enabled = { crashReports: true, productAnalytics: false }
    await telemetry.setTelemetryPreferences(enabled)
    const { beforeSend } = sentryMock.init.mock.calls[0][0]
    const [, preprocess] = on.mock.calls.find(([name]) => name === 'preprocessEvent')!
    const [, afterSend] = on.mock.calls.find(([name]) => name === 'afterSendEvent')!
    const prepare = (id: string, owner: string, type?: string) => {
      const event = { event_id: id, message: id, user: { id: owner }, type }
      const hint = {}
      preprocess(event, hint)
      return beforeSend(event, hint)
    }
    const success = (event: object) => afterSend(event, { statusCode: 202 })
    const alice = { id: 'user-a', username: 'Alice' }
    telemetry.setTelemetryUser(alice)
    const pending = await prepare('in-flight', alice.id)
    const processing = { event_id: 'processing', message: 'processing', user: { id: alice.id } }
    const hint = {}
    preprocess(processing, hint)
    success(await prepare('delivered', alice.id))
    expect(telemetry.getLastSentryEventId()).toBe('delivered')
    telemetry.setTelemetryUser({ id: 'user-b', username: 'Bob' })
    telemetry.setTelemetryUser(alice)
    success(pending)
    success(await beforeSend(processing, hint))
    expect(telemetry.getLastSentryEventId()).toBeNull()
    const beforeRevocation = await prepare('old-consent', alice.id)
    await telemetry.setTelemetryPreferences({ ...enabled, crashReports: false })
    await telemetry.setTelemetryPreferences(enabled)
    success(beforeRevocation)
    success(await prepare('other-account', 'user-b'))
    success(await prepare('transaction', alice.id, 'transaction'))
    success(await prepare('feedback', alice.id, 'feedback'))
    afterSend(await prepare('queued-offline', alice.id), {})
    expect(telemetry.getLastSentryEventId()).toBeNull()
    telemetry.setTelemetryUser(null)
    const anonymous = await prepare('anonymous', telemetry.getInstallationId())
    telemetry.resetInstallationId()
    success(anonymous)
    expect(telemetry.getLastSentryEventId()).toBeNull()
    success(await prepare('new-installation', telemetry.getInstallationId()))
    expect(telemetry.getLastSentryEventId()).toBe('new-installation')
  })

  it('rotates the pseudonymous installation id in Sentry', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: false,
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
    telemetry.setTelemetryUser(null)
    expect(forward).toHaveBeenLastCalledWith(null)
    expect(sentryMock.setUser).toHaveBeenLastCalledWith({ id: telemetry.getInstallationId() })
  })

  it('passes component and request context to the SDK', async () => {
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: true,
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
    })
    const error = new TypeError('Failed to fetch')
    const context = {
      request_id: 'renderer-18-request',
      api_route: '/provider-credentials',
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
          api_route: context.api_route,
          method: context.method,
          stage: context.stage,
          backend_state: context.backend_state,
        },
        contexts: { operation: context },
      },
    })
  })

  it('records a chat result without a duplicate standalone log', async () => {
    const telemetry = await import('./telemetry')
    await telemetry.setTelemetryPreferences({ productAnalytics: false, crashReports: true })
    telemetry.captureTelemetryEvent('chat_run_failed', { stage: 'render' })
    expect(sentryMock.init.mock.calls[0][0]).toMatchObject({ enableLogs: false })
    expect(sentryMock.logger.info).not.toHaveBeenCalled()
  })

  it('counts a product operation once and leaves token accounting to the provider client', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: false,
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
    expect(sentryMock.metrics.distribution).not.toHaveBeenCalled()
  })

  it('stops all Sentry signals when the user opts out', async () => {
    localStorage.setItem('vestry_privacy_notice_v1', 'accepted')
    localStorage.setItem(
      'vestry_telemetry_preferences_v1',
      JSON.stringify({
        productAnalytics: true,
        crashReports: true,
      })
    )
    const telemetry = await import('./telemetry')
    await telemetry.initializeTelemetry()
    telemetry.captureTelemetryEvent('chat_run_started')
    expect(telemetry.getRecentTelemetryEvents()).toContainEqual(expect.objectContaining({ name: 'chat_run_started' }))
    await telemetry.setTelemetryPreferences({
      productAnalytics: false,
      crashReports: false,
    })
    sentryMock.metrics.count.mockClear()
    sentryMock.addBreadcrumb.mockClear()

    telemetry.captureTelemetryEvent('feedback_opened', { feature_area: 'settings' })

    expect(telemetry.getRecentTelemetryEvents()).toEqual([])
    expect(sentryMock.metrics.count).not.toHaveBeenCalled()
    expect(sentryMock.addBreadcrumb).not.toHaveBeenCalled()
    expect(scopeMock.clearBreadcrumbs).toHaveBeenCalled()
    expect(telemetry.captureTelemetryError(new Error('private'), 'crash')).toBeNull()
    const options = sentryMock.init.mock.calls[0][0] as {
      beforeSend: (event: object, hint: object) => unknown
      beforeBreadcrumb: (breadcrumb: object) => unknown
    }
    expect(options.beforeSend({ message: 'private' }, {})).toBeNull()
    expect(options.beforeBreadcrumb({ message: 'private' })).toBeNull()
  })

  it('requires an accepted notice and boolean choices on load and cross-window preference changes', async () => {
    const notice = 'vestry_privacy_notice_v1'
    const choices = 'vestry_telemetry_preferences_v1'
    localStorage.setItem(notice, 'accepted')
    localStorage.setItem(choices, '{"productAnalytics":"false","crashReports":"true"}')
    const telemetry = await import('./telemetry')
    const consent = () => [telemetry.getTelemetryPreferences().productAnalytics, telemetry.getTelemetryPreferences().crashReports]
    const change = (key: string, value: string) => {
      localStorage.setItem(key, value)
      window.dispatchEvent(new StorageEvent('storage', { key, newValue: value }))
    }
    expect(consent()).toEqual([false, false])
    change(notice, 'pending')
    change(choices, '{"productAnalytics":true,"crashReports":true}')
    expect(consent()).toEqual([false, false])
    change(notice, 'accepted')
    expect(consent()).toEqual([true, true])
    change(choices, '{"productAnalytics":true,"crashReports":"false"}')
    expect(consent()).toEqual([true, false])
    localStorage.clear()
    window.dispatchEvent(new StorageEvent('storage', { key: null }))
    expect(consent()).toEqual([false, false])
  })
})
