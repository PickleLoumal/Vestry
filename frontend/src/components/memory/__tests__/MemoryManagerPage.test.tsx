import { Toaster } from '@/components/ui/sonner'
import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { MemorySettingsPage } from '@/pages/MemorySettingsPage'
import type { WikiCatalog, WikiOrganization } from '@/shared/api/generated/model'
import { focusManager } from '@tanstack/react-query'
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
  beforeEach(() => {
    USER.id = crypto.randomUUID()
    Object.defineProperty(HTMLElement.prototype, 'animate', {
      configurable: true,
      value: vi.fn(() => ({ cancel: vi.fn() })),
    })
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }))
    )
  })

  afterEach(() => {
    toast.dismiss()
    cleanup()
    globalThis.fetch = ORIGINAL_FETCH
    focusManager.setFocused(undefined)
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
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

  it.each(['completed', 'failed', 'cancelled', 'partial', 'request-failed', 'missing'] as const)(
    'keeps organization feedback in the page without toasts when %s',
    async (stage) => {
      let accept!: (response: Response) => void
      let organization: WikiOrganization | null = null
      let state: WikiCatalog['state'] = 'ready'
      globalThis.fetch = makeFetchRouter([
        {
          match: (url) => url.endsWith('/auth/me'),
          handler: () => jsonResponse(200, USER),
        },
        {
          match: (url, init) =>
            url.endsWith('/memory/knowledge/rebuild') && init?.method === 'POST',
          handler: () => new Promise<Response>((resolve) => { accept = resolve }),
        },
        {
          match: (url) => url.endsWith('/memory/knowledge'),
          handler: () => jsonResponse(200, {
            state,
            organization,
            learn_from_conversations: true,
            use_in_answers: true,
            pages: [],
          }),
        },
      ])
      const { client } = renderWithClient(
        <MemoryRouter initialEntries={['/settings/memory']}>
          <UserAuthProvider>
            <Toaster />
            <Link to="/chat">Switch page</Link>
            <Link to="/settings/memory">Memory settings</Link>
            <Routes>
              <Route path="/settings/memory" element={<MemorySettingsPage />} />
              <Route path="/chat" element={<h1>Chat</h1>} />
            </Routes>
          </UserAuthProvider>
        </MemoryRouter>
      )
      focusManager.setFocused(true)
      fireEvent.click(await screen.findByRole('button', { name: 'Organize memory' }))
      expect(screen.queryByRole('progressbar', { name: 'Memory organization' })).not.toBeInTheDocument()
      expect(await screen.findByText('Waiting to update')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Organize memory' })).toBeDisabled()
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(0)
      await waitFor(() => expect(accept).toBeDefined())

      if (stage === 'request-failed') {
        accept(jsonResponse(500, { detail: 'Organization unavailable' }))
        expect(await screen.findByRole('alert')).toHaveTextContent('Organization unavailable')
        expect(screen.getByRole('button', { name: 'Organize memory' })).toBeEnabled()
        expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(0)
        return
      }
      organization = {
        id: 'organization-run',
        progress: 25,
        stage: 'organizing',
        detail: 'Reading and updating memory files',
      }
      state = 'updating'
      accept(jsonResponse(202, { id: organization.id, progress: null, stage: 'queued' }))
      await waitFor(() =>
        expect(screen.getByRole('progressbar')).toHaveAttribute('value', '25')
      )
      expect(screen.getByRole('button', { name: 'Organize memory' })).toBeDisabled()
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(0)

      fireEvent.click(screen.getByRole('link', { name: 'Switch page' }))
      expect(screen.getByRole('heading', { name: 'Chat' })).toBeInTheDocument()
      expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(0)

      organization = stage === 'missing' ? null : {
        id: 'organization-run',
        progress: stage === 'completed' ? 100 : null,
        stage: stage === 'partial' ? 'failed' : stage,
        ...(stage === 'partial' ? {
          detail: 'Updated 1 topic; 1 still needs review',
          updated_topics: ['Research'],
          failed_topics: { 'domains/subscriptions': 'Unsupported claim' },
        } : {}),
      }
      state = stage === 'missing' ? 'empty' : stage === 'completed' ? 'ready' : 'failed'
      fireEvent.click(screen.getByRole('link', { name: 'Memory settings' }))
      await waitFor(() =>
        expect(client.getQueryData<WikiCatalog>(['memory-knowledge', USER.id])?.organization)
          .toEqual(organization)
      )
      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'Organize memory' })).toBeEnabled()
      )
      expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
      await act(() => client.invalidateQueries({ queryKey: ['memory-knowledge', USER.id] }))
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(0)
    }
  )
})
