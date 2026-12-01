import { reportStartupPhase, useStartupPhase } from '@/components/desktop/startupTiming'
import { getApiFailureReporting, setApiFailureReporting } from '@/lib/apiFailureReporting'
import { startPromptReporting } from '@/lib/promptReporting'
import { getSupabaseClient } from '@/lib/supabaseClient'
import { captureTelemetryError, captureTelemetryEvent, setTelemetryUser } from '@/lib/telemetry'
import { UserApiError, onUserUnauthorized, userClient } from '@/lib/userClient'
import { isLocalAppMode } from '@/shared/api/runtime'
import { setActiveProfileTimezone } from '@/shared/profileTimezone'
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

export interface UserMe {
  authenticated: boolean
  id: string
  username: string
  displayName?: string | null
  avatarUrl?: string | null
  isAdmin: boolean
  timezone: string
  expiresInSeconds?: number | null
  capabilities: UserRuntimeCapabilities
}

export interface UserRuntimeCapabilities {
  dreamProfile: boolean
  financialMissions: boolean
}

export interface UserProfileUpdate {
  username: string
  displayName?: string | null
  avatarUrl?: string | null
  timezone?: string | null
}

interface UserMeResponse {
  authenticated: boolean
  id: string
  username: string
  display_name?: string | null
  avatar_url?: string | null
  is_admin: boolean
  timezone: string
  expires_in_seconds?: number | null
  capabilities?: {
    dream_profile?: boolean
    financial_missions?: boolean
  }
}

function toUserMe(response: UserMeResponse): UserMe {
  const timezone = response.timezone.trim()
  if (!timezone) throw new Error('User profile is missing a timezone')
  return {
    authenticated: response.authenticated,
    id: response.id,
    username: response.username,
    displayName: response.display_name,
    avatarUrl: response.avatar_url,
    isAdmin: response.is_admin,
    timezone,
    expiresInSeconds: response.expires_in_seconds,
    capabilities: {
      dreamProfile: response.capabilities?.dream_profile === true,
      financialMissions: response.capabilities?.financial_missions === true,
    },
  }
}

function isUnauthorizedSessionError(err: unknown) {
  return err instanceof UserApiError && err.status === 401
}

function sessionLoadErrorMessage(err: unknown) {
  return err instanceof Error ? err.message : 'Failed to load user session'
}

function loginErrorMessage(err: unknown) {
  if (err instanceof UserApiError) {
    if (err.status === 401) return 'Invalid email or password.'
    if (err.status === 429) return 'Too many login attempts. Try again in a minute.'
    return err.message
  }
  return err instanceof Error ? err.message : 'Login failed.'
}

export type UserAuthStatus = 'loading' | 'authed' | 'unauthed' | 'expired'

interface UserAuthContextValue {
  status: UserAuthStatus
  me: UserMe | null
  error: string | null
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
  updateProfile: (profile: UserProfileUpdate) => Promise<UserMe>
  uploadAvatar: (file: File) => Promise<UserMe>
  refresh: () => Promise<void>
}

const UserAuthContext = createContext<UserAuthContextValue | null>(null)

