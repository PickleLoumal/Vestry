/**
 * AdminAuthContext (PR C)
 *
 * Single source of truth for admin (cookie-session) authentication state.
 *
 * State machine:
 *   loading    — initial mount, calling GET /admin/auth/me
 *   authed     — server confirmed an active cookie session
 *   unauthed   — server says we are not logged in (fresh visitor)
 *   expired    — we *had* a session but a downstream call returned 401
 *                (broadcast via the `admin:unauthorized` window event)
 *
 * Exposed API (`useAdminAuth`):
 *   status       — the union above
 *   me           — last known AuthMeResponse (includes curated_enabled / dream_enabled flags)
 *   login(token) — POST /admin/auth/login → refresh me on success
 *   logout()     — POST /admin/auth/logout → clear cookie + reset state
 *   refresh()    — manual GET /admin/auth/me, useful for tests / debug
 *
 * The flags from `me` are surfaced so the sidebar / dream button can
 * hide themselves cleanly when the corresponding feature flag is off,
 * instead of letting users click through to a 409.
 */

import { AdminApiError, adminClient, onAdminUnauthorized } from '@/lib/adminClient'
import type { AuthMeResponse } from '@/shared/api/generated/model'
import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

export type AdminAuthStatus = 'loading' | 'authed' | 'unauthed' | 'expired'

export interface AdminAuthContextValue {
  status: AdminAuthStatus
  me: AuthMeResponse | null
  /** Last error message from a failed login or refresh, for UI display. */
  error: string | null
  login: (token: string) => Promise<void>
  logout: () => Promise<void>
  refresh: () => Promise<void>
}

const AdminAuthContext = createContext<AdminAuthContextValue | null>(null)

interface AdminAuthProviderProps {
  children: ReactNode
  /**
   * Skip the initial /admin/auth/me probe. Tests use this to start in a
   * deterministic state (e.g. force `unauthed` and exercise the login flow).
   */
  initialStatus?: AdminAuthStatus
  initialMe?: AuthMeResponse | null
}

export function AdminAuthProvider({
  children,
  initialStatus = 'loading',
  initialMe = null,
}: AdminAuthProviderProps) {
  const [status, setStatus] = useState<AdminAuthStatus>(initialStatus)
  const [me, setMe] = useState<AuthMeResponse | null>(initialMe)
  const [error, setError] = useState<string | null>(null)
  // Guard against late-resolving network calls writing to an unmounted tree.
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const refresh = useCallback(async () => {
    try {
      // /me itself shouldn't fire the global "expired" broadcast — a 401 here
      // simply means "no valid session" which is a clean unauthed state.
      const data = await adminClient.get<AuthMeResponse>('/admin/auth/me', { silentOn401: true })
      if (!mountedRef.current) return
      setMe(data)
      setStatus(data.authenticated ? 'authed' : 'unauthed')
      setError(null)
    } catch (err) {
      if (!mountedRef.current) return
      if (err instanceof AdminApiError && err.status === 401) {
        setMe(null)
        setStatus('unauthed')
        setError(null)
        return
      }
      // Network / 5xx: keep whatever we last knew but surface the error.
      setError(err instanceof Error ? err.message : 'Failed to load admin session')
      // If we were in `loading`, downgrade to unauthed so the UI doesn't hang.
      if (status === 'loading') setStatus('unauthed')
    }
  }, [status])

  // Initial probe.
  useEffect(() => {
    if (initialStatus !== 'loading') return
    void refresh()
    // Intentionally not depending on `refresh` — we only want to fire once on
    // mount; subsequent refreshes are user-driven via login/logout/manual.
    // biome-ignore lint/correctness/useExhaustiveDependencies: mount-only probe
  }, [])

  // Listen for any downstream 401 from a real admin call. That means our
  // cookie just expired/got revoked; flip to `expired` so the UI can prompt
  // the user to re-enter their token without a full reload.
  useEffect(() => {
    return onAdminUnauthorized(() => {
      if (!mountedRef.current) return
      setMe(null)
      setStatus('expired')
    })
  }, [])

  const login = useCallback(
    async (token: string) => {
      setError(null)
      try {
        // Login itself uses silentOn401 so a wrong token surfaces as a clean
        // form error rather than poisoning the global state.
        await adminClient.post('/admin/auth/login', { token }, { silentOn401: true })
        await refresh()
      } catch (err) {
        if (!mountedRef.current) return
        const message =
          err instanceof AdminApiError
            ? err.status === 401
              ? 'Invalid admin token.'
              : err.status === 429
                ? 'Too many login attempts. Try again in a minute.'
                : err.status === 503
                  ? 'Admin auth is not configured on the server (VESTRY_API_TOKEN unset).'
                  : err.message
            : err instanceof Error
              ? err.message
              : 'Login failed.'
        setError(message)
        throw err
      }
    },
    [refresh]
  )

  const logout = useCallback(async () => {
    try {
      await adminClient.post('/admin/auth/logout', undefined, { silentOn401: true })
    } catch {
      // Logout is best-effort: even if the server call fails (already
      // expired, network hiccup), we still want to clear local state.
    }
    if (!mountedRef.current) return
    setMe(null)
    setStatus('unauthed')
    setError(null)
  }, [])

  const value = useMemo<AdminAuthContextValue>(
    () => ({ status, me, error, login, logout, refresh }),
    [status, me, error, login, logout, refresh]
  )

  return <AdminAuthContext.Provider value={value}>{children}</AdminAuthContext.Provider>
}

export function useAdminAuth(): AdminAuthContextValue {
  const ctx = useContext(AdminAuthContext)
  if (!ctx) {
    throw new Error('useAdminAuth must be used inside <AdminAuthProvider>')
  }
  return ctx
}

/** Internal: exported for tests that need to assert default exports exist. */
export { AdminAuthContext }
