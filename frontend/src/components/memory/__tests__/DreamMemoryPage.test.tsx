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
    expect(await screen.findByText('Dream now runs through Automations')).toBeInTheDocument()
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
        expect(
          (postBody as { patches?: Array<{ key: string; content: string }> } | null)?.patches
        ).toContainEqual(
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
})
