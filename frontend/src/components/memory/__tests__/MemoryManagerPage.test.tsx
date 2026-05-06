import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { screen, waitFor } from '@testing-library/react'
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

const SAMPLE_LIST = {
  user_id: USER.id,
  memory_type: null,
  count: 1,
  memories: [
    {
      id: '33333333-3333-3333-3333-333333333333',
      user_id: USER.id,
      memory_type: 'user_profile',
      title: 'Risk tolerance',
      body: 'Conservative investor',
      source: 'agent_inline',
      source_session_id: null,
      confidence: 0.8,
      superseded_by: null,
      last_referenced_at: null,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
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

    expect(await screen.findByText('Risk tolerance')).toBeInTheDocument()
    expect(screen.getByTestId('memory-create-open')).toBeEnabled()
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

    const dreamLink = await screen.findByTestId('dream-page-link')
    expect(dreamLink).toHaveAttribute('href', '/memory/dream')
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
