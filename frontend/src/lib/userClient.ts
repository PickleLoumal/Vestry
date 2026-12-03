import { captureTelemetryError } from '@/lib/telemetry'
import { getApiBaseUrl, isLocalApiBaseUrl, isLocalAppMode } from '@/shared/api/runtime'
import { diagnosticApiRoute } from '../../../packages/telemetry/sentry'
import { observedBackendState, setApiFailureReporting } from './apiFailureReporting'
import {
  getSupabaseAccessContext,
  getSupabaseAccessToken,
  getSupabaseStoredUserId,
} from './supabaseClient'

const USER_UNAUTHORIZED_EVENT = 'user:unauthorized' as const

export interface UserUnauthorizedDetail {
  url: string
  requestStartedAt: number
}

export class UserApiError extends Error {
  status: number
  body: unknown

  constructor(status: number, message: string, body: unknown) {
    super(message)
    this.name = 'UserApiError'
    this.status = status
    this.body = body
  }
}

async function parseError(response: Response): Promise<unknown> {
  const text = await response.text()
  try {
    return JSON.parse(text)
  } catch {
    return text || null
  }
}

export function apiErrorMessage(status: number, body: unknown): string {
  if (typeof body === 'string' && body) return body
  if (body !== null && typeof body === 'object') {
    const record = body as Record<string, unknown>
    const detail = record.detail ?? record.message ?? record.error ?? body
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((entry) => {
          if (entry && typeof entry === 'object' && 'msg' in entry) {
            const issue = entry as { loc?: unknown[]; msg: unknown }
            return `${issue.loc?.join('.') ?? 'request'}: ${String(issue.msg)}`
          }
          return JSON.stringify(entry)
        })
        .join('; ')
    }
    if (
      detail &&
      typeof detail === 'object' &&
      'message' in detail &&
      typeof detail.message === 'string'
    ) {
      return detail.message
    }
    return JSON.stringify(detail)
  }
  return `API Error ${status}`
}

function serializeUserFetchBody(body: unknown): BodyInit | undefined {
  if (body === undefined || body === null) return undefined
  if (typeof FormData !== 'undefined' && body instanceof FormData) return body
  if (typeof Blob !== 'undefined' && body instanceof Blob) return body
  if (typeof body === 'string') return body
  return JSON.stringify(body)
}

export function dispatchUserUnauthorized(url: string, requestStartedAt: number) {
  if (typeof window === 'undefined') return
  window.dispatchEvent(
    new CustomEvent(USER_UNAUTHORIZED_EVENT, { detail: { url, requestStartedAt } })
  )
}

type UserFetchOptions = Omit<RequestInit, 'body'> & {
  body?: unknown
  silentOn401?: boolean
  isExpectedError?: (error: UserApiError) => boolean
}

function resolveUserFetchUrl(url: string): string {
  return url.startsWith('http://') || url.startsWith('https://') ? url : `${getApiBaseUrl()}${url}`
}

