import { captureTelemetryError } from '@/lib/telemetry'
import { getApiBaseUrl, isLocalAppMode } from '@/shared/api/runtime'
import { getSupabaseAccessToken } from './supabaseClient'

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

function messageFromBody(status: number, body: unknown): string {
  return typeof body === 'object' && body !== null && 'detail' in body
    ? String((body as { detail: unknown }).detail)
    : typeof body === 'string' && body
      ? body
      : `API Error ${status}`
}

function serializeUserFetchBody(body: unknown): BodyInit | undefined {
  if (body === undefined || body === null) return undefined
  if (typeof FormData !== 'undefined' && body instanceof FormData) return body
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
  try {
    const { body, headers: customHeaders, silentOn401, ...rest } = options
    const fullUrl = resolveUserFetchUrl(url)
    const headers = await buildUserFetchHeaders(body, customHeaders, rest.method)
    const resolvedBody = serializeUserFetchBody(body)

    headers.set('X-Request-ID', requestId)
    const response = await fetch(fullUrl, {
      ...rest,
      headers,
      credentials: rest.credentials ?? (isLocalAppMode() ? 'include' : 'omit'),
      ...(resolvedBody !== undefined && { body: resolvedBody }),
    })
    responseStatus = response.status
    if (response.status === 401 && !silentOn401) dispatchUserUnauthorized(fullUrl, startedAt)
    if (!response.ok) {
      const errorBody = await parseError(response)
      throw new UserApiError(
        response.status,
        messageFromBody(response.status, errorBody),
        errorBody
      )
    }
    if (response.status === 204) return undefined as T
    return (await response.json()) as T
  } catch (error) {
    if (
      !(error instanceof Error && error.name === 'AbortError') &&
      !(options.silentOn401 && responseStatus === 401)
    ) {
      captureTelemetryError(error, 'api_request_failed', {
        request_id: requestId,
        method: options.method ?? 'GET',
        url,
        http_status: responseStatus,
        duration_ms: Math.round(performance.now() - startedAt),
      })
    }
    throw error
  }
}

async function syncLocalSession<T>(): Promise<T> {
  const accessToken = await getSupabaseAccessToken()
  if (!accessToken) {
    throw new UserApiError(401, 'Supabase session is unavailable', {
      detail: 'Missing Supabase access token',
    })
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
