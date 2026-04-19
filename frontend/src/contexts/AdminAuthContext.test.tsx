import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AdminAuthProvider, useAdminAuth } from './AdminAuthContext'

const ORIGINAL_FETCH = globalThis.fetch

function makeJsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

function Probe() {
  const { status, me, error } = useAdminAuth()
  return (
    <div>
      <span data-testid="status">{status}</span>
      <span data-testid="curated">{me?.curated_enabled ? 'yes' : 'no'}</span>
      <span data-testid="dream">{me?.dream_enabled ? 'yes' : 'no'}</span>
      <span data-testid="error">{error ?? ''}</span>
    </div>
  )
}

function LoginButton({ token = 'good-token' }: { token?: string }) {
  const { login } = useAdminAuth()
  return (
    <button
      type="button"
      onClick={() => {
        // Swallow rejection here; the context surfaces failures via `error`.
        // Otherwise vitest flags an "unhandled rejection" for the negative case.
        login(token).catch(() => undefined)
      }}
    >
      login
    </button>
  )
}

function LogoutButton() {
  const { logout } = useAdminAuth()
  return (
    <button type="button" onClick={() => void logout()}>
      logout
    </button>
  )
}

describe('AdminAuthContext', () => {
  beforeEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('hydrates `me` and surfaces feature flags on mount when authed', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/admin/auth/me')) {
        return makeJsonResponse(200, {
          authenticated: true,
          via: 'cookie',
          expires_in_seconds: 3600,
          curated_enabled: true,
          dream_enabled: false,
        })
      }
      throw new Error(`unexpected fetch ${url}`)
    })
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <Probe />
      </AdminAuthProvider>
    )

    await screen.findByText('authed')
    expect(screen.getByTestId('curated').textContent).toBe('yes')
    expect(screen.getByTestId('dream').textContent).toBe('no')
  })

  it('marks status `unauthed` when /me returns 401', async () => {
    const fetchMock = vi.fn(async () => makeJsonResponse(401, { detail: 'not authenticated' }))
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <Probe />
      </AdminAuthProvider>
    )

    await screen.findByText('unauthed')
  })

  it('login() refreshes me and resets state to authed', async () => {
    let mePayload = {
      authenticated: false,
      curated_enabled: false,
      dream_enabled: false,
    } as Record<string, unknown>

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/admin/auth/login')) {
        expect(init.method).toBe('POST')
        // Server flips state on success; subsequent /me reflects it.
        mePayload = {
          authenticated: true,
          via: 'cookie',
          expires_in_seconds: 1800,
          curated_enabled: true,
          dream_enabled: true,
        }
        return new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        })
      }
      if (url.endsWith('/admin/auth/me')) {
        return makeJsonResponse(200, mePayload)
      }
      throw new Error(`unexpected fetch ${url}`)
    })
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <Probe />
        <LoginButton />
      </AdminAuthProvider>
    )

    await screen.findByText('unauthed')
    await act(async () => {
      screen.getByText('login').click()
    })
    await screen.findByText('authed')
    expect(screen.getByTestId('curated').textContent).toBe('yes')
    expect(screen.getByTestId('dream').textContent).toBe('yes')
  })

  it('login() with bad token sets error and stays unauthed', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/admin/auth/login')) {
        return makeJsonResponse(401, { detail: 'invalid token' })
      }
      if (url.endsWith('/admin/auth/me')) {
        return makeJsonResponse(401, { detail: 'not authenticated' })
      }
      throw new Error(`unexpected fetch ${url}`)
    })
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <Probe />
        <LoginButton token="bad" />
      </AdminAuthProvider>
    )

    await screen.findByText('unauthed')
    await act(async () => {
      screen.getByText('login').click()
    })
    expect(screen.getByTestId('error').textContent).toMatch(/invalid admin token/i)
    expect(screen.getByTestId('status').textContent).toBe('unauthed')
  })

  it('logout() clears state even when server call fails', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/admin/auth/me')) {
        return makeJsonResponse(200, {
          authenticated: true,
          via: 'cookie',
          expires_in_seconds: 1800,
          curated_enabled: true,
          dream_enabled: true,
        })
      }
      if (url.endsWith('/admin/auth/logout')) {
        return makeJsonResponse(500, { detail: 'boom' })
      }
      throw new Error(`unexpected fetch ${url}`)
    })
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <Probe />
        <LogoutButton />
      </AdminAuthProvider>
    )

    await screen.findByText('authed')
    await act(async () => {
      screen.getByText('logout').click()
    })
    await screen.findByText('unauthed')
    expect(screen.getByTestId('curated').textContent).toBe('no')
  })

  it('flips to `expired` when a downstream admin call broadcasts unauthorized', async () => {
    const fetchMock = vi.fn(async () =>
      makeJsonResponse(200, {
        authenticated: true,
        via: 'cookie',
        expires_in_seconds: 1800,
        curated_enabled: true,
        dream_enabled: true,
      })
    )
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <Probe />
      </AdminAuthProvider>
    )
    await screen.findByText('authed')

    await act(async () => {
      window.dispatchEvent(
        new CustomEvent('admin:unauthorized', {
          detail: { reason: 'expired', url: '/admin/memory/users' },
        })
      )
    })
    expect(screen.getByTestId('status').textContent).toBe('expired')
    expect(screen.getByTestId('curated').textContent).toBe('no')
  })
})
