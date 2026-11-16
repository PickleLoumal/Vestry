import { captureTelemetryError } from '@/lib/telemetry'
import { getApiBaseUrl, isLocalAppMode } from '@/shared/api/runtime'
import { requestBodyDiagnostics } from '../../../packages/telemetry/sentry'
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

export async function userFetch<T>(url: string, options: UserFetchOptions = {}) {
  const requestId = crypto.randomUUID()
  const startedAt = performance.now()
  let responseStatus: number | undefined
  let requestUrl = url
  let requestHeaders: Record<string, string> | undefined
  let responseHeaders: Record<string, string> | undefined
  try {
    const { body, headers: customHeaders, silentOn401, ...rest } = options
    const fullUrl = resolveUserFetchUrl(url)
    requestUrl = fullUrl
    const headers = await buildUserFetchHeaders(body, customHeaders, rest.method)
    const resolvedBody = serializeUserFetchBody(body)

    headers.set('X-Request-ID', requestId)
    requestHeaders = Object.fromEntries(headers.entries())
    const response = await fetch(fullUrl, {
      ...rest,
      headers,
      credentials: rest.credentials ?? (isLocalAppMode() ? 'include' : 'omit'),
      ...(resolvedBody !== undefined && { body: resolvedBody }),
    })
    responseStatus = response.status
    responseHeaders = Object.fromEntries(response.headers.entries())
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
    if (!(error instanceof Error && error.name === 'AbortError')) {
      // Plugin manifests can contain arbitrary environment variable names and
      // uploaded skill files. Field-name redaction alone cannot safely inspect
      // this configuration; never attach it to failure telemetry.
      const pluginConfiguration = /\/plugins\/(?:packages|installations)(?:\/|\?|$)/.test(
        requestUrl
      )
      const input = await requestBodyDiagnostics(
        pluginConfiguration ? { redacted: 'plugin_configuration' } : options.body
      )
      captureTelemetryError(
        error,
        'api_request_failed',
        {
          request_id: requestId,
          method: options.method ?? 'GET',
          url: requestUrl,
          http_status: responseStatus,
          request_body: input.body,
          request_headers: requestHeaders,
          response_headers: responseHeaders,
          response_body: error instanceof UserApiError ? error.body : undefined,
          duration_ms: Math.round(performance.now() - startedAt),
        },
        input.attachments
      )
    }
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
