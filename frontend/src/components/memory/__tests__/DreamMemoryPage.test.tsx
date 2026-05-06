import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { DreamMemoryPage } from '@/pages/DreamMemoryPage'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch

const USER = {
  authenticated: true,
  id: '11111111-1111-1111-1111-111111111111',
  username: 'alice',
  display_name: 'Alice',
  avatar_url: null,
  is_admin: false,
}

const PROFILE = {
  id: '22222222-2222-2222-2222-222222222222',
  user_id: USER.id,
  memory_type: 'user_profile',
  title: 'Alice profile',
  body: 'Prefers conservative cash buffers.',
  source: 'consolidation',
  source_session_id: null,
  confidence: 0.86,
  superseded_by: null,
  last_referenced_at: null,
  created_at: '2026-05-01T09:00:00Z',
  updated_at: '2026-05-05T09:00:00Z',
}

const RUN = {
  id: '33333333-3333-3333-3333-333333333333',
  user_id: USER.id,
  trigger: 'loop',
  force: false,
  retry_of_run_id: null,
  status: 'applied',
  current_phase: 'complete',
  gate_status: 'ok',
  gate_detail: null,
  sessions_since_last: 5,
  inventory_size: 1,
  profile_candidate_count: 2,
  ops_proposed: 1,
  ops_applied: 1,
  deleted_ids: [],
  superseded_ids: [],
  rewritten_ids: [PROFILE.id],
  validated_ops: [],
  usage: {},
  error: null,
  cancel_requested_at: null,
  cancel_reason: null,
  started_at: '2026-05-05T09:00:00Z',
  completed_at: '2026-05-05T09:01:00Z',
  created_at: '2026-05-05T09:00:00Z',
  updated_at: '2026-05-05T09:01:00Z',
}

function renderPage() {
  return renderWithClient(
    <MemoryRouter>
      <UserAuthProvider>
        <DreamMemoryPage />
      </UserAuthProvider>
    </MemoryRouter>
  )
}

function baseRoutes(extra: Parameters<typeof makeFetchRouter>[0] = []) {
  return [
    {
      match: (url: string) => url.endsWith('/auth/me'),
      handler: () => jsonResponse(200, USER),
    },
    {
      match: (url: string, init?: RequestInit) =>
        url.includes('/memory/dream/status') && (init?.method ?? 'GET') === 'GET',
      handler: () =>
        jsonResponse(200, {
          user_id: USER.id,
          enabled: true,
          mode: 'reasoning',
          mode_options: ['fast', 'reasoning', 'gemini', 'gemini-thinking'],
          provider: 'xai',
          provider_model: 'grok-4.3-latest',
          model: 'dream-model',
          min_hours: 24,
          min_sessions: 5,
          loop_interval_seconds: 3600,
          last_consolidated_at: '2026-05-05T09:00:00Z',
          next_eligible_at: '2026-05-06T09:00:00Z',
          gate_status: 'too_soon',
          gate_detail: 'elapsed_hours=1.0 min=24.0',
          sessions_since_last: 3,
          inventory_size: 1,
          profile_candidate_count: 2,
          pending_signal_count: 7,
          pending_candidate_count: 2,
        }),
    },
    {
      match: (url: string) => url.includes('/memory/dream/runs') && url.includes('status=active'),
      handler: () => jsonResponse(200, { user_id: USER.id, count: 0, runs: [] }),
    },
    {
      match: (url: string) => url.includes('/memory/dream/runs') && url.includes('limit=12'),
      handler: () => jsonResponse(200, { user_id: USER.id, count: 1, runs: [RUN] }),
    },
    ...extra,
  ]
}

