import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { DreamMemoryPage } from '@/pages/DreamMemoryPage'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const setWorkerRenderOptions = vi.hoisted(() => vi.fn(() => Promise.resolve()))

vi.mock('@pierre/diffs/react', () => ({
  WorkerPoolContextProvider: ({
    children,
    highlighterOptions,
    poolOptions,
  }: {
    children: ReactNode
    highlighterOptions: { langs?: readonly string[]; lineDiffType?: string }
    poolOptions: { poolSize?: number }
  }) => (
    <div
      data-testid="pierre-worker-provider"
      data-languages={highlighterOptions.langs?.join(',')}
      data-line-diff-type={highlighterOptions.lineDiffType}
      data-pool-size={poolOptions.poolSize}
    >
      {children}
    </div>
  ),
  useWorkerPool: () => ({ setRenderOptions: setWorkerRenderOptions }),
  MultiFileDiff: ({
    oldFile,
    newFile,
  }: {
    oldFile: { contents: string }
    newFile: { contents: string }
  }) => (
    <div
      data-testid="pierre-diff"
      data-old-file={oldFile.contents}
      data-new-file={newFile.contents}
    />
  ),
}))

vi.mock('@pierre/diffs/worker/worker.js?worker', () => ({
  default: class MockDiffWorker {},
}))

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

