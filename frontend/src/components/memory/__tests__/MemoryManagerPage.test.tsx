import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { screen } from '@testing-library/react'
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
    dream_profile: true,
  },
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

  it('links to the standalone Dream profile page instead of rendering the inspector', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(200, USER),
      },
      {
        match: (url) => url.includes('/memory/dream/profile'),
        handler: () =>
          jsonResponse(200, {
            user_id: USER.id,
            exists: false,
            content_markdown: '',
            title: 'Dream financial profile',
          }),
      },
      {
        match: (url) => url.includes('/memory/file'),
        handler: () => jsonResponse(404, { detail: 'No memories yet' }),
      },
    ])

    renderPage()

    const dreamLink = await screen.findByTestId('dream-profile-preview')
    expect(dreamLink).toHaveAttribute('href', '/settings/memory/dream')
    expect(screen.queryByTestId('dream-inspector')).not.toBeInTheDocument()
  })
})
