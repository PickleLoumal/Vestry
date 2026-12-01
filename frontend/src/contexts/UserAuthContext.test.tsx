import { getApiFailureReporting } from '@/lib/apiFailureReporting'
import { captureTelemetryError, setTelemetryUser } from '@/lib/telemetry'
import { UserApiError } from '@/lib/userClient'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import { act, render, renderHook, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { UserAuthProvider, useUserAuth } from './UserAuthContext'

const supabaseAuthMocks = vi.hoisted(() => ({
  signInWithPassword: vi.fn(),
  signOut: vi.fn(),
  onAuthStateChange: vi.fn(),
}))

const getSupabaseAccessTokenMock = vi.hoisted(() => vi.fn())

const userClientMocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  postForm: vi.fn(),
  syncLocalSession: vi.fn(),
  onUserUnauthorized: vi.fn(
    (_handler: (detail: { url: string; requestStartedAt: number }) => void) => () => undefined
  ),
}))

vi.mock('@/lib/telemetry', () => ({
  setTelemetryUser: vi.fn(),
  captureTelemetryError: vi.fn(),
  captureTelemetryEvent: vi.fn(),
}))

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseClient: () => ({ auth: supabaseAuthMocks }),
  getSupabaseAccessToken: getSupabaseAccessTokenMock,
}))

vi.mock('@/lib/userClient', async () => {
  const actual = await vi.importActual<typeof import('@/lib/userClient')>('@/lib/userClient')
  return {
    UserApiError: actual.UserApiError,
    userClient: userClientMocks,
    onUserUnauthorized: userClientMocks.onUserUnauthorized,
  }
})

function Harness() {
  const auth = useUserAuth()
  return (
    <div>
      <span data-testid="status">{auth.status}</span>
      <span data-testid="email">{auth.me?.username ?? ''}</span>
      <span data-testid="timezone">{auth.me?.timezone ?? ''}</span>
      <span data-testid="dream-capability">
        {auth.me?.capabilities.dreamProfile ? 'enabled' : 'disabled'}
      </span>
      <button type="button" onClick={() => auth.login('j@example.test', 'secret-password')}>
        login
      </button>
      <button type="button" onClick={() => auth.logout()}>
        logout
      </button>
      <button type="button" onClick={() => auth.refresh()}>
        refresh
      </button>
      <button
        type="button"
        onClick={() =>
          auth.updateProfile({
            username: 'j@example.test',
            displayName: 'J',
            avatarUrl: null,
            timezone: 'America/New_York',
          })
        }
      >
        update profile
      </button>
    </div>
  )
}

function meResponse() {
  return {
    authenticated: true,
    id: 'auth-user-1',
    username: 'j@example.test',
    display_name: 'J',
    avatar_url: null,
    is_admin: false,
    timezone: 'Asia/Hong_Kong',
    expires_in_seconds: null,
    capabilities: {
      dream_profile: true,
    },
  }
}