function renderPage(initialEntry = '/settings/memory/dream') {
  return renderWithClient(
    <MemoryRouter initialEntries={[initialEntry]}>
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
    setWorkerRenderOptions.mockClear()
  })

  it('does not call Dream endpoints when the authenticated runtime does not advertise support', async () => {
    const requestedUrls: string[] = []
    globalThis.fetch = makeFetchRouter([
      {
        match: (url: string) => {
          requestedUrls.push(url)
          return url.endsWith('/auth/me')
        },
        handler: () =>
          jsonResponse(200, {
            ...USER,
            capabilities: {
              curated_memory: false,
              dream_profile: false,
            },
          }),
      },
    ])

    renderPage()

    expect(
      await screen.findByText('Dream profile is unavailable in this installation.')
    ).toBeInTheDocument()
    expect(requestedUrls.some((url) => url.includes('/memory/dream/'))).toBe(false)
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

    const title = await screen.findByTestId('dream-profile-title')
    expect(title).toHaveValue('Alice financial profile')
    expect(title).toHaveClass('vestry-type-display')
    await waitFor(() =>
      expect(screen.getByTestId('dream-profile-body')).toHaveTextContent(
        'Prefers conservative cash buffers.'
      )
    )
    expect(screen.getByRole('heading', { name: 'Cashflow Profile' })).toHaveClass('vestry-type-title')
    expect(screen.getByTestId('dream-profile-body')).not.toHaveTextContent('## Cashflow Profile')
    expect(screen.queryByText('Dream now runs through Automations')).not.toBeInTheDocument()
    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.getByTestId('dream-changes-toggle')).toHaveAccessibleName(
      'View Dream profile changes'
    )
    expect(screen.queryByText('Manage automation')).not.toBeInTheDocument()
    expect(screen.queryByText('Memory manager')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-profile-save')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-run-now')).not.toBeInTheDocument()
    expect(screen.queryByTestId('dream-run-history')).not.toBeInTheDocument()
    expect(requestedUrls.some((url) => url.includes('/memory/curated'))).toBe(false)
    expect(requestedUrls.some((url) => url.includes('/memory/dream/runs'))).toBe(false)
  })

  it('opens an unseen revision as a stable before-and-after diff before marking it seen', async () => {
    const requestedUrls: string[] = []
    let readStateUpdates = 0
    const previousRevisionId = '99999999-9999-9999-9999-999999999999'
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith('/auth/me'),
        handler: () => jsonResponse(200, USER),
      },
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile/read-state') && init?.method === 'PUT',
        handler: () => {
          readStateUpdates += 1
          return jsonResponse(200, {
            exists: true,
            current_revision_id: DREAM_PROFILE.current_revision_id,
            current_revision_no: DREAM_PROFILE.current_revision_no,
            last_seen_revision_id: DREAM_PROFILE.current_revision_id,
            last_seen_revision_no: DREAM_PROFILE.current_revision_no,
            has_unseen_changes: false,
            updated_at: DREAM_PROFILE.updated_at,
          })
        },
      },
      {
        match: (url, init) =>
          url.includes('/memory/dream/profile/status') && (init?.method ?? 'GET') === 'GET',
        handler: () =>
          jsonResponse(200, {
            exists: true,
            current_revision_id: DREAM_PROFILE.current_revision_id,
            current_revision_no: DREAM_PROFILE.current_revision_no,
            last_seen_revision_id: previousRevisionId,
            last_seen_revision_no: 2,
            has_unseen_changes: true,
            updated_at: DREAM_PROFILE.updated_at,
          }),
      },
      {
        match: (url, init) => {
          if (!url.includes('/memory/dream/profile/compare') || (init?.method ?? 'GET') !== 'GET') {
            return false
          }
          requestedUrls.push(url)
          return true
        },
        handler: () =>
          jsonResponse(200, {
            base: {
              revision_id: previousRevisionId,
              revision_no: 2,
              title: 'Alice financial profile',
              content_markdown: 'Keeps a moderate cash buffer.',
              created_at: '2026-05-04T09:00:00Z',
            },
            head: {
              revision_id: DREAM_PROFILE.current_revision_id,
              revision_no: DREAM_PROFILE.current_revision_no,
              title: DREAM_PROFILE.title,
              content_markdown: DREAM_PROFILE.content_markdown,
              created_at: DREAM_PROFILE.updated_at,
            },
          }),
      },
      {
        match: (url, init) =>
          url.endsWith('/memory/dream/profile') && (init?.method ?? 'GET') === 'GET',
        handler: () => jsonResponse(200, DREAM_PROFILE),
      },
    ])

    renderPage('/settings/memory/dream?view=changes')

    expect(await screen.findByTestId('dream-review-tab')).toHaveTextContent('Review')
    expect(screen.getByTestId('dream-changes-panel')).toHaveAttribute('aria-hidden', 'false')
    expect(screen.getByTestId('dream-changes-toggle')).toHaveAttribute('aria-hidden', 'true')
    expect(screen.getByTestId('dream-changes-toggle')).toBeDisabled()
    expect(screen.getByDisplayValue('Alice financial profile')).toBeInTheDocument()
    expect(screen.getByTestId('dream-diff-additions')).toHaveTextContent(/^\+\d+$/)
    expect(screen.getByTestId('dream-diff-deletions')).toHaveTextContent(/^−\d+$/)
    expect(screen.getByRole('button', { name: 'Copy Dream comparison' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Switch to unified diff' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Dream diff options' }))
    expect(await screen.findByRole('button', { name: 'Word wrap' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    for (const option of [
      'Refresh',
      'Word wrap',
      'Full document context',
      'Word-level diffs',
      'Ignore whitespace',
    ]) {
      expect(screen.getByRole('button', { name: option }).querySelector('svg')).toBeInTheDocument()
    }
    expect(screen.queryByRole('button', { name: 'Rich Markdown preview' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Copy comparison' })).not.toBeInTheDocument()
    const diff = await screen.findByTestId('pierre-diff')
    expect(diff).toHaveAttribute(
      'data-old-file',
      '# Alice financial profile\n\nKeeps a moderate cash buffer.\n'
    )
    expect(diff.getAttribute('data-new-file')).toContain('Prefers conservative cash buffers.')
    expect(screen.getByTestId('pierre-worker-provider')).toHaveAttribute(
      'data-languages',
      'markdown'
    )
    expect(screen.getByTestId('pierre-worker-provider')).toHaveAttribute(
      'data-line-diff-type',
      'word-alt'
    )
    expect(screen.getByTestId('pierre-worker-provider')).toHaveAttribute('data-pool-size', '1')
    await waitFor(() =>
      expect(setWorkerRenderOptions).toHaveBeenCalledWith({ lineDiffType: 'word-alt' })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Word-level diffs' }))
    await waitFor(() =>
      expect(setWorkerRenderOptions).toHaveBeenLastCalledWith({ lineDiffType: 'none' })
    )
    expect(requestedUrls[0]).toContain(`head_revision_id=${DREAM_PROFILE.current_revision_id}`)
    expect(requestedUrls[0]).toContain(`base_revision_id=${previousRevisionId}`)
    await waitFor(() => expect(readStateUpdates).toBe(1))
    await waitFor(() =>
      expect(screen.queryByTestId('dream-changes-unread')).not.toBeInTheDocument()
    )
    expect(screen.queryByText('Before')).not.toBeInTheDocument()
    expect(screen.queryByText('Current')).not.toBeInTheDocument()
    expect(requestedUrls).toHaveLength(1)

    fireEvent.click(screen.getByRole('button', { name: 'Close Dream changes' }))
    await waitFor(() =>
      expect(screen.getByTestId('dream-changes-panel')).toHaveAttribute('aria-hidden', 'true')
    )
    expect(screen.queryByTestId('pierre-diff')).not.toBeInTheDocument()
    expect(screen.getByTestId('dream-changes-toggle')).toHaveAttribute('aria-hidden', 'false')
    expect(screen.getByTestId('dream-changes-toggle')).toBeEnabled()
    expect(screen.getByDisplayValue('Alice financial profile')).toBeInTheDocument()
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

  it('prefills a starter template without creating a Dream revision until the user edits it', async () => {
    let postBody: unknown = null
    let patchCount = 0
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
          patchCount += 1
          postBody = JSON.parse(String(init?.body))
          return jsonResponse(200, DREAM_PROFILE)
        },
      },
    ])

    renderPage()

    const title = await screen.findByTestId('dream-profile-title')
    for (const heading of [
      'Cashflow profile',
      'Spending pattern',
      'Risk and constraints',
      'Goals and upcoming events',
      'Evidence boundary',
    ]) {
      expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument()
    }

    await new Promise((resolve) => window.setTimeout(resolve, 2100))
    expect(patchCount).toBe(0)

    fireEvent.change(title, { target: { value: 'My first Dream profile' } })

    await waitFor(
      () => {
        expect(postBody).toMatchObject({
          base_revision_id: null,
          content_markdown: [
            '## Cashflow profile',
            '',
            '## Spending pattern',
            '',
            '## Risk and constraints',
            '',
            '## Goals and upcoming events',
            '',
            '## Evidence boundary',
          ].join('\n'),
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
