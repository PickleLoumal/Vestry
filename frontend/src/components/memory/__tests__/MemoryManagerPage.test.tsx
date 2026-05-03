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
import type { DreamRunSummary } from '@/hooks/useCuratedMemory'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch
const ORIGINAL_MATCH_MEDIA = window.matchMedia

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

function makeDreamRun(overrides: Partial<DreamRunSummary> = {}): DreamRunSummary {
  return {
    id: '11111111-1111-1111-1111-111111111111',
    user_id: 'alice',
    trigger: 'manual',
    force: false,
    retry_of_run_id: null,
    status: 'queued',
    current_phase: 'queued',
    gate_status: null,
    gate_detail: null,
    sessions_since_last: 0,
    inventory_size: 1,
    profile_candidate_count: 0,
    ops_proposed: 0,
    ops_applied: 0,
    deleted_ids: [],
    superseded_ids: [],
    rewritten_ids: [],
    validated_ops: [],
    usage: {},
    error: null,
    cancel_requested_at: null,
    cancel_reason: null,
    started_at: null,
    completed_at: null,
    created_at: '2026-05-03T04:00:00Z',
    updated_at: '2026-05-03T04:00:00Z',
    ...overrides,
  }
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

function setNarrowScreen(matches: boolean) {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  })
}

describe('MemoryManagerPage', () => {
  beforeEach(() => {
    setupFetch()
  })
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      writable: true,
      value: ORIGINAL_MATCH_MEDIA,
    })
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

  it('runs manual Dream without force by default from the memory page button', async () => {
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
        match: (url) => url.includes('/admin/memory/curated') && url.includes('user_id=alice'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
      {
        match: (url, init) => url.includes('/admin/memory/dream/runs') && init?.method === 'POST',
        handler: (url) => {
          dreamUrl = url
          return jsonResponse(200, {
            run: makeDreamRun({ status: 'queued', current_phase: 'queued' }),
          })
        },
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 0, runs: [] }),
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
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
      expect(dreamUrl).not.toContain('force=true')
    })
    expect(screen.queryByRole('dialog', { name: /Dream inspector/i })).not.toBeInTheDocument()
  })

  it('opens only one subscribing Dream inspector in the mobile dialog', async () => {
    setNarrowScreen(true)
    const run = makeDreamRun({ status: 'running', current_phase: 'llm' })
    let eventStreamCount = 0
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
        match: (url) => url.includes('/admin/memory/curated') && url.includes('user_id=alice'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('status=active'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [run] }),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('limit=12'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [run] }),
      },
      {
        match: (url) => url.includes(`/admin/memory/dream/runs/${run.id}/events`),
        handler: () => {
          eventStreamCount += 1
          return new Response(
            [
              'event: dream_run_event',
              `data: ${JSON.stringify({
                run_id: run.id,
                seq: 1,
                event: 'gate_checked',
                phase: 'gate',
                message: 'Gate checked',
                payload: {},
                created_at: '2026-05-03T04:00:01Z',
              })}`,
              '',
              '',
            ].join('\n'),
            { headers: { 'content-type': 'text/event-stream' } }
          )
        },
      },
      {
        match: (url) => url.endsWith(`/admin/memory/dream/runs/${run.id}`),
        handler: () => jsonResponse(200, { run }),
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
      },
    ])

    renderWithClient(
      <AdminAuthProvider>
        <MemoryManagerPage />
      </AdminAuthProvider>
    )

    fireEvent.click(await screen.findByTestId('dream-inspector-mobile-open'))

    expect(await screen.findByText('gate_checked')).toBeInTheDocument()
    await waitFor(() => expect(eventStreamCount).toBe(1))
    expect(screen.getAllByTestId('dream-inspector')).toHaveLength(1)
  })

  it('offers Run anyway after an advisory gate skip', async () => {
    const dreamUrls: string[] = []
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
        match: (url) => url.includes('/admin/memory/curated') && url.includes('user_id=alice'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
      {
        match: (url, init) => url.includes('/admin/memory/dream/runs') && init?.method === 'POST',
        handler: (url) => {
          dreamUrls.push(url)
          const force = url.includes('force=true')
          return jsonResponse(200, {
            run: makeDreamRun({
              force,
              status: force ? 'queued' : 'completed',
              current_phase: force ? 'queued' : 'gate',
              gate_status: force ? 'passed' : 'skipped',
              gate_detail: force ? null : 'too_soon',
            }),
          })
        },
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 0, runs: [] }),
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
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

    const runAnyway = await screen.findByTestId('dream-run-anyway-inline')
    fireEvent.click(runAnyway)

    await waitFor(() => {
      expect(dreamUrls).toHaveLength(2)
      expect(dreamUrls[0]).not.toContain('force=true')
      expect(dreamUrls[1]).toContain('force=true')
    })
  })

  it('opens the memory history dialog from Dream affected memory links', async () => {
    const run = makeDreamRun({
      status: 'completed',
      current_phase: 'completed',
      rewritten_ids: ['33333333-3333-3333-3333-333333333333'],
    })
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
          url.includes('/admin/memory/curated') &&
          url.includes('/history') &&
          url.includes('33333333-3333-3333-3333-333333333333'),
        handler: () =>
          jsonResponse(200, {
            memory_id: '33333333-3333-3333-3333-333333333333',
            chain: SAMPLE_LIST.memories,
          }),
      },
      {
        match: (url) => url.includes('/admin/memory/curated') && url.includes('user_id=alice'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('status=active'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 0, runs: [] }),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('limit=12'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [run] }),
      },
      {
        match: (url) => url.endsWith(`/admin/memory/dream/runs/${run.id}`),
        handler: () => jsonResponse(200, { run }),
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
      },
    ])

    renderWithClient(
      <AdminAuthProvider>
        <MemoryManagerPage />
      </AdminAuthProvider>
    )

    fireEvent.click(await screen.findByTestId(`dream-history-row-${run.id}`))
    fireEvent.click(
      await screen.findByTestId('dream-affected-memory-33333333-3333-3333-3333-333333333333')
    )

    expect(await screen.findByTestId('memory-history-dialog')).toBeInTheDocument()
  })
})
