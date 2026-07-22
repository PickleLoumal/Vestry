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
  timezone: 'Asia/Hong_Kong',
}

const DREAM_PROFILE = {
  id: '22222222-2222-2222-2222-222222222222',
  user_id: USER.id,
  title: 'Alice financial profile',
  current_revision_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
  current_revision_no: 3,
  exists: true,
  content_markdown:
    '## Cashflow Profile\nPrefers conservative cash buffers.\n\n## Spending Pattern\n\n## Risk/Constraint Profile\n\n## Goals & Upcoming Events\n\n## Evidence Boundary\n',
  source: 'dream_run',
  created_at: '2026-05-01T09:00:00Z',
  updated_at: '2026-05-05T09:00:00Z',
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
        url.includes('/memory/dream/profile/read-state') && init?.method === 'PUT',
      handler: () =>
        jsonResponse(200, {
          user_id: USER.id,
          exists: true,
          current_revision_id: DREAM_PROFILE.current_revision_id,
          current_revision_no: DREAM_PROFILE.current_revision_no,
          last_seen_revision_id: DREAM_PROFILE.current_revision_id,
          last_seen_revision_no: DREAM_PROFILE.current_revision_no,
          has_unseen_changes: false,
          updated_at: DREAM_PROFILE.updated_at,
        }),
    },
    ...extra,
  ]
}

describe('DreamMemoryPage', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('keeps Dream profile editing and points runtime controls to Automations', async () => {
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
    expect(screen.getByRole('heading', { name: 'Cashflow Profile' })).toBeInTheDocument()
    expect(screen.getByTestId('dream-profile-body')).not.toHaveTextContent('## Cashflow Profile')
    expect(screen.queryByText('Dream now runs through Automations')).not.toBeInTheDocument()
    expect(screen.getByTestId('dream-automation-link')).toHaveAttribute('href', '/automations')
    expect(screen.queryByText('Memory manager')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-profile-save')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-run-now')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-run-history')).not.toBeInTheDocument()
    expect(requestedUrls.some((url) => url.includes('/memory/curated'))).toBe(false)
    expect(requestedUrls.some((url) => url.includes('/memory/dream/runs'))).toBe(false)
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

  it('preserves the complete Markdown document when profile metadata changes', async () => {
    let patchBody: unknown = null
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile') && (init?.method ?? 'GET') === 'GET',
        handler: () => jsonResponse(200, DREAM_PROFILE),
      },
      {
        match: (url, init) => url.includes('/memory/dream/profile') && init?.method === 'PATCH',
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
          content_markdown: DREAM_PROFILE.content_markdown.trim(),
        })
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
      content_markdown: '',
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

    const title = await screen.findByTestId('dream-profile-title')
    fireEvent.change(title, { target: { value: 'My first Dream profile' } })

    await waitFor(
      () => {
        expect(postBody).toMatchObject({
          base_revision_id: null,
          content_markdown: '',
        })
      },
      { timeout: 3500 }
    )
  })

  it('accepts a document without any predefined headings', async () => {
    let patchCalled = false
    const headinglessProfile = {
      ...DREAM_PROFILE,
      content_markdown: 'Birthday: June 1',
    }
    globalThis.fetch = makeFetchRouter([
      ...baseRoutes(),
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile') && (init?.method ?? 'GET') === 'GET',
        handler: () => jsonResponse(200, headinglessProfile),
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

    await screen.findByDisplayValue('Alice financial profile')
    expect(screen.getByTestId('dream-profile-body')).toHaveTextContent('Birthday: June 1')
    fireEvent.change(screen.getByTestId('dream-profile-title'), {
      target: { value: 'Headingless profile' },
    })

    await waitFor(() => expect(patchCalled).toBe(true), { timeout: 3500 })
  })
})