async function buildUserFetchHeaders(
  body: unknown,
  customHeaders: HeadersInit | undefined,
  method: string | undefined
): Promise<Headers> {
  const headers = new Headers(customHeaders)
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData
  if (body !== undefined && body !== null && !isFormData && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const accessToken = isLocalAppMode() ? null : await getSupabaseAccessToken()
  if (accessToken && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${accessToken}`)
  }
  if (method && method !== 'GET' && !headers.has('X-Vestry-User')) {
    headers.set('X-Vestry-User', '1')
  }
  return headers
}

interface FailedApiRequest {
  requestId: string
  startedAt: number
  method?: string
  url: string
  endpoint: string
  stage: string
  signal?: AbortSignal | null
  response?: Response
  responseBody?: unknown
  expected?: boolean
}

/** Both HTTP clients report at the same boundary before rethrowing the original error. */
export function reportApiFailure(error: unknown, request: FailedApiRequest): void {
  const { response, responseBody, signal } = request
  const status = response?.status
  const detail = (responseBody as { detail?: { code?: unknown } } | null | undefined)?.detail
  const isLocalRequest = () => isLocalAppMode() && isLocalApiBaseUrl(request.url)
  const name = error && typeof error === 'object' && 'name' in error ? error.name : undefined
  if (
    name === 'AbortError' ||
    (signal?.aborted && error === signal.reason && name !== 'TimeoutError') ||
    request.expected ||
    (status === 424 && detail?.code === 'missing_fx_rates') ||
    (status === 503 && response?.headers.get('X-Vestry-Backend-Unavailable') === '1' && isLocalRequest())
  ) {
    setApiFailureReporting(error, 'expected')
    return
  }

  if (
    observedBackendState && observedBackendState !== 'ready' && request.stage === 'transport' &&
    error instanceof TypeError && error.message === 'Failed to fetch' && error.cause === undefined && isLocalRequest()
  ) {
    // Startup/shutdown is expected; the desktop state owner reports a failed sidecar.
    setApiFailureReporting(error, 'expected')
    return
  }
  setApiFailureReporting(error, 'reported')
  captureTelemetryError(error, 'api_request_failed', {
    request_id: request.requestId,
    method: request.method ?? 'GET',
    api_route: diagnosticApiRoute(request.endpoint),
    stage: request.stage,
    backend_state: observedBackendState,
    renderer_online: globalThis.navigator?.onLine,
    renderer_visibility: globalThis.document?.visibilityState,
    http_status: status,
    duration_ms: Math.round(performance.now() - request.startedAt),
  })
}

export async function userFetch<T>(url: string, options: UserFetchOptions = {}) {
  const requestId = crypto.randomUUID()
  const startedAt = performance.now()
  let stage = 'request_setup'
  let response: Response | undefined
  let requestUrl = url
  const { body, headers: customHeaders, silentOn401, isExpectedError, ...rest } = options
  try {
    const fullUrl = resolveUserFetchUrl(url)
    requestUrl = fullUrl
    const headers = await buildUserFetchHeaders(body, customHeaders, rest.method)
    const resolvedBody = serializeUserFetchBody(body)

    headers.set('X-Request-ID', requestId)
    stage = 'transport'
    response = await fetch(fullUrl, {
      ...rest,
      headers,
      credentials: rest.credentials ?? (isLocalAppMode() ? 'include' : 'omit'),
      ...(resolvedBody !== undefined && { body: resolvedBody }),
    })
    stage = 'response_body'
    if (response.status === 401 && !silentOn401) dispatchUserUnauthorized(fullUrl, startedAt)
    if (!response.ok) {
      const errorBody = await parseError(response)
      throw new UserApiError(
        response.status,
        apiErrorMessage(response.status, errorBody),
        errorBody
      )
    }
    if (response.status === 204) return undefined as T
    const responseText = await response.text()
    try {
      return JSON.parse(responseText) as T
    } catch {
      throw new UserApiError(response.status, `Expected a JSON API response from ${fullUrl}`, {
        contentType: response.headers.get('content-type'),
        responseText,
      })
    }
  } catch (error) {
    reportApiFailure(error, {
      requestId,
      startedAt,
      method: options.method,
      url: requestUrl,
      endpoint: url,
      stage,
      response,
      signal: options.signal,
      responseBody: error instanceof UserApiError ? error.body : undefined,
      expected:
        error instanceof UserApiError && (
          (error.status === 401 && silentOn401 && url === '/auth/me' && (rest.method ?? 'GET').toUpperCase() === 'GET') ||
          isExpectedError?.(error)
        ),
    })
    throw error
  }
}

async function syncLocalSession<T>(): Promise<T> {
  const storedUserId = getSupabaseStoredUserId()
  let local: (T & { id: string }) | undefined
  if (storedUserId) {
    try {
      // /auth/me verifies the signed cookie, active profile and admission. The
      // persisted SDK identity only prevents restoring another account's cookie;
      // restoring this local session does not require refreshing a cloud token.
      local = await userFetch<T & { id: string }>('/auth/me', { silentOn401: true })
      if (local.id === storedUserId && getSupabaseStoredUserId() === storedUserId) return local
    } catch (error) {
      if (!(error instanceof UserApiError) || error.status !== 401) throw error
    }
  }
  const { accessToken, userId } = await getSupabaseAccessContext()
  if (!accessToken) {
    if (!storedUserId && !userId) {
      return userFetch<T>('/auth/me', { silentOn401: true })
    }
    throw new UserApiError(401, 'Supabase session is unavailable', {
      detail: 'Missing Supabase access token',
    })
  }
  if (userId && !storedUserId) {
    try {
      local = await userFetch<T & { id: string }>('/auth/me', { silentOn401: true })
      if (local.id === userId) return local
    } catch (error) {
      if (!(error instanceof UserApiError) || error.status !== 401) throw error
    }
  }
  return userFetch<T>('/auth/session', {
    method: 'POST',
    headers: { authorization: `Bearer ${accessToken}` },
    silentOn401: true,
  })
}

export const userClient = {
  get: <T>(url: string, options?: UserFetchOptions) =>
    userFetch<T>(url, { ...options, method: 'GET' }),
  post: <T>(url: string, body?: unknown, options?: UserFetchOptions) =>
    userFetch<T>(url, { ...options, method: 'POST', body }),
  postForm: <T>(url: string, body: FormData, options?: UserFetchOptions) =>
    userFetch<T>(url, { ...options, method: 'POST', body }),
  syncLocalSession,
  put: <T>(url: string, body?: unknown, options?: UserFetchOptions) =>
    userFetch<T>(url, { ...options, method: 'PUT', body }),
  patch: <T>(url: string, body?: unknown, options?: UserFetchOptions) =>
    userFetch<T>(url, { ...options, method: 'PATCH', body }),
  delete: <T>(url: string, options?: UserFetchOptions) =>
    userFetch<T>(url, { ...options, method: 'DELETE' }),
}

export function onUserUnauthorized(handler: (detail: UserUnauthorizedDetail) => void): () => void {
  if (typeof window === 'undefined') return () => undefined
  const wrapped = (event: Event) => handler((event as CustomEvent<UserUnauthorizedDetail>).detail)
  window.addEventListener(USER_UNAUTHORIZED_EVENT, wrapped)
  return () => window.removeEventListener(USER_UNAUTHORIZED_EVENT, wrapped)
}
