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

const DREAM_PROFILE = {
  id: '22222222-2222-2222-2222-222222222222',
  user_id: USER.id,
  title: 'Alice financial profile',
  current_revision_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
  exists: true,
  sections: [
    {
      key: 'cashflow_profile',
      title: 'Cashflow Profile',
      content: 'Prefers conservative cash buffers.',
      order: 0,
    },
    {
      key: 'spending_pattern',
      title: 'Spending Pattern',
      content: '',
      order: 1,
    },
    {
      key: 'risk_constraint_profile',
      title: 'Risk/Constraint Profile',
      content: '',
      order: 2,
    },
    {
      key: 'goals_upcoming_events',
      title: 'Goals & Upcoming Events',
      content: '',
      order: 3,
    },
    {
      key: 'evidence_boundary',
      title: 'Evidence Boundary',
      content: '',
      order: 4,
    },
  ],
  rendered_markdown:
    '## Cashflow Profile\nPrefers conservative cash buffers.\n\n## Spending Pattern\n\n## Risk/Constraint Profile\n\n## Goals & Upcoming Events\n\n## Evidence Boundary\n',
  source: 'dream_run',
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
  rewritten_ids: [],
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

  it('renders the independent Dream profile and right-side Dream status', async () => {
    const requestedUrls: string[] = []
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url) => {
          requestedUrls.push(url)
          return url.includes('/memory/dream/profile')
        },
        handler: () => jsonResponse(200, DREAM_PROFILE),
      },
    ])

    renderPage()

    expect(await screen.findByDisplayValue('Alice financial profile')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByTestId('dream-profile-body')).toHaveTextContent(
        'Prefers conservative cash buffers.'
      )
    )
    expect(await screen.findByTestId('dream-status-panel')).toHaveTextContent('New evidence')
    expect(screen.getByTestId('dream-run-history')).toHaveTextContent('Dream')
    expect(screen.queryByText('Memory manager')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-profile-save')).not.toBeInTheDocument()
    expect(screen.getByTestId(`dream-history-row-${RUN.id}`)).toHaveAttribute(
      'href',
      `/memory/dream/runs/${RUN.id}`
    )
    expect(requestedUrls.some((url) => url.includes('/memory/curated'))).toBe(false)
  })

  it('does not autosave an unchanged Dream profile after initial load', async () => {
    let patchCount = 0
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile') && (init?.method ?? 'GET') === 'GET',
        handler: () => jsonResponse(200, DREAM_PROFILE),
      },
      {
        match: (url, init) => url.includes('/memory/dream/profile') && init?.method === 'PATCH',
        handler: () => {
          patchCount += 1
          return jsonResponse(200, DREAM_PROFILE)
        },
      },
    ])

    renderPage()

    expect(await screen.findByDisplayValue('Alice financial profile')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByTestId('dream-profile-body')).toHaveTextContent(
        'Prefers conservative cash buffers.'
      )
    )

    await new Promise((resolve) => window.setTimeout(resolve, 2100))

    expect(patchCount).toBe(0)
    expect(screen.queryByText('Saving...')).not.toBeInTheDocument()
    expect(screen.queryByText('Saved')).not.toBeInTheDocument()
  })

  it('saves inline edits through Dream profile section patches', async () => {
    let patchBody: unknown = null
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile') && (init?.method ?? 'GET') === 'GET',
        handler: () => jsonResponse(200, DREAM_PROFILE),
      },
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile') && init?.method === 'PATCH',
        handler: async (_url, init) => {
          patchBody = JSON.parse(String(init?.body))
          return jsonResponse(200, {
            ...DREAM_PROFILE,
            current_revision_id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
            title: 'Alice Dream profile',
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
          base_revision_id: DREAM_PROFILE.current_revision_id,
          title: 'Alice Dream profile',
        })
        expect((patchBody as { patches?: Array<{ key: string }> } | null)?.patches).toEqual([])
      },
      { timeout: 3500 }
    )
  })

  it('creates an independent Dream profile when none exists', async () => {
    let postBody: unknown = null
    const emptyProfile = {
      ...DREAM_PROFILE,
      id: null,
      exists: false,
      current_revision_id: null,
      title: 'Dream financial profile',
      sections: DREAM_PROFILE.sections.map((section) => ({ ...section, content: '' })),
      rendered_markdown:
        '## Cashflow Profile\n\n## Spending Pattern\n\n## Risk/Constraint Profile\n\n## Goals & Upcoming Events\n\n## Evidence Boundary\n',
    }
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile') && (init?.method ?? 'GET') === 'GET',
        handler: () => jsonResponse(200, emptyProfile),
      },
      {
        match: (url, init) => url.includes('/memory/dream/profile') && init?.method === 'PATCH',
        handler: async (_url, init) => {
          postBody = JSON.parse(String(init?.body))
          return jsonResponse(200, DREAM_PROFILE)
        },
      },
    ])

    renderPage()

    const body = await screen.findByTestId('dream-profile-body')
    body.textContent =
      '## Cashflow Profile\nInitial profile.\n\n## Spending Pattern\n\n## Risk/Constraint Profile\n\n## Goals & Upcoming Events\n\n## Evidence Boundary\n'
    fireEvent.input(body)

    await waitFor(
      () => {
        expect(postBody).toMatchObject({
          base_revision_id: null,
        })
        expect((postBody as { patches?: Array<{ key: string; content: string }> } | null)?.patches)
          .toContainEqual(
            expect.objectContaining({
              key: 'cashflow_profile',
              action: 'replace',
              content: 'Initial profile.',
            })
          )
      },
      { timeout: 3500 }
    )
  })

  it('blocks autosave when the edited document cannot be parsed into Dream sections', async () => {
    let patchCalled = false
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile') && (init?.method ?? 'GET') === 'GET',
        handler: () => jsonResponse(200, DREAM_PROFILE),
      },
      {
        match: (url, init) => url.includes('/memory/dream/profile') && init?.method === 'PATCH',
        handler: () => {
          patchCalled = true
          return jsonResponse(200, DREAM_PROFILE)
        },
      },
    ])

    renderPage()

    const body = await screen.findByTestId('dream-profile-body')
    body.textContent = 'Birthday: June 1'
    fireEvent.input(body)

    await waitFor(
      () => {
        expect(screen.getByText('Not saved')).toBeInTheDocument()
      },
      { timeout: 3500 }
    )
    expect(patchCalled).toBe(false)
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
        match: (url) => url.includes('/memory/dream/profile'),
        handler: () => jsonResponse(200, DREAM_PROFILE),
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
        match: (url) => url.includes('/memory/dream/profile'),
        handler: () => jsonResponse(200, DREAM_PROFILE),
      },
    ])

    renderPage()

    fireEvent.click(await screen.findByLabelText('Dream model'))
    fireEvent.click(await screen.findByText('Gemini 3 Flash'))

    await waitFor(() => expect(patchBody).toMatchObject({ mode: 'gemini' }))
  })
})
