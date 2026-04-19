import { AdminAuthProvider } from '@/contexts/AdminAuthContext'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RequireAdmin } from './RequireAdmin'

const ORIGINAL_FETCH = globalThis.fetch

function makeJsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

describe('RequireAdmin', () => {
  beforeEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('shows a skeleton while the auth probe is in flight', () => {
    // Stall fetch so we stay in `loading`.
    globalThis.fetch = vi.fn(
      () => new Promise(() => undefined)
    ) as unknown as typeof globalThis.fetch
    render(
      <AdminAuthProvider>
        <RequireAdmin>
          <div>secret</div>
        </RequireAdmin>
      </AdminAuthProvider>
    )
    expect(screen.getByTestId('admin-auth-loading')).toBeInTheDocument()
    expect(screen.queryByText('secret')).not.toBeInTheDocument()
  })

  it('renders the inline login card when unauthed', async () => {
    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse(401, { detail: 'nope' })
    ) as unknown as typeof globalThis.fetch
    render(
      <AdminAuthProvider>
        <RequireAdmin>
          <div>secret</div>
        </RequireAdmin>
      </AdminAuthProvider>
    )
    expect(await screen.findByTestId('admin-login-card')).toBeInTheDocument()
    expect(screen.queryByText('secret')).not.toBeInTheDocument()
  })

  it('renders children after a successful login', async () => {
    let mePayload = {
      authenticated: false,
      curated_enabled: false,
      dream_enabled: false,
    } as Record<string, unknown>

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/admin/auth/me')) return makeJsonResponse(200, mePayload)
      if (url.endsWith('/admin/auth/login')) {
        mePayload = {
          authenticated: true,
          via: 'cookie',
          expires_in_seconds: 1800,
          curated_enabled: true,
          dream_enabled: true,
        }
        return makeJsonResponse(200, { ok: true })
      }
      throw new Error(`unexpected ${url}`)
    }) as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <RequireAdmin>
          <div>secret</div>
        </RequireAdmin>
      </AdminAuthProvider>
    )

    const tokenField = (await screen.findByTestId('admin-login-token')) as HTMLInputElement
    await act(async () => {
      // fireEvent.change goes through React's synthetic event system so the
      // controlled <Input> actually picks up the new value.
      fireEvent.change(tokenField, { target: { value: 'good-token' } })
    })
    const form = tokenField.closest('form')
    expect(form).not.toBeNull()
    await act(async () => {
      fireEvent.submit(form!)
    })

    expect(await screen.findByText('secret')).toBeInTheDocument()
  })

  it('shows the disabled-feature card when requireFlag is off', async () => {
    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse(200, {
        authenticated: true,
        via: 'cookie',
        expires_in_seconds: 1800,
        curated_enabled: false,
        dream_enabled: false,
      })
    ) as unknown as typeof globalThis.fetch

    render(
      <AdminAuthProvider>
        <RequireAdmin requireFlag="curated_enabled">
          <div>secret</div>
        </RequireAdmin>
      </AdminAuthProvider>
    )

    expect(await screen.findByTestId('admin-feature-disabled')).toBeInTheDocument()
    expect(screen.queryByText('secret')).not.toBeInTheDocument()
  })
})
