import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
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
  timezone: 'Asia/Hong_Kong',
  capabilities: {
    curated_memory: true,
    dream_profile: true,
  },
}

const SAMPLE_LIST = {
  user_id: USER.id,
  memory_type: null,
  count: 2,
  memories: [
    {
      id: '33333333-3333-3333-3333-333333333333',
      user_id: USER.id,
      memory_type: 'user_profile',
      title: 'Risk tolerance',
      body: 'Conservative investor. Why: Better downside protection. How to apply: Use cautious assumptions.',
      source: 'agent_inline',
      source_session_id: null,
      confidence: 0.8,
      superseded_by: null,
      last_referenced_at: null,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    },
    {
      id: '44444444-4444-4444-4444-444444444444',
      user_id: USER.id,
      memory_type: 'feedback',
      title: 'Communication style',
      body: 'Keep responses concise',
      source: 'user_feedback',
      source_session_id: null,
      confidence: 1,
      superseded_by: null,
      last_referenced_at: null,
      created_at: '2026-01-02T00:00:00Z',
      updated_at: '2026-01-02T00:00:00Z',
    },
  ],
}

function renderPage() {
  return renderWithClient(
    <MemoryRouter>
      <UserAuthProvider>
        <MemoryManagerPage />
      </UserAuthProvider>
    </MemoryRouter>
  )
}

describe('MemoryManagerPage', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('renders current-user curated memories', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(200, USER),
      },
      {
        match: (url) => url.includes('/memory/curated'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
    ])

    renderPage()

    expect(screen.getByRole('heading', { level: 1, name: 'Memory' })).toBeInTheDocument()
    expect(
      screen.getByText('Review and manage the facts Vestry remembers about you.')
    ).toBeInTheDocument()
    expect(await screen.findByText('Risk tolerance')).toBeInTheDocument()
    expect(screen.getByTestId('memory-create-open')).toBeEnabled()
    expect(screen.queryByText('80%')).not.toBeInTheDocument()
    expect(screen.queryByText('agent_inline')).not.toBeInTheDocument()
  })

  it('opens a memory detail dialog from the card', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(200, USER),
      },
      {
        match: (url) => url.includes('/memory/curated'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
    ])

    renderPage()

    await userEvent.click(
      await screen.findByTestId('memory-card-33333333-3333-3333-3333-333333333333')
    )

    expect(screen.getByTestId('memory-detail-dialog')).toBeInTheDocument()
    const dialog = screen.getByRole('dialog', { name: 'Risk tolerance' })
    expect(dialog).toBeInTheDocument()
    expect(within(dialog).getByText('Why:')).toBeInTheDocument()
    expect(within(dialog).getByText('How to apply:')).toBeInTheDocument()
  })

  it('filters memory cards locally with the Skills-style chips', async () => {
    const calls: string[] = []
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: (url) => {
          calls.push(url)
          return jsonResponse(200, USER)
        },
      },
      {
        match: (url) => url.includes('/memory/curated'),
        handler: (url) => {
          calls.push(url)
          return jsonResponse(200, SAMPLE_LIST)
        },
      },
    ])

    renderPage()

    expect(await screen.findByText('Risk tolerance')).toBeInTheDocument()
    expect(screen.getByText('Communication style')).toBeInTheDocument()
    expect(calls.filter((url) => url.includes('/memory/curated'))).toHaveLength(1)

    await userEvent.click(screen.getByTestId('memory-filter-feedback'))

    expect(screen.queryByText('Risk tolerance')).not.toBeInTheDocument()
    expect(screen.getByText('Communication style')).toBeInTheDocument()
    expect(calls.filter((url) => url.includes('/memory/curated'))).toHaveLength(1)
  })

  it('links to the standalone Dream profile page instead of rendering the inspector', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(200, USER),
      },
      {
        match: (url) => url.includes('/memory/curated'),
        handler: () => jsonResponse(200, SAMPLE_LIST),
      },
    ])

    renderPage()

    const dreamLink = await screen.findByTestId('dream-profile-preview')
    expect(dreamLink).toHaveAttribute('href', '/settings/memory/dream')
    expect(screen.queryByTestId('dream-inspector')).not.toBeInTheDocument()
  })

  it('keeps the create button disabled without a user session', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(401, { detail: 'Missing or invalid user session' }),
      },
    ])

    renderPage()

    await waitFor(() => expect(screen.getByTestId('memory-create-open')).toBeDisabled())
  })
})
