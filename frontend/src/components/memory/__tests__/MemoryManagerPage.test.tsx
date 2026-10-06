import { focusManager } from '@tanstack/react-query'
import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { MemorySettingsPage } from '@/pages/MemorySettingsPage'
import type { WikiCatalog, WikiOrganization } from '@/shared/api/generated/model'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { toast } from 'sonner'
import { afterEach, describe, expect, it, vi } from 'vitest'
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
    focusManager.setFocused(undefined)
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('loads connected topics from the knowledge catalog', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(200, USER),
      },
      {
        match: (url) => url.includes('/memory/knowledge'),
        handler: () =>
          jsonResponse(200, {
            state: 'ready',
            learn_from_conversations: true,
            use_in_answers: true,
            pages: [
              {
                id: 'projects/research',
                title: 'Research project',
                summary: 'A connected research topic',
                body: '# Research project\n\nCurrent project knowledge.',
                aliases: [],
                links: [],
                backlinks: [],
                sources: [],
                updated_at: '2026-10-04T00:00:00Z',
              },
            ],
          }),
      },
    ])

    renderPage()

    expect(await screen.findByRole('button', { name: /Research project/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Projects' })).toBeInTheDocument()
    expect(screen.queryByTestId('dream-profile-preview')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-inspector')).not.toBeInTheDocument()
  })

  it('polls the accepted organization and notifies only after publication completes', async () => {
    const success = vi.spyOn(toast, 'success')
    let organization: WikiOrganization | null = null
    let state: WikiCatalog['state'] = 'ready'
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(200, USER),
      },
      {
        match: (url, init) => url.endsWith('/memory/knowledge/rebuild') && init?.method === 'POST',
        handler: () => {
          organization = { id: 'organization-run', progress: 25, stage: 'organizing' }
          state = 'updating'
          return jsonResponse(202, { id: organization.id, progress: 0, stage: 'queued' })
        },
      },
      {
        match: (url) => url.endsWith('/memory/knowledge'),
        handler: () =>
          jsonResponse(200, {
            state,
            organization,
            learn_from_conversations: true,
            use_in_answers: true,
            pages: [],
          }),
      },
    ])
    const { client } = renderWithClient(
      <MemoryRouter>
        <UserAuthProvider>
          <MemorySettingsPage />
        </UserAuthProvider>
      </MemoryRouter>
    )
    focusManager.setFocused(true)
    const organize = await screen.findByRole('button', { name: 'Organize memory' })
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    fireEvent.click(organize)
    await waitFor(() =>
      expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '25')
    )
    expect(success).not.toHaveBeenCalled()

    organization = { id: 'organization-run', progress: 50, stage: 'reviewing' }
    await act(() => vi.advanceTimersByTimeAsync(2000))
    await waitFor(
      () => expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50'),
      { timeout: 4000 }
    )
    expect(success).not.toHaveBeenCalled()

    organization = { id: 'organization-run', progress: 100, stage: 'completed' }
    state = 'ready'
    await act(() => vi.advanceTimersByTimeAsync(2000))
    await waitFor(() => expect(success).toHaveBeenCalledExactlyOnceWith('Memory organized', expect.objectContaining({ icon: expect.anything() })), {
      timeout: 4000,
    })
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Organize memory' })).toBeEnabled()
    await act(() => client.invalidateQueries({ queryKey: ['memory-knowledge', USER.id] }))
    expect(success).toHaveBeenCalledTimes(1)
  })
})
