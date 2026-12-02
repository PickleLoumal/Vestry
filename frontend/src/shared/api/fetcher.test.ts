import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const captureTelemetryErrorMock = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', () => ({
  captureTelemetryError: captureTelemetryErrorMock,
  captureTelemetryEvent: vi.fn(),
}))

const getSupabaseAccessTokenMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: getSupabaseAccessTokenMock,
}))

import { onUserUnauthorized, userClient } from '@/lib/userClient'
import { getApiFailureReporting, setObservedBackendState } from '@/lib/apiFailureReporting'
import { type ApiError, ArtifactIntegrityError, customFetch, customFetchBinary, customFetchBlob } from './fetcher'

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

describe('customFetch', () => {
  it.each([
    [
      {
        detail: [
          {
            loc: ['body', 'subscription', 'details', 'schedule', 'effective_from'],
            msg: 'Extra inputs are not permitted',
            input: 'private value',
          },
        ],
      },
      'body.subscription.details.schedule.effective_from: Extra inputs are not permitted',
    ],
    [
      { detail: { code: 'invalid_schedule', message: 'Choose a valid subscription date.' } },
      'Choose a valid subscription date.',
    ],
    [{ detail: { code: 'unknown' } }, '{"code":"unknown"}'],
  ])(
    'renders structured API failures as messages while preserving the original body',
    async (body, message) => {
      captureFetch(async () => makeJsonResponse(422, body))
      await expect(
        customFetch('/imports/test/recurring/test', { method: 'PATCH', body: {} })
      ).rejects.toMatchObject({ status: 422, message, body })
    }
  )

  it('does not expire the user session for a separate admin authorization failure', async () => {
    const unauthorized = vi.fn()
    const unsubscribe = onUserUnauthorized(unauthorized)
    captureFetch(async () => makeJsonResponse(401, { detail: 'Admin session required' }))
    try {
      await expect(customFetch('/admin/accounts')).rejects.toMatchObject({ status: 401 })
      expect(unauthorized).not.toHaveBeenCalled()
    } finally {
      unsubscribe()
    }
  })
  it.each([401, 403, 503])(
    'only HTTP 401 invalidates the shared user session (%s)',
    async (status) => {
      const unauthorized = vi.fn()
      const unsubscribe = onUserUnauthorized(unauthorized)
      captureFetch(async () => makeJsonResponse(status, { detail: 'request rejected' }))
      try {
        await expect(customFetch('/market/dashboard')).rejects.toMatchObject({ status })
        expect(unauthorized).toHaveBeenCalledTimes(status === 401 ? 1 : 0)
        if (status === 401)
          expect(unauthorized).toHaveBeenCalledWith({
            url: 'https://railway.test/market/dashboard',
            requestStartedAt: expect.any(Number),
          })
      } finally {
        unsubscribe()
      }
    }
  )
  it('reports handled HTTP failures with the same request id sent to the backend', async () => {
    const { calls } = captureFetch(async () =>
      makeJsonResponse(503, { detail: 'Database unavailable' })
    )
    await expect(
      customFetch('/accounts', { method: 'POST', body: { password: 'never-log' } })
    ).rejects.toThrow('Database unavailable')
    expect(captureTelemetryErrorMock).toHaveBeenCalledWith(
      expect.any(Error),
      'api_request_failed',
      expect.objectContaining({
        request_id: new Headers(calls[0].init.headers).get('X-Request-ID'),
        method: 'POST',
        api_route: '/accounts',
        http_status: 503,
      })
    )
    const diagnostics = captureTelemetryErrorMock.mock.calls.at(-1)?.[2]
    expect(diagnostics).not.toHaveProperty('request_body')
    expect(diagnostics).not.toHaveProperty('request_headers')
    expect(JSON.stringify(diagnostics)).not.toContain('never-log')
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ password: 'never-log' })
  })

  it('keeps one independent API defect visible during an outage across both clients', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    captureFetch(async url => {
      if (url === '/broken') return makeJsonResponse(503, { detail: 'independent service failure' })
      const response = makeJsonResponse(503, { detail: 'Backend is unavailable' })
      response.headers.set('X-Vestry-Backend-Unavailable', '1')
      return response
    })
    const calls = Array.from({ length: 100 }, (_, index) =>
      index % 2 ? customFetch(`/accounts/${index}`) : userClient.get(`/budgets/${index}`))
    const results = await Promise.allSettled(calls)
    for (const result of results) {
      expect(result.status).toBe('rejected')
      if (result.status === 'rejected') {
        expect(result.reason.status).toBe(503)
        expect(getApiFailureReporting(result.reason)).toBe('expected')
      }
    }
    await expect(userClient.get('/broken')).rejects.toThrow('independent service failure')
    expect(captureTelemetryErrorMock).toHaveBeenCalledTimes(1)
  })

  it('skips a signed-out session probe and a typed missing-rate result but retains other 4xx errors', async () => {
    captureFetch(async url => {
      if (url.endsWith('/auth/me')) return makeJsonResponse(401, { detail: 'Missing or invalid user session' })
      return makeJsonResponse(424, { detail: { code: url.endsWith('/fx') ? 'missing_fx_rates' : 'unexpected' } })
    })
    await expect(userClient.get('/auth/me', { silentOn401: true })).rejects.toMatchObject({ status: 401 })
    await expect(customFetch('/fx')).rejects.toMatchObject({ status: 424 })
    await expect(customFetch('/broken')).rejects.toMatchObject({ status: 424 })
    expect(captureTelemetryErrorMock).toHaveBeenCalledTimes(1)
  })

  it('recovers completed onboarding conflicts and reports unresolved failures at the HTTP boundary', async () => {
    const { onboardingApi } = await import('@/features/onboarding/api')
    const state = { status: 'completed', draft: {}, initial_health_snapshot: { metrics: {}, source_legend: {} } }
    captureFetch(async () => makeJsonResponse(409, { detail: { code: 'draft_version_conflict', state } }))
    expect((await onboardingApi.saveDraft('manual-account', {}, 3)).status).toBe('completed')
    expect((await onboardingApi.complete(3)).idempotentRetry).toBe(true)
    expect(captureTelemetryErrorMock).not.toHaveBeenCalled()

    captureFetch(async () => makeJsonResponse(409, { detail: { code: 'draft_version_conflict' } }))
    await expect(onboardingApi.complete(3)).rejects.toMatchObject({ status: 409 })
    const malformed = { ...state, draft: { accounts: [null] } }
    captureFetch(async () => makeJsonResponse(409, { detail: { code: 'draft_version_conflict', state: malformed } }))
    await expect(onboardingApi.complete(3)).rejects.toMatchObject({ status: 409 })
    expect(captureTelemetryErrorMock.mock.calls.map(([, code]) => code))
      .toEqual(['api_request_failed', 'api_request_failed'])
  })

  let storage: Map<string, string>

  beforeEach(() => {
    captureTelemetryErrorMock.mockClear()
    Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: undefined })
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
    setObservedBackendState(undefined)
    globalThis.fetch = ORIGINAL_FETCH
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    getSupabaseAccessTokenMock.mockReset()
  })

  it('decodes the generated avatar request as binary while retaining account authentication', async () => {
    const { profileAvatarSyncAvatarGet } = await import(
      './generated/endpoints/device-sync/device-sync'
    )
    const bytes = new Uint8Array([137, 80, 78, 71, 0, 255])
    const { calls } = captureFetch(
      async () =>
        new Response(bytes, {
          headers: { 'Content-Type': 'image/png' },
        })
    )
    const blob = await profileAvatarSyncAvatarGet()
    expect(blob.type).toBe('image/png')
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(bytes)
    expect(calls[0].url).toBe('https://railway.test/sync/avatar')
    expect(new Headers(calls[0].init.headers).get('Authorization')).toBe(
      'Bearer supabase-access-token'
    )
  })

  it('cancels the real fetch when the generated suggestions caller aborts', async () => {
    const { suggestTransactionDefaultsTransactionsSuggestDefaultsPost } = await import(
      './generated/endpoints/transactions/transactions'
    )
    const controller = new AbortController()
    let markStarted!: () => void
    const started = new Promise<void>((resolve) => {
      markStarted = resolve
    })
    const { calls } = captureFetch(async (_url, init) => {
      markStarted()
      return new Promise<Response>((_resolve, reject) => {
        init.signal?.addEventListener('abort', () =>
          reject(new DOMException('Aborted', 'AbortError'))
        )
      })
    })
    const pending = suggestTransactionDefaultsTransactionsSuggestDefaultsPost(
      { query: 'Coffee', transaction_type: 'expense' },
      { signal: controller.signal }
    )
    await started
    expect(calls[0].init.signal).toBe(controller.signal)
    controller.abort()
    await expect(pending).rejects.toThrow('Aborted')
    expect(captureTelemetryErrorMock).not.toHaveBeenCalled()
  })

  it('does not report a caller-supplied TypeError cancellation reason', async () => {
    const controller = new AbortController()
    const reason = new TypeError('Cancelled on navigation')
    captureFetch(async (_url, init) => {
      controller.abort(reason)
      throw init.signal?.reason
    })
    await expect(customFetch('/accounts', { signal: controller.signal })).rejects.toBe(reason)
    expect(captureTelemetryErrorMock).not.toHaveBeenCalled()
  })

  it('preserves deadline failures from both HTTP clients', async () => {
    captureFetch(async (_url, init) => {
      const signal = init.signal!
      if (!signal.aborted) await new Promise(resolve => signal.addEventListener('abort', resolve, { once: true }))
      throw signal.reason
    })
    const signal = AbortSignal.timeout(5)
    await expect(customFetch('/preview', {}, signal)).rejects.toMatchObject({ name: 'TimeoutError' })
    await expect(userClient.get('/accounts', { signal: AbortSignal.timeout(5) })).rejects.toMatchObject({ name: 'TimeoutError' })
    expect(captureTelemetryErrorMock.mock.calls.map(([error]) => error.name)).toEqual(['TimeoutError', 'TimeoutError'])
  })

  it('does not hide an unrelated failure when an abort races with the rejection', async () => {
    const controller = new AbortController()
    const error = new TypeError('Failed to fetch')
    captureFetch(async () => {
      controller.abort(new Error('navigation'))
      throw error
    })
    await expect(customFetch('/accounts', { signal: controller.signal })).rejects.toBe(error)
    expect(captureTelemetryErrorMock).toHaveBeenCalledOnce()
  })

  it('only suppresses generic loopback transport symptoms while the sidecar is unavailable', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    setObservedBackendState('failed')
    const generic = new TypeError('Failed to fetch')
    const concrete = new TypeError('Failed to fetch', { cause: new Error('Certificate failed') })
    const healthySidecarError = new TypeError('Failed to fetch')
    captureFetch(async () => { throw generic })
    await expect(userClient.get('/accounts')).rejects.toBe(generic)
    captureFetch(async () => { throw concrete })
    await expect(customFetch('/tls')).rejects.toBe(concrete)
    captureFetch(async () => { throw healthySidecarError })
    setObservedBackendState('ready')
    await expect(customFetch('/budgets')).rejects.toBe(healthySidecarError)
    expect(captureTelemetryErrorMock.mock.calls.map(([error]) => error)).toEqual([concrete, healthySidecarError])
  })

  it.each(['ready', 'starting', 'stopped', 'failed'] as const)(
    'retains transport failures and sidecar evidence when backend is %s',
    async (state) => {
      setObservedBackendState(state)
      const cause = new Error('connection lost')
      const error = new TypeError('Failed to fetch', { cause })
      const { calls } = captureFetch(async () => {
        throw error
      })
      await expect(customFetch('/provider-credentials')).rejects.toBe(error)
      expect(captureTelemetryErrorMock).toHaveBeenCalledOnce()
      expect(captureTelemetryErrorMock).toHaveBeenCalledWith(
        error,
        'api_request_failed',
        expect.objectContaining({
          request_id: new Headers(calls[0].init.headers).get('X-Request-ID'),
          api_route: '/provider-credentials',
          stage: 'transport',
          backend_state: state,
        })
      )
      expect(error.cause).toBe(cause)
    }
  )

  it('returns the original failure without waiting for desktop IPC or reading the upload', async () => {
    const getBackendStatus = vi.fn(() => new Promise(() => {}))
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: { getBackendStatus },
    })
    const body = new Blob(['file'])
    const readFile = vi.spyOn(body, 'arrayBuffer').mockRejectedValue(new Error('unreadable input'))
    const error = new TypeError('Failed to fetch')
    captureFetch(async () => {
      throw error
    })
    await expect(customFetch('/imports', { method: 'POST', body })).rejects.toBe(error)
    expect(readFile).not.toHaveBeenCalled()
    expect(getBackendStatus).not.toHaveBeenCalled()
    expect(captureTelemetryErrorMock).toHaveBeenCalledWith(
      error,
      'api_request_failed',
      expect.objectContaining({
        stage: 'transport',
      })
    )
  })

  it('preserves the explicit signal argument for existing callers', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, {}))
    const optionsController = new AbortController()
    const argumentController = new AbortController()
    await customFetch('/accounts', { signal: optionsController.signal }, argumentController.signal)
    expect(calls[0].init.signal).toBe(argumentController.signal)
  })

  it('adds Supabase bearer auth to generated REST calls', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/financial/report', { method: 'POST', body: { horizon: 12 } })

    expect(calls[0]?.url).toBe('https://railway.test/financial/report')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.credentials).toBe('omit')
    expect(calls[0]?.init.cache).toBeUndefined()
  })

  it('uses the admin CSRF header for generated admin mutations', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/admin/accounts/reconcile-opening', { method: 'POST' })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('X-Vestry-Admin')).toBe('1')
    expect(headers.get('X-Vestry-User')).toBeNull()
  })

  it('keeps local-app generated REST calls on local origin with cookie auth', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/financial/report', { method: 'POST', body: { horizon: 12 } })

    expect(calls[0]?.url).toBe('/financial/report')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBeNull()
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.credentials).toBe('include')
    expect(localStorage.removeItem).toHaveBeenCalledWith('vestry_api_url')
    expect(getSupabaseAccessTokenMock).not.toHaveBeenCalled()
  })

  it('does not add the user write header to generated reads', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/memory/curated', { method: 'GET' })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Accept')).toBe('application/json')
    expect(headers.get('X-Vestry-User')).toBeNull()
    expect(headers.get('Content-Type')).toBeNull()
    expect(calls[0]?.init.cache).toBe('no-store')
  })

  it.each([undefined, '"proxy-cache-tag"', 'W/"weak-cache-tag"'])(
    'validates artifact bytes independently of the optional ETag %s',
    async (etag) => {
      const sha256 = '4659fc0570122b0e0aa14f4ff7c261b1fe51795a01ba79963f462ebf40d7520d'
      const { calls } = captureFetch(
        async () =>
          new Response('artifact bytes', {
            status: 200,
            headers: { 'content-type': 'text/plain', ...(etag ? { ETag: etag } : {}) },
          })
      )

      const blob = await customFetchBlob(
        '/agents/sessions/session-1/analysis-artifacts/workspace-1/cell-1/result',
        { sha256, byteLength: 14 }
      )

      expect(await blob.text()).toBe('artifact bytes')
      const headers = new Headers(calls[0]?.init.headers)
      expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
      expect(headers.get('Accept')).toBe('*/*')
      expect(calls[0]?.init.credentials).toBe('omit')
    }
  )

  it.each([
    {
      name: 'byte length',
      headers: { ETag: `"${'a'.repeat(64)}"` },
      integrity: { sha256: 'a'.repeat(64), byteLength: 15 },
    },
    {
      name: 'SHA-256',
      headers: { ETag: `"${'a'.repeat(64)}"` },
      integrity: { sha256: 'a'.repeat(64), byteLength: 14 },
    },
  ])('rejects an artifact with inconsistent $name', async ({ headers, integrity }) => {
    captureFetch(
      async () =>
        new Response('artifact bytes', {
          status: 200,
          headers,
        })
    )

    await expect(customFetchBlob('/artifact', integrity)).rejects.toBeInstanceOf(
      ArtifactIntegrityError
    )
    expect(captureTelemetryErrorMock).toHaveBeenCalledTimes(1)
    expect(captureTelemetryErrorMock).toHaveBeenCalledWith(expect.any(ArtifactIntegrityError),
      'api_request_failed', expect.objectContaining({ stage: 'artifact_integrity', http_status: 200 }))
  })

  it('reports a truncated binary response once through its HTTP owner', async () => {
    const error = new TypeError('Body stream interrupted')
    const response = new Response(null, { status: 200 })
    vi.spyOn(response, 'blob').mockRejectedValueOnce(error)
    const { calls } = captureFetch(async () => response)
    await expect(customFetchBinary('/sync/avatar')).rejects.toBe(error)
    expect(getApiFailureReporting(error)).toBe('reported')
    expect(captureTelemetryErrorMock).toHaveBeenCalledTimes(1)
    expect(captureTelemetryErrorMock).toHaveBeenCalledWith(error, 'api_request_failed',
      expect.objectContaining({ stage: 'response_body', request_id: new Headers(calls[0].init.headers).get('X-Request-ID') }))
  })

  it('preserves explicit response and cache preferences', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))

    await customFetch('/memory/curated', {
      method: 'GET',
      headers: { accept: 'application/vnd.vestry+json' },
      cache: 'reload',
    })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Accept')).toBe('application/vnd.vestry+json')
    expect(calls[0]?.init.cache).toBe('reload')
  })

  it('does not force JSON content-type for FormData uploads', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    const body = new FormData()
    body.append('file', new Blob(['avatar']), 'avatar.png')

    await customFetch('/auth/me/avatar', { method: 'POST', body })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
    expect(headers.get('Content-Type')).toBeNull()
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.body).toBe(body)
  })

  it('does not force JSON content-type for URLSearchParams bodies', async () => {
    const { calls } = captureFetch(async () => makeJsonResponse(200, { ok: true }))
    const body = new URLSearchParams({ scope: 'ledger' })

    await customFetch('/auth/token', { method: 'POST', body })

    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Content-Type')).toBeNull()
    expect(headers.get('X-Vestry-User')).toBe('1')
    expect(calls[0]?.init.body).toBe(body)
  })

  it('parses non-JSON error bodies without reading the response stream twice', async () => {
    captureFetch(
      async () =>
        new Response('plain failure', {
          status: 500,
          headers: { 'content-type': 'text/plain' },
        })
    )

    await expect(customFetch('/agents/proposal-groups/group-1/approve-all')).rejects.toMatchObject({
      name: 'ApiError',
      status: 500,
      message: 'plain failure',
      body: 'plain failure',
    } satisfies Partial<ApiError>)
  })

  it('reports a successful SPA fallback as an invalid API response', async () => {
    captureFetch(
      async () =>
        new Response('<!doctype html><title>Vestry</title>', {
          status: 200,
          headers: { 'content-type': 'text/html; charset=utf-8' },
        })
    )

    await expect(customFetch('/automation-runs/unread-count')).rejects.toMatchObject({
      name: 'ApiError',
      status: 200,
      message:
        'Expected a JSON API response from /automation-runs/unread-count but received text/html; charset=utf-8',
      body: {
        contentType: 'text/html; charset=utf-8',
        responseText: '<!doctype html><title>Vestry</title>',
      },
    } satisfies Partial<ApiError>)
  })
})