function meResponseFor(id: string, username: string, displayName = username) {
  return {
    authenticated: true,
    id,
    username,
    display_name: displayName,
    avatar_url: null,
    is_admin: false,
    timezone: 'Asia/Hong_Kong',
    expires_in_seconds: null,
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

describe('UserAuthContext Supabase auth', () => {
  it('ignores an old request 401 after a new login but expires the current session on a new 401', async () => {
    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )
    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('authed'))
    const oldRequestStartedAt = performance.now()
    await act(async () => {
      screen.getByText('login').click()
    })
    const handler = userClientMocks.onUserUnauthorized.mock.calls.at(-1)![0]
    act(() => handler({ url: '/accounts', requestStartedAt: oldRequestStartedAt }))
    expect(screen.getByTestId('status').textContent).toBe('authed')
    act(() => handler({ url: '/accounts', requestStartedAt: performance.now() }))
    expect(screen.getByTestId('status').textContent).toBe('expired')
  })
  beforeEach(() => {
    vi.clearAllMocks()
    vi.unstubAllEnvs()
    window.sessionStorage.clear()
    supabaseAuthMocks.signInWithPassword.mockResolvedValue({ data: {}, error: null })
    supabaseAuthMocks.signOut.mockResolvedValue({ error: null })
    supabaseAuthMocks.onAuthStateChange.mockReturnValue({
      data: { subscription: { unsubscribe: vi.fn() } },
    })
    getSupabaseAccessTokenMock.mockResolvedValue('supabase-access-token')
    userClientMocks.get.mockResolvedValue(meResponse())
    userClientMocks.syncLocalSession.mockResolvedValue(meResponse())
  })

  it('signs in with Supabase email/password then hydrates the Railway profile', async () => {
    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('authed'))

    await act(async () => {
      screen.getByText('login').click()
    })

    expect(supabaseAuthMocks.signInWithPassword).toHaveBeenCalledWith({
      email: 'j@example.test',
      password: 'secret-password',
    })
    expect(userClientMocks.post).not.toHaveBeenCalledWith(
      '/auth/login',
      expect.anything(),
      expect.anything()
    )
    expect(screen.getByTestId('email').textContent).toBe('j@example.test')
    expect(screen.getByTestId('dream-capability')).toHaveTextContent('enabled')
    expect(setTelemetryUser).toHaveBeenLastCalledWith({
      id: 'auth-user-1',
      username: 'j@example.test',
      name: 'J',
    })
  })

  it.each([
    ['invalid_credentials', true],
    ['email_not_confirmed', true],
    ['user_banned', true],
    ['unexpected_failure', false],
  ])('preserves the login error and classifies provider code %s', async (code, expected) => {
    const failure = Object.assign(new Error(String(code)), { code })
    supabaseAuthMocks.signInWithPassword.mockResolvedValue({ error: failure })
    const { result } = renderHook(useUserAuth, { wrapper: UserAuthProvider })
    await waitFor(() => expect(result.current.status).toBe('authed'))
    await act(async () => {
      await expect(result.current.login('j@example.test', 'test')).rejects.toBe(failure)
    })
    expect(result.current.error).toBe(code)
    expect(getApiFailureReporting(failure)).toBe(expected ? 'expected' : undefined)
    expect(captureTelemetryError).toHaveBeenCalledTimes(expected ? 0 : 1)
  })

  it('bootstraps and clears the local session in local-app mode', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('authed'))

    expect(userClientMocks.syncLocalSession).toHaveBeenCalledTimes(1)
    expect(userClientMocks.get).not.toHaveBeenCalled()

    await act(async () => {
      screen.getByText('login').click()
    })

    expect(userClientMocks.syncLocalSession).toHaveBeenCalledTimes(2)

    await act(async () => {
      screen.getByText('logout').click()
    })

    expect(userClientMocks.post).toHaveBeenCalledWith('/auth/logout')
    expect(supabaseAuthMocks.signOut).toHaveBeenCalled()
    expect(setTelemetryUser).toHaveBeenLastCalledWith(null)
  })

  it('does not restore an unrelated cookie after an online exchange returns 401', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    userClientMocks.syncLocalSession.mockRejectedValue(
      new UserApiError(401, 'Supabase JWKS fetch failed', {
        detail: 'Supabase JWKS fetch failed',
      })
    )

    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('unauthed'))
    expect(userClientMocks.syncLocalSession).toHaveBeenCalledTimes(1)
    expect(userClientMocks.get).not.toHaveBeenCalled()
  })

  it('does not restore the previous local user after session exchange fails', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    userClientMocks.syncLocalSession.mockRejectedValue(
      new UserApiError(503, 'User session unavailable', {
        detail: 'User session unavailable',
      })
    )

    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('unauthed'))
    expect(userClientMocks.get).not.toHaveBeenCalled()
  })

  it('preserves the verified profile on a same-account 503 and clears it before a different account loads', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    const { result } = renderHook(useUserAuth, { wrapper: UserAuthProvider })
    await waitFor(() => expect(result.current.me?.id).toBe('auth-user-1'))
    const outage = new UserApiError(503, 'Supabase signing keys are unavailable', null)
    userClientMocks.syncLocalSession.mockRejectedValue(outage)
    await act(async () => { await result.current.refresh() })
    expect(result.current.status).toBe('authed')
    expect(result.current.me?.id).toBe('auth-user-1')
    const onAuth = supabaseAuthMocks.onAuthStateChange.mock.calls[0][0]
    await act(async () => { onAuth('SIGNED_IN', { user: { id: 'auth-user-2' } }) })
    expect(result.current.me).toBeNull()
    expect(result.current.status).toBe('unauthed')
    expect(result.current.error).toBe(outage.message)
    expect(() => getActiveProfileTimezone()).toThrow('missing a timezone')
    expect(setTelemetryUser).toHaveBeenLastCalledWith(null)
    userClientMocks.syncLocalSession.mockResolvedValueOnce(meResponse())
    await act(async () => { await result.current.refresh() })
    expect(result.current.me).toBeNull()
    userClientMocks.syncLocalSession.mockResolvedValueOnce(meResponseFor('auth-user-2', 'new@example.test'))
    await act(async () => { await result.current.refresh() })
    expect(result.current.me?.id).toBe('auth-user-2')
  })

  it('does not publish a delayed first-account profile write after signing in to another account', async () => {
    const { result } = renderHook(useUserAuth, { wrapper: UserAuthProvider })
    await waitFor(() => expect(result.current.me?.id).toBe('auth-user-1'))
    const pending = deferred<ReturnType<typeof meResponse>>()
    userClientMocks.postForm.mockReturnValueOnce(pending.promise)
    let avatar!: Promise<unknown>
    await act(async () => { avatar = result.current.uploadAvatar(new File(['x'], 'avatar.jpg')) })
    supabaseAuthMocks.signInWithPassword.mockResolvedValue({ data: { user: { id: 'auth-user-2' } }, error: null })
    userClientMocks.get.mockResolvedValue(meResponseFor('auth-user-2', 'next@example.test'))
    await act(async () => { await result.current.login('next@example.test', 'password') })
    await act(async () => { pending.resolve(meResponse()); await avatar })
    expect(result.current.me?.id).toBe('auth-user-2')
  })

  it('signs out through Supabase without calling the legacy cookie logout route', async () => {
    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('authed'))

    await act(async () => {
      screen.getByText('logout').click()
    })

    expect(supabaseAuthMocks.signOut).toHaveBeenCalled()
    expect(userClientMocks.post).not.toHaveBeenCalledWith(
      '/auth/logout',
      undefined,
      expect.anything()
    )
    expect(screen.getByTestId('status').textContent).toBe('unauthed')
  })

  it('does not let a stale in-flight profile refresh overwrite the newly signed-in user', async () => {
    const oldUserRefresh = deferred<ReturnType<typeof meResponseFor>>()
    userClientMocks.get
      .mockReturnValueOnce(oldUserRefresh.promise)
      .mockResolvedValueOnce(meResponseFor('auth-user-2', 'new@example.test', 'New User'))

    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )

    await act(async () => {
      screen.getByText('login').click()
    })

    await waitFor(() => expect(screen.getByTestId('email').textContent).toBe('new@example.test'))

    await act(async () => {
      oldUserRefresh.resolve(meResponseFor('auth-user-1', 'old@example.test', 'Old User'))
      await oldUserRefresh.promise
    })

    expect(screen.getByTestId('email').textContent).toBe('new@example.test')
  })

  it('does not let a stale refresh overwrite a saved profile timezone', async () => {
    const staleRefresh = deferred<ReturnType<typeof meResponse>>()
    userClientMocks.patch.mockResolvedValue({
      ...meResponse(),
      display_name: 'Updated name',
      timezone: 'America/New_York',
    })

    render(
      <UserAuthProvider>
        <Harness />
      </UserAuthProvider>
    )

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('authed'))
    userClientMocks.get.mockReturnValueOnce(staleRefresh.promise)

    await act(async () => {
      screen.getByText('refresh').click()
      screen.getByText('update profile').click()
    })

    await waitFor(() => expect(screen.getByTestId('timezone').textContent).toBe('America/New_York'))

    await act(async () => {
      staleRefresh.resolve(meResponse())
      await staleRefresh.promise
    })

    expect(screen.getByTestId('timezone').textContent).toBe('America/New_York')
    expect(getActiveProfileTimezone()).toBe('America/New_York')
    expect(setTelemetryUser).toHaveBeenLastCalledWith({
      id: 'auth-user-1',
      username: 'j@example.test',
      name: 'Updated name',
    })
  })
})
