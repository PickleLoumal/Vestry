/**
 * MemoryManagerPage smoke tests
 *
 * What we cover here:
 *   - "Empty user" landing copy renders before any user is selected.
 *   - The Create button is disabled with no user.
 *   - The dream button is rendered and disabled until a user + flag are set.
 *
 * We do NOT exercise the full combobox → list → dialog flow here because
 * Radix Popover's portalled DOM is fragile under jsdom. The list rendering
 * is covered indirectly by the dialog tests (they exercise `MemoryCard`)
 * and the curated-memory hooks are covered by the API contract on the
 * backend. Keeping this file focused on the wiring keeps it stable.
 */

import { AdminAuthProvider } from '@/contexts/AdminAuthContext'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch

const ME_PAYLOAD = {
  authenticated: true,
  via: 'cookie',
  expires_in_seconds: 1800,
  curated_enabled: true,
  dream_enabled: true,
}

const SAMPLE_LIST = {
  user_id: 'alice',
  memory_type: null,
  count: 1,
  memories: [
    {
      id: '33333333-3333-3333-3333-333333333333',
      user_id: 'alice',
      memory_type: 'user_profile',
      title: 'Risk tolerance',
      body: 'Conservative investor',
      source: 'agent',
      source_session_id: null,
      confidence: 0.8,
      superseded_by: null,
      last_referenced_at: null,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    },
  ],
}

function setupFetch() {
  globalThis.fetch = makeFetchRouter([
    {
      match: (url) => url.endsWith('/admin/auth/me'),
      handler: () => jsonResponse(200, ME_PAYLOAD),
    },
    {
      match: (url) => url.includes('/admin/memory/users'),
      handler: () =>
        jsonResponse(200, {
          users: [{ user_id: 'alice', count: 1, last_consolidated_at: null }],
        }),
    },
    {
      match: (url) => url.includes('/admin/memory/curated') && url.includes('user_id=alice'),
      handler: () => jsonResponse(200, SAMPLE_LIST),
    },
    // Catch-all for any other curated GETs while the user is empty.
    {
      match: (url) => url.includes('/admin/memory/curated'),
      handler: () => jsonResponse(200, { user_id: '', memory_type: null, count: 0, memories: [] }),
    },
  ])
}

describe('MemoryManagerPage', () => {
  beforeEach(() => {
    setupFetch()
  })
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('shows the empty-state until a user is selected', async () => {
    renderWithClient(
      <AdminAuthProvider>
        <MemoryManagerPage />
      </AdminAuthProvider>
    )
    expect(
      await screen.findByText(/Select a user above to view their curated memories/i)
    ).toBeInTheDocument()
    // Create button is disabled with no user.
    expect(screen.getByTestId('memory-create-open')).toBeDisabled()
  })

  it('renders the dream button (gated on no user) once auth resolves', async () => {
    renderWithClient(
      <AdminAuthProvider>
        <MemoryManagerPage />
      </AdminAuthProvider>
    )
    const dream = await screen.findByTestId('dream-run-button')
    // No user selected → disabled regardless of the flag.
    await waitFor(() => expect(dream).toBeDisabled())
  })

  it('runs manual Dream with force=true from the memory page button', async () => {
    let dreamUrl = ''
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/admin/auth/me'),
        handler: () =>
          jsonResponse(200, {
            ...ME_PAYLOAD,
            default_user_id: 'alice',
          }),
      },
      {
        match: (url) => url.includes('/admin/memory/users'),
        handler: () =>
          jsonResponse(200, {
            users: [{ user_id: 'alice', count: 1, last_consolidated_at: null }],
          }),
      },
      {
        match: (url) =>
          url.includes('/admin/memory/curated') && url.includes('user_id=alice'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
      {
        match: (url, init) =>
          url.includes('/admin/memory/dream') && init?.method === 'POST',
        handler: (url) => {
          dreamUrl = url
          return jsonResponse(200, {
            user_id: 'alice',
            status: 'no_op',
            reason: null,
            ops_proposed: 0,
            ops_applied: 0,
          })
        },
      },
    ])

    renderWithClient(
      <AdminAuthProvider>
        <MemoryManagerPage />
      </AdminAuthProvider>
    )

    const dream = await screen.findByTestId('dream-run-button')
    await waitFor(() => expect(dream).toBeEnabled())
    fireEvent.click(dream)

    await waitFor(() => {
      expect(dreamUrl).toContain('user_id=alice')
      expect(dreamUrl).toContain('force=true')
    })
  })
})
