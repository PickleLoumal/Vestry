/**
 * Admin Fetch Client (PR C)
 *
 * Thin `fetch` wrapper for the cookie-session admin surface (`/admin/*`).
 *
 * Responsibilities:
 *   - Always send the session cookie (`credentials: 'include'`).
 *   - Stamp `X-Vestry-Admin: 1` on every write request so the server-side
 *     `require_csrf_header` dependency lets us through. Browsers can't set
 *     custom headers via classic CSRF, so this is the cheap CSRF guard.
 *   - On 401, broadcast a window-level `admin:unauthorized` event so the
 *     `AdminAuthContext` can flip the UI back to the login state without
 *     each call site having to know about auth.
 *
 * URL handling:
 *   - In dev, Vite proxies `/admin/*` to FastAPI (`vite.config.ts`), so we
 *     use a relative URL.
 *   - In prod, the app is expected to be served from the same origin as the
 *     API; if not, set `VITE_ADMIN_BASE_URL` and we will prepend it.
 *
 * NOTE: This is intentionally separate from `customFetch` (the orval
 * mutator) because the orval-generated admin hooks need the same plumbing
 * but currently inherit `customFetch`'s bearer-token assumptions. We wire
 * them to use this in PR D when we actually call the admin endpoints.
 */

const ADMIN_UNAUTHORIZED_EVENT = 'admin:unauthorized' as const

export type AdminUnauthorizedReason = 'expired' | 'unauthorized'

export interface AdminUnauthorizedDetail {
  reason: AdminUnauthorizedReason
  url: string
}

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

function resolveAdminBase(): string {
  const fromEnv = import.meta.env.VITE_ADMIN_BASE_URL as string | undefined
  if (fromEnv && fromEnv.trim().length > 0) {
    return fromEnv.replace(/\/$/, '')
  }
  return ''
}

function joinUrl(base: string, url: string): string {
  if (!base) return url
  if (url.startsWith('http://') || url.startsWith('https://')) return url
  if (!url.startsWith('/')) return `${base}/${url}`
  return `${base}${url}`
}

export function resolveAdminUrl(url: string): string {
  return joinUrl(resolveAdminBase(), url)
}

export class AdminApiError extends Error {
  status: number
  body: unknown
  url: string

  constructor(status: number, message: string, body: unknown, url: string) {
    super(message)
    this.name = 'AdminApiError'
    this.status = status
    this.body = body
    this.url = url
  }
}

export interface AdminFetchOptions extends Omit<RequestInit, 'body'> {
  body?: unknown
  /**
   * Skip the auto-broadcast of `admin:unauthorized` on 401. Useful for the
   * `/admin/auth/login` and `/admin/auth/me` calls themselves, which
   * legitimately expect a 401 as a "not logged in" signal rather than a
   * "your session just died" signal.
   */
  silentOn401?: boolean
}

function serializeAdminBody(body: unknown): BodyInit | undefined {
  if (body === undefined) return undefined
  if (
    typeof body === 'string' ||
    body instanceof FormData ||
    body instanceof URLSearchParams ||
    body instanceof Blob
  ) {
    return body
  }
  return JSON.stringify(body)
}

async function parseAdminErrorBody(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch {
    try {
      return await response.text()
    } catch {
      return null
    }
  }
}

function messageFromAdminErrorBody(status: number, errorBody: unknown): string {
  return typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
    ? String((errorBody as { detail: unknown }).detail)
    : `Admin API Error ${status}`
}

function buildAdminHeaders(
  method: string,
  body: unknown,
  customHeaders: HeadersInit | undefined
): Headers {
  const headers = new Headers(customHeaders)
  // Only set JSON content type when we actually have a body.
  if (body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (UNSAFE_METHODS.has(method.toUpperCase()) && !headers.has('X-Vestry-Admin')) {
    headers.set('X-Vestry-Admin', '1')
  }
  return headers
}

function dispatchUnauthorized(detail: AdminUnauthorizedDetail) {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new CustomEvent(ADMIN_UNAUTHORIZED_EVENT, { detail }))
}

export async function adminFetch<TResponse = unknown>(
  url: string,
  options: AdminFetchOptions = {}
): Promise<TResponse> {
  const { body, headers: customHeaders, silentOn401, method = 'GET', ...rest } = options
  const requestBody = serializeAdminBody(body)
  const fullUrl = resolveAdminUrl(url)

  const response = await fetch(fullUrl, {
    ...rest,
    method,
    headers: buildAdminHeaders(method, body, customHeaders),
    credentials: 'include',
    ...(requestBody !== undefined && { body: requestBody as BodyInit }),
  })

  if (response.status === 401) {
    if (!silentOn401) {
      dispatchUnauthorized({ reason: 'expired', url: fullUrl })
    }
  }

  if (!response.ok) {
    const errorBody = await parseAdminErrorBody(response)
    throw new AdminApiError(
      response.status,
      messageFromAdminErrorBody(response.status, errorBody),
      errorBody,
      fullUrl
    )
  }

  if (response.status === 204) {
    return undefined as TResponse
  }

  // No content-type means empty response, treat as undefined to be safe.
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.includes('application/json')) {
    return undefined as TResponse
  }

  return (await response.json()) as TResponse
}

export async function adminStreamFetch(
  url: string,
  options: Omit<AdminFetchOptions, 'body'> = {}
): Promise<Response> {
  const { headers: customHeaders, silentOn401, method = 'GET', ...rest } = options
  const headers = new Headers(customHeaders)
  const fullUrl = resolveAdminUrl(url)

  const response = await fetch(fullUrl, {
    ...rest,
    method,
    headers,
    credentials: 'include',
  })

  if (response.status === 401 && !silentOn401) {
    dispatchUnauthorized({ reason: 'expired', url: fullUrl })
  }

  return response
}

export const adminClient = {
  get: <T = unknown>(url: string, options?: AdminFetchOptions) =>
    adminFetch<T>(url, { ...options, method: 'GET' }),
  post: <T = unknown>(url: string, body?: unknown, options?: AdminFetchOptions) =>
    adminFetch<T>(url, { ...options, method: 'POST', body }),
  patch: <T = unknown>(url: string, body?: unknown, options?: AdminFetchOptions) =>
    adminFetch<T>(url, { ...options, method: 'PATCH', body }),
  delete: <T = unknown>(url: string, options?: AdminFetchOptions) =>
    adminFetch<T>(url, { ...options, method: 'DELETE' }),
}

/**
 * Subscribe to the `admin:unauthorized` event. Returns the unsubscribe
 * function so callers (e.g. `AdminAuthContext`) can clean up on unmount.
 */
export function onAdminUnauthorized(
  handler: (detail: AdminUnauthorizedDetail) => void
): () => void {
  if (typeof window === 'undefined') return () => undefined
  const wrapped = (event: Event) => {
    const ce = event as CustomEvent<AdminUnauthorizedDetail>
    handler(ce.detail)
  }
  window.addEventListener(ADMIN_UNAUTHORIZED_EVENT, wrapped)
  return () => window.removeEventListener(ADMIN_UNAUTHORIZED_EVENT, wrapped)
}

export const __ADMIN_UNAUTHORIZED_EVENT = ADMIN_UNAUTHORIZED_EVENT
