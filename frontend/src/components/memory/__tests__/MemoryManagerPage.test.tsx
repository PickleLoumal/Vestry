import { Toaster } from '@/components/ui/sonner'
import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { MemoryManagerPage } from '@/pages/MemoryManagerPage'
import { MemorySettingsPage } from '@/pages/MemorySettingsPage'
import type { WikiCatalog, WikiOrganization } from '@/shared/api/generated/model'
import { focusManager } from '@tanstack/react-query'
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryOrganizationToast } from '../MemoryOrganizationToast'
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

  it.each([
    ['completed', 'Memory organized', 'success'],
    ['failed', 'Could not organize memory', 'error'],
    ['cancelled', 'Memory organization stopped', 'error'],
    ['partial', 'Updated 1 topic; 1 still needs review', 'warning'],
    ['request-failed', 'Could not start memory organization', 'error'],
    ['missing', '', 'dismissed'],
  ] as const)(
    'keeps one toast across navigation until organization is %s',
    async (stage, message, type) => {
      const success = vi.spyOn(toast, 'success')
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
          handler: () =>
            new Promise<Response>((resolve) => {
              accept = resolve
            }),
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
        <MemoryRouter initialEntries={['/settings/memory']}>
          <UserAuthProvider>
            <Toaster />
            <MemoryOrganizationToast />
            <Link to="/chat">Switch page</Link>
            <Routes>
              <Route path="/settings/memory" element={<MemorySettingsPage />} />
              <Route path="/chat" element={<h1>Chat</h1>} />
            </Routes>
          </UserAuthProvider>
        </MemoryRouter>
      )
      focusManager.setFocused(true)
      const organize = await screen.findByRole('button', { name: 'Organize memory' })
      fireEvent.click(organize)
      const notification = (await screen.findByText('Organizing memory')).closest(
        '[data-sonner-toast]'
      ) as HTMLElement
      expect(within(notification).getByRole('progressbar')).toHaveClass('sr-only')
      expect(within(notification).getByRole('progressbar')).not.toHaveAttribute('value')
      expect(within(notification).getByText('Organizing memory')).toHaveClass('bg-clip-text')
      expect(notification.querySelector('span[aria-hidden="true"]')).toBeNull()
      expect(notification.querySelector('[data-description]')).toBeNull()
      expect(notification).not.toHaveTextContent('%')
      expect(notification).toHaveAttribute('data-type', 'loading')
      expect(notification.querySelector('[data-icon]')).toBeVisible()
      expect(notification.querySelector('[data-icon]')).not.toBeEmptyDOMElement()
      fireEvent.click(screen.getByRole('link', { name: 'Switch page' }))
      expect(screen.getByRole('heading', { name: 'Chat' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Organize memory' })).not.toBeInTheDocument()
      if (stage === 'request-failed') {
        accept(jsonResponse(500, { detail: 'Organization unavailable' }))
        await waitFor(() => expect(notification).toHaveAttribute('data-type', 'error'))
        expect(within(notification).getByText(message)).toBeInTheDocument()
        expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(1)
        return
      }
      organization = {
        id: 'organization-run',
        progress: null,
        stage: 'organizing',
        detail: 'Reading and updating memory files',
        commentary: '正在合并礼物规划中重复的偏好。',
      }
      state = 'updating'
      accept(jsonResponse(202, { id: organization.id, progress: null, stage: 'queued' }))
      await waitFor(() =>
        expect(
          client.getQueryData<WikiCatalog>(['memory-knowledge', USER.id])?.organization?.stage
        ).toBe('organizing')
      )
      await waitFor(() =>
        expect(within(notification).getByText('Reading and updating memory files')).toHaveClass(
          'bg-clip-text'
        )
      )
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(1)
      expect(success).not.toHaveBeenCalled()
      expect(within(notification).getByText('正在合并礼物规划中重复的偏好。')).toBeVisible()
      expect(
        within(notification)
          .getByText('正在合并礼物规划中重复的偏好。')
          .compareDocumentPosition(within(notification).getByText('Reading and updating memory files')) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy()

      organization = {
        id: 'organization-run',
        progress: null,
        stage: 'reviewing',
        detail: 'Reviewing sources for 3 updated topics',
      }
      await waitFor(
        () =>
          expect(
            client.getQueryData<WikiCatalog>(['memory-knowledge', USER.id])?.organization?.stage
          ).toBe('reviewing'),
        { timeout: 4000 }
      )
      await waitFor(() =>
        expect(
          within(notification).getByText('Reviewing sources for 3 updated topics')
        ).toHaveClass('bg-clip-text')
      )
      expect(within(notification).getByRole('progressbar')).not.toHaveAttribute('value')
      expect(notification.querySelector('span[aria-hidden="true"]')).toBeNull()
      expect(notification).toHaveAttribute('data-type', 'loading')
      expect(notification).not.toHaveTextContent('%')
      expect(within(notification).queryByText('正在合并礼物规划中重复的偏好。')).not.toBeInTheDocument()
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(1)
      expect(success).not.toHaveBeenCalled()

      if (stage === 'missing') {
        organization = null
        state = 'empty'
        await waitFor(() => expect(notification).not.toBeInTheDocument(), { timeout: 5000 })
        expect(success).not.toHaveBeenCalled()
        return
      }
      organization = {
        id: 'organization-run',
        progress: stage === 'completed' ? 100 : null,
        stage: stage === 'partial' ? 'failed' : stage,
        ...(stage === 'partial' ? {
          detail: 'Updated 1 topic; 1 still needs review',
          updated_topics: ['Research'],
          failed_topics: {'domains/subscriptions': 'Unsupported claim'},
        } : {}),
      }
      state = stage === 'completed' ? 'ready' : stage === 'partial' ? 'updating' : 'failed'
      await waitFor(() => expect(notification).toHaveAttribute('data-type', type), {
        timeout: 4000,
      })
      expect(within(notification).getByText(message)).toBeInTheDocument()
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(1)
      expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
      expect(notification.querySelector('span[aria-hidden="true"]')).toBeNull()
      await act(() => client.invalidateQueries({ queryKey: ['memory-knowledge', USER.id] }))
      expect(success).toHaveBeenCalledTimes(stage === 'completed' ? 1 : 0)
      expect(document.querySelectorAll('[data-sonner-toast]')).toHaveLength(1)
    }
  )
})