describe('DreamMemoryPage', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('renders the latest user_profile and right-side Dream status', async () => {
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url) => url.includes('/memory/curated') && url.includes('memory_type=user_profile'),
        handler: () =>
          jsonResponse(200, {
            user_id: USER.id,
            memory_type: 'user_profile',
            count: 1,
            memories: [PROFILE],
          }),
      },
    ])

    renderPage()

    expect(await screen.findByDisplayValue('Alice profile')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByTestId('dream-profile-body')).toHaveTextContent(
        'Prefers conservative cash buffers.'
      )
    )
    expect(await screen.findByTestId('dream-status-panel')).toHaveTextContent('Pending signals')
    expect(screen.getByTestId('dream-run-history')).toHaveTextContent('Dream')
    expect(screen.queryByText('Memory manager')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-profile-save')).not.toBeInTheDocument()
    expect(screen.getByTestId(`dream-history-row-${RUN.id}`)).toHaveAttribute(
      'href',
      `/memory/dream/runs/${RUN.id}`
    )
  })

  it('saves inline edits through supersede', async () => {
    let patchBody: unknown = null
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url) => url.includes('/memory/curated') && url.includes('memory_type=user_profile'),
        handler: () =>
          jsonResponse(200, {
            user_id: USER.id,
            memory_type: 'user_profile',
            count: 1,
            memories: [PROFILE],
          }),
      },
      {
        match: (url, init) =>
          url.includes(`/memory/curated/${PROFILE.id}`) && init?.method === 'PATCH',
        handler: async (_url, init) => {
          patchBody = JSON.parse(String(init?.body))
          return jsonResponse(200, {
            old_id: PROFILE.id,
            new: { ...PROFILE, id: '44444444-4444-4444-4444-444444444444' },
          })
        },
      },
    ])

    renderPage()

    const title = await screen.findByTestId('dream-profile-title')
    fireEvent.change(title, { target: { value: 'Alice Dream profile' } })

    await waitFor(
      () => {
        expect(patchBody).toMatchObject({
          new_title: 'Alice Dream profile',
        })
        expect((patchBody as { new_body?: string } | null)?.new_body).toContain(
          'Prefers conservative cash buffers.'
        )
      },
      { timeout: 2000 }
    )
  })

  it('creates a user_profile when none exists', async () => {
    let postBody: unknown = null
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url) => url.includes('/memory/curated') && url.includes('memory_type=user_profile'),
        handler: () =>
          jsonResponse(200, {
            user_id: USER.id,
            memory_type: 'user_profile',
            count: 0,
            memories: [],
          }),
      },
      {
        match: (url, init) => url.endsWith('/memory/curated') && init?.method === 'POST',
        handler: async (_url, init) => {
          postBody = JSON.parse(String(init?.body))
          return jsonResponse(200, { memory: PROFILE })
        },
      },
    ])

    renderPage()

    const body = await screen.findByTestId('dream-profile-body')
    body.textContent = 'Initial profile.'
    fireEvent.input(body)

    await waitFor(
      () => {
        expect(postBody).toMatchObject({
          memory_type: 'user_profile',
          title: 'User profile',
          body: 'Initial profile.',
        })
      },
      { timeout: 2000 }
    )
  })

  it('starts a forced Dream run from Run now', async () => {
    let runUrl = ''
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes([
        {
          match: (url, init) => url.includes('/memory/dream/runs') && init?.method === 'POST',
          handler: (url) => {
            runUrl = url
            return jsonResponse(200, {
              run: { ...RUN, id: '55555555-5555-5555-5555-555555555555' },
            })
          },
        },
      ]),
      {
        match: (url) => url.includes('/memory/curated') && url.includes('memory_type=user_profile'),
        handler: () =>
          jsonResponse(200, {
            user_id: USER.id,
            memory_type: 'user_profile',
            count: 1,
            memories: [PROFILE],
          }),
      },
    ])

    renderPage()

    fireEvent.click(await screen.findByTestId('dream-run-now'))

    await waitFor(() => expect(runUrl).toContain('force=true'))
  })

  it('updates Dream model preference with chat model mode ids', async () => {
    let patchBody: unknown = null
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes([
        {
          match: (url, init) => url.includes('/memory/dream/status') && init?.method === 'PATCH',
          handler: async (_url, init) => {
            patchBody = JSON.parse(String(init?.body))
            return jsonResponse(200, {
              user_id: USER.id,
              mode: 'gemini',
              mode_options: ['fast', 'reasoning', 'gemini', 'gemini-thinking'],
              provider: 'gemini',
              provider_model: 'gemini-3-flash-preview',
              model: 'gemini-3-flash-preview',
            })
          },
        },
      ]),
      {
        match: (url) => url.includes('/memory/curated') && url.includes('memory_type=user_profile'),
        handler: () =>
          jsonResponse(200, {
            user_id: USER.id,
            memory_type: 'user_profile',
            count: 1,
            memories: [PROFILE],
          }),
      },
    ])

    renderPage()

    fireEvent.click(await screen.findByLabelText('Dream model'))
    fireEvent.click(await screen.findByText('Gemini 3 Flash'))

    await waitFor(() => expect(patchBody).toMatchObject({ mode: 'gemini' }))
  })
})
