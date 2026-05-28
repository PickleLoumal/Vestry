import { getSupabaseClient } from '@/lib/supabaseClient'
import { UserApiError, onUserUnauthorized, userClient } from '@/lib/userClient'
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
  expiresInSeconds?: number | null
}

export interface UserProfileUpdate {
  username: string
  displayName?: string | null
  avatarUrl?: string | null
}

interface UserMeResponse {
  authenticated: boolean
  id: string
  username: string
  display_name?: string | null
  avatar_url?: string | null
  is_admin: boolean
  expires_in_seconds?: number | null
}

function toUserMe(response: UserMeResponse): UserMe {
  return {
    authenticated: response.authenticated,
    id: response.id,
    username: response.username,
    displayName: response.display_name,
    avatarUrl: response.avatar_url,
    isAdmin: response.is_admin,
    expiresInSeconds: response.expires_in_seconds,
  }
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
  const mountedRef = useRef(true)
  // De-duplicates concurrent /auth/me calls so React StrictMode double-mounts,
  // multiple effects, and Supabase auth events all share a single in-flight
  // request. Across a high-RTT link (us-west-2) this collapses ~10 redundant
  // round-trips on first load into one.
  const inflightRef = useRef<Promise<void> | null>(null)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const refresh = useCallback(async () => {
    if (inflightRef.current) return inflightRef.current
    const promise = (async () => {
      try {
        const data = toUserMe(
          await userClient.get<UserMeResponse>('/auth/me', { silentOn401: true })
        )
        if (!mountedRef.current) return
        setMe(data)
        setStatus(data.authenticated ? 'authed' : 'unauthed')
        setError(null)
      } catch (err) {
        if (!mountedRef.current) return
        if (err instanceof UserApiError && err.status === 401) {
          setMe(null)
          setStatus('unauthed')
          setError(null)
          return
        }
        setStatus((current) => (current === 'loading' ? 'unauthed' : current))
        setError(err instanceof Error ? err.message : 'Failed to load user session')
      }
    })()
    inflightRef.current = promise
    try {
      await promise
    } finally {
      inflightRef.current = null
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    let unsubscribe: (() => void) | undefined
    try {
      const { data } = getSupabaseClient().auth.onAuthStateChange((event) => {
        if (!mountedRef.current) return
        if (event === 'SIGNED_OUT') {
          setMe(null)
          setStatus('unauthed')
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
  }, [refresh])

  useEffect(() => {
    return onUserUnauthorized(() => {
      if (!mountedRef.current) return
      setMe(null)
      setStatus('expired')
    })
  }, [])

  const login = useCallback(
    async (email: string, password: string) => {
      setError(null)
      try {
        const { error: authError } = await getSupabaseClient().auth.signInWithPassword({
          email,
          password,
        })
        if (authError) throw authError
        await refresh()
      } catch (err) {
        if (!mountedRef.current) return
        const message =
          err instanceof UserApiError
            ? err.status === 401
              ? 'Invalid email or password.'
              : err.status === 429
                ? 'Too many login attempts. Try again in a minute.'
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
      await getSupabaseClient().auth.signOut()
    } catch {}
    if (!mountedRef.current) return
    setMe(null)
    setStatus('unauthed')
    setError(null)
  }, [])

  const updateProfile = useCallback(async (profile: UserProfileUpdate) => {
    setError(null)
    try {
      const data = toUserMe(
        await userClient.patch<UserMeResponse>('/auth/me', {
          username: profile.username,
          display_name: profile.displayName,
          avatar_url: profile.avatarUrl,
        })
      )
      if (mountedRef.current) {
        setMe(data)
        setStatus('authed')
      }
      return data
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : 'Failed to update profile')
      }
      throw err
    }
  }, [])

  const uploadAvatar = useCallback(async (file: File) => {
    setError(null)
    try {
      const body = new FormData()
      body.append('file', file)
      const data = toUserMe(await userClient.postForm<UserMeResponse>('/auth/me/avatar', body))
      if (mountedRef.current) {
        setMe(data)
        setStatus('authed')
      }
      return data
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : 'Failed to upload avatar')
      }
      throw err
    }
  }, [])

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