export function UserAuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<UserAuthStatus>('loading')
  const [me, setMe] = useState<UserMe | null>(null)
  const [error, setError] = useState<string | null>(null)
  useStartupPhase('auth_ready', status === 'authed')
  const mountedRef = useRef(true)
  const accountIdRef = useRef<string | null>(null)
  const authEpochRef = useRef(0)
  const authEpochStartedAtRef = useRef(performance.now())
  // De-duplicates concurrent /auth/me calls so React StrictMode double-mounts,
  // multiple effects, and Supabase auth events all share a single in-flight
  // request. Across a high-RTT link (us-west-2) this collapses ~10 redundant
  // round-trips on first load into one.
  const inflightRef = useRef<{ epoch: number; promise: Promise<void> } | null>(null)

  useEffect(() => {
    if (!isLocalAppMode() || status !== 'authed' || !me?.id) return
    try {
      return startPromptReporting(me.id)
    } catch {
      return
    }
  }, [status, me?.id])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const bumpAuthEpoch = useCallback(() => {
    authEpochRef.current += 1
    authEpochStartedAtRef.current = performance.now()
    inflightRef.current = null
  }, [])

  const isCurrentAuthEpoch = useCallback((epoch: number) => {
    return mountedRef.current && authEpochRef.current === epoch
  }, [])

  const clearProfile = useCallback((nextStatus: UserAuthStatus) => {
    setTelemetryUser(null)
    setMe(null)
    setActiveProfileTimezone(null)
    setStatus(nextStatus)
  }, [])

  const beginSignIn = useCallback((userId: string | null) => {
    if (!userId || accountIdRef.current !== userId) clearProfile('loading')
    accountIdRef.current = userId
    bumpAuthEpoch()
  }, [bumpAuthEpoch, clearProfile])

  const applyRefreshSuccess = useCallback((data: UserMe) => {
    accountIdRef.current = data.authenticated ? data.id : null
    setActiveProfileTimezone(data.authenticated ? data.timezone : null)
    setTelemetryUser(
      data.authenticated
        ? { id: data.id, username: data.username, name: data.displayName ?? undefined }
        : null
    )
    setMe(data)
    setStatus(data.authenticated ? 'authed' : 'unauthed')
    setError(null)
  }, [])

  const applyRefreshFailure = useCallback((err: unknown) => {
    if (isUnauthorizedSessionError(err)) {
      clearProfile('unauthed')
      setError(null)
      return
    }
    if (err instanceof UserApiError && err.status === 409) {
      clearProfile('unauthed')
      setError(sessionLoadErrorMessage(err))
      return
    }
    setStatus((current) => (current === 'loading' ? 'unauthed' : current))
    setError(sessionLoadErrorMessage(err))
  }, [clearProfile])

  const loadSessionForEpoch = useCallback(
    async (epoch: number) => {
      reportStartupPhase('auth_begin')
      try {
        const response = isLocalAppMode()
          ? await userClient.syncLocalSession<UserMeResponse>()
          : await userClient.get<UserMeResponse>('/auth/me', { silentOn401: true })
        if (!isCurrentAuthEpoch(epoch)) return
        const data = toUserMe(response)
        if (data.authenticated && accountIdRef.current && accountIdRef.current !== data.id) {
          throw new UserApiError(409, 'Session belongs to another account.', null)
        }
        applyRefreshSuccess(data)
      } catch (err) {
        if (isCurrentAuthEpoch(epoch)) applyRefreshFailure(err)
      }
    },
    [applyRefreshFailure, applyRefreshSuccess, isCurrentAuthEpoch]
  )

  const refresh = useCallback(async () => {
    const epoch = authEpochRef.current
    if (inflightRef.current?.epoch === epoch) return inflightRef.current.promise
    const promise = loadSessionForEpoch(epoch)
    inflightRef.current = { epoch, promise }
    try {
      await promise
    } finally {
      if (inflightRef.current?.epoch === epoch && inflightRef.current.promise === promise) {
        inflightRef.current = null
      }
    }
  }, [loadSessionForEpoch])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    let unsubscribe: (() => void) | undefined
    try {
      const { data } = getSupabaseClient().auth.onAuthStateChange((event, session) => {
        if (!mountedRef.current) return
        if (event === 'SIGNED_OUT') {
          accountIdRef.current = null
          bumpAuthEpoch()
          clearProfile('unauthed')
          setError(null)
          return
        }
        // SIGNED_IN: cross-tab login or initial auth — re-fetch /auth/me to pick
        //   up the freshly-authenticated user.
        // TOKEN_REFRESHED is intentionally NOT handled here: the new token is
        //   already picked up by subsequent fetches via getSupabaseAccessToken,
        //   and the /auth/me payload (id, username, isAdmin) doesn't change
        //   across token refreshes. Re-fetching on every silent rotation was
        //   one of the sources of duplicate /auth/me calls.
        if (event === 'SIGNED_IN') {
          beginSignIn(session?.user.id ?? null)
          void refresh()
        }
      })
      unsubscribe = () => data.subscription.unsubscribe()
    } catch {
      unsubscribe = undefined
    }
    return () => {
      unsubscribe?.()
    }
  }, [refresh, bumpAuthEpoch, beginSignIn, clearProfile])

  useEffect(() => {
    return onUserUnauthorized(({ requestStartedAt }) => {
      if (!mountedRef.current) return
      // A response from before login/account switching cannot expire the new session.
      if (requestStartedAt < authEpochStartedAtRef.current) return
      bumpAuthEpoch()
      clearProfile('expired')
    })
  }, [bumpAuthEpoch, clearProfile])

  const login = useCallback(
    async (email: string, password: string) => {
      setError(null)
      captureTelemetryEvent('auth_started')
      try {
        const { data: signedIn, error: authError } = await getSupabaseClient().auth.signInWithPassword({
          email,
          password,
        })
        if (authError) {
          if (
            ['invalid_credentials', 'email_not_confirmed', 'user_banned'].includes(authError.code ?? '')
          ) {
            setApiFailureReporting(authError, 'expected')
          }
          throw authError
        }
        beginSignIn(signedIn?.user?.id ?? null)
        await refresh()
        captureTelemetryEvent('auth_completed', { result: 'signed_in' })
      } catch (err) {
        if (!mountedRef.current) return
        setError(loginErrorMessage(err))
        captureTelemetryEvent('auth_failed', { error_code: 'sign_in_failed' })
        if (!getApiFailureReporting(err)) captureTelemetryError(err, 'sign_in_failed')
        throw err
      }
    },
    [refresh, beginSignIn]
  )

  const logout = useCallback(async () => {
    accountIdRef.current = null
    clearProfile('unauthed')
    bumpAuthEpoch()
    if (isLocalAppMode()) {
      try {
        await userClient.post('/auth/logout')
      } catch {}
    }
    try {
      await getSupabaseClient().auth.signOut()
    } catch {}
    if (mountedRef.current) setError(null)
  }, [bumpAuthEpoch, clearProfile])

  const updateProfile = useCallback(
    async (profile: UserProfileUpdate) => {
      const owner = accountIdRef.current
      setError(null)
      try {
        const data = toUserMe(
          await userClient.patch<UserMeResponse>('/auth/me', {
            username: profile.username,
            display_name: profile.displayName,
            avatar_url: profile.avatarUrl,
            timezone: profile.timezone,
          })
        )
        if (mountedRef.current && owner === accountIdRef.current && data.id === owner) {
          bumpAuthEpoch()
          applyRefreshSuccess(data)
        }
        return data
      } catch (err) {
        if (mountedRef.current && owner === accountIdRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to update profile')
        }
        throw err
      }
    },
    [bumpAuthEpoch, applyRefreshSuccess]
  )

  const uploadAvatar = useCallback(
    async (file: File) => {
      const owner = accountIdRef.current
      setError(null)
      try {
        const body = new FormData()
        body.append('file', file)
        const data = toUserMe(await userClient.postForm<UserMeResponse>('/auth/me/avatar', body))
        if (mountedRef.current && owner === accountIdRef.current && data.id === owner) {
          bumpAuthEpoch()
          applyRefreshSuccess(data)
        }
        return data
      } catch (err) {
        if (mountedRef.current && owner === accountIdRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to upload avatar')
        }
        throw err
      }
    },
    [bumpAuthEpoch, applyRefreshSuccess]
  )

  const value = useMemo(
    () => ({ status, me, error, login, logout, updateProfile, uploadAvatar, refresh }),
    [status, me, error, login, logout, updateProfile, uploadAvatar, refresh]
  )

  return <UserAuthContext.Provider value={value}>{children}</UserAuthContext.Provider>
}

export function useUserAuth() {
  const ctx = useContext(UserAuthContext)
  if (!ctx) throw new Error('useUserAuth must be used inside UserAuthProvider')
  return ctx
}
