import type { CsvImportSession } from '@/features/csv-import'
import { customFetch } from '@/shared/api/fetcher'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CsvImportPage } from '.'

vi.mock('@/shared/api/fetcher', () => ({ customFetch: vi.fn() }))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))
const reviewWorkspaceHarness = vi.hoisted(() => ({
  reportSessionChange: null as ((session: CsvImportSession) => void) | null,
}))
vi.mock('@/features/csv-import/CsvImportReviewWorkspace', () => ({
  // biome-ignore lint/style/useNamingConvention: mock key must match the component export.
  CsvImportReviewWorkspace: ({
    session,
    onSessionChange,
    setupOpen,
    onSetupOpenChange,
  }: {
    session: CsvImportSession
    onSessionChange: (session: CsvImportSession) => void
    setupOpen?: boolean
    onSetupOpenChange?: (open: boolean) => void
  }) => {
    reviewWorkspaceHarness.reportSessionChange = onSessionChange
    return (
      <section aria-label="CSV review workspace">
        <h2>Review CSV import</h2>
        <p>{session.filename}</p>
        <p>Workspace status: {session.status}</p>
        <p>Workspace view: {setupOpen ? 'file setup' : 'row review'}</p>
        <button type="button" onClick={() => onSetupOpenChange?.(true)}>
          Open file setup
        </button>
        <button
          type="button"
          onClick={() =>
            onSessionChange({ ...session, status: 'committed', version: session.version + 1 })
          }
        >
          Complete active import
        </button>
      </section>
    )
  },
}))

interface SessionFixtureOptions {
  id?: string
  filename?: string
  status?: CsvImportSession['status']
  version?: number
  aiEnabled?: boolean
  aiUsed?: boolean
  counts?: Partial<CsvImportSession['counts']>
  progress?: CsvImportSession['progress']
  allowedActions?: string[]
  createdAt?: string
  updatedAt?: string
}

function makeSession(options: SessionFixtureOptions = {}): CsvImportSession {
  return {
    id: options.id ?? 'import-1',
    filename: options.filename ?? 'statement.csv',
    status: options.status ?? 'ready',
    version: options.version ?? 1,
    // biome-ignore lint/style/useNamingConvention: fixture mirrors the backend API contract.
    ai_enabled: options.aiEnabled ?? false,
    // biome-ignore lint/style/useNamingConvention: fixture mirrors the backend API contract.
    ai_used: options.aiUsed ?? false,
    counts: {
      total: 2,
      importable: 2,
      included: 2,
      excluded: 0,
      duplicates: 0,
      exceptions: 0,
      ...options.counts,
    },
    progress: options.progress,
    // biome-ignore lint/style/useNamingConvention: fixture mirrors the backend API contract.
    allowed_actions: options.allowedActions,
    // biome-ignore lint/style/useNamingConvention: fixture mirrors the backend API contract.
    created_at: options.createdAt ?? '2026-07-11T00:00:00Z',
    // biome-ignore lint/style/useNamingConvention: fixture mirrors the backend API contract.
    updated_at: options.updatedAt ?? '2026-07-11T00:00:00Z',
  }
}

function csvUploadCalls() {
  return vi.mocked(customFetch).mock.calls.filter(([path]) => path === '/imports/csv')
}

function csvListCalls() {
  return vi.mocked(customFetch).mock.calls.filter(([path]) => path === '/imports')
}

describe('CsvImportPage', () => {
  beforeEach(() => {
    vi.mocked(customFetch).mockReset()
    vi.mocked(customFetch).mockResolvedValue([])
    reviewWorkspaceHarness.reportSessionChange = null
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('uploads a CSV and renders its durable import session', async () => {
    vi.mocked(customFetch)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce(
        makeSession({
          status: 'queued',
          counts: {
            total: 0,
            importable: 0,
            included: 0,
            excluded: 0,
            duplicates: 0,
            exceptions: 0,
          },
          progress: { stage: 'upload', completed: 0, total: 1, percent: 0 },
        })
      )
    render(<CsvImportPage />)
    const input = screen.getByLabelText('CSV file')
    const file = new File(['Date,Amount\n2026-07-01,-42'], 'statement.csv', {
      type: 'text/csv',
    })

    fireEvent.change(input, { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload and analyze' }))

    const workspace = await screen.findByRole('region', { name: 'CSV review workspace' })
    expect(workspace).toBeInTheDocument()
    expect(within(workspace).getByText('statement.csv')).toBeInTheDocument()
    expect(screen.getByText('Workspace status: queued')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await waitFor(() => expect(csvUploadCalls()).toHaveLength(1))
    const form = csvUploadCalls()[0][1]?.body as FormData
    expect(form.get('ai_enabled')).toBe('false')
  })

  it('opens a ready import in the inline review workspace without a dialog', async () => {
    vi.mocked(customFetch).mockResolvedValueOnce([
      makeSession({
        id: 'import-ready',
        filename: 'ready-statement.csv',
        version: 3,
        progress: { stage: 'validate', completed: 4, total: 4, percent: 100 },
        allowedActions: ['view', 'edit_mapping', 'edit_decisions', 'approve'],
      }),
    ])
    render(<CsvImportPage />)

    fireEvent.click(await screen.findByRole('button', { name: 'Review' }))

    expect(screen.getByRole('region', { name: 'CSV review workspace' })).toBeInTheDocument()
    const breadcrumbs = screen.getByRole('navigation', { name: 'Breadcrumb' })
    expect(within(breadcrumbs).getByText('ready-statement.csv')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('article', { name: 'CSV import ready-statement.csv' })
    ).not.toBeInTheDocument()

    fireEvent.click(within(breadcrumbs).getByRole('button', { name: 'CSV imports' }))
    expect(
      screen.getByRole('article', { name: 'CSV import ready-statement.csv' })
    ).toBeInTheDocument()
  })

  it('keeps a background import in history after leaving its workspace', async () => {
    const readySession = makeSession({
      id: 'import-background',
      filename: 'background.csv',
      status: 'ready',
      version: 3,
      allowedActions: ['view', 'approve'],
    })
    vi.mocked(customFetch).mockResolvedValueOnce([readySession])
    render(<CsvImportPage />)

    fireEvent.click(await screen.findByRole('button', { name: 'Review' }))
    const breadcrumbs = screen.getByRole('navigation', { name: 'Breadcrumb' })
    fireEvent.click(within(breadcrumbs).getByRole('button', { name: 'CSV imports' }))

    await act(async () => {
      reviewWorkspaceHarness.reportSessionChange?.({
        ...readySession,
        status: 'committing',
        version: 4,
      })
    })

    expect(screen.queryByRole('region', { name: 'CSV review workspace' })).not.toBeInTheDocument()
    expect(screen.getByRole('article', { name: 'CSV import background.csv' })).toHaveTextContent(
      'Importing'
    )
  })

  it('restores committed and active import history after remount without dropping sessions', async () => {
    const committedSession = makeSession({
      id: 'import-committed',
      filename: 'june.csv',
      status: 'committed',
      updatedAt: '2026-07-12T00:00:00Z',
    })
    const readySession = makeSession({
      id: 'import-ready',
      filename: 'july.csv',
      status: 'ready',
      updatedAt: '2026-07-11T00:00:00Z',
    })
    vi.mocked(customFetch).mockResolvedValueOnce([committedSession, readySession])

    const firstRender = render(<CsvImportPage />)
    expect(await screen.findByRole('article', { name: 'CSV import june.csv' })).toBeInTheDocument()
    expect(screen.getByRole('article', { name: 'CSV import july.csv' })).toBeInTheDocument()
    firstRender.unmount()

    vi.mocked(customFetch).mockResolvedValueOnce([committedSession, readySession])
    render(<CsvImportPage />)
    const committedRow = await screen.findByRole('article', { name: 'CSV import june.csv' })
    expect(screen.getByRole('article', { name: 'CSV import july.csv' })).toBeInTheDocument()
    expect(within(committedRow).getByText('Imported')).toBeInTheDocument()

    fireEvent.click(within(committedRow).getByRole('button', { name: 'View details' }))
    expect(screen.getByRole('heading', { name: 'Review CSV import' })).toBeInTheDocument()
    expect(
      within(screen.getByRole('region', { name: 'CSV review workspace' })).getByText('june.csv')
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('refreshes the full collection while the history surface has a processing import', async () => {
    vi.useFakeTimers()
    const processingSession = makeSession({
      id: 'import-processing',
      filename: 'processing.csv',
      status: 'analyzing',
      updatedAt: '2026-07-12T00:00:00Z',
    })
    const previousSession = makeSession({
      id: 'import-previous',
      filename: 'previous.csv',
      status: 'committed',
      updatedAt: '2026-07-10T00:00:00Z',
    })
    vi.mocked(customFetch).mockResolvedValueOnce([processingSession, previousSession])

    render(<CsvImportPage />)
    await act(async () => {
      await Promise.resolve()
    })

    vi.mocked(customFetch).mockResolvedValueOnce([
      makeSession({
        id: processingSession.id,
        filename: processingSession.filename,
        status: 'committed',
        updatedAt: '2026-07-12T00:01:00Z',
      }),
      previousSession,
    ])
    await act(async () => {
      vi.advanceTimersByTime(1500)
      await Promise.resolve()
    })

    expect(screen.getByRole('article', { name: 'CSV import processing.csv' })).toHaveTextContent(
      'Imported'
    )
    expect(screen.getByRole('article', { name: 'CSV import previous.csv' })).toBeInTheDocument()
  })

  it('does not let a stale collection response regress a newer session version', async () => {
    vi.useFakeTimers()
    const currentSession = makeSession({
      id: 'import-current',
      filename: 'current.csv',
      status: 'analyzing',
      version: 4,
      updatedAt: '2026-07-12T00:00:00Z',
    })
    vi.mocked(customFetch).mockResolvedValueOnce([currentSession])

    render(<CsvImportPage />)
    await act(async () => {
      await Promise.resolve()
    })
    vi.mocked(customFetch).mockResolvedValueOnce([
      makeSession({
        id: currentSession.id,
        filename: currentSession.filename,
        status: 'committed',
        version: 3,
        updatedAt: '2026-07-12T00:01:00Z',
      }),
    ])
    await act(async () => {
      vi.advanceTimersByTime(1500)
      await Promise.resolve()
    })

    expect(screen.getByRole('article', { name: 'CSV import current.csv' })).toHaveTextContent(
      'Analyzing'
    )
  })

  it('lets the open workspace own polling and writes its update back into full history', async () => {
    vi.useFakeTimers()
    const processingSession = makeSession({
      id: 'import-processing',
      filename: 'processing.csv',
      status: 'analyzing',
      updatedAt: '2026-07-12T00:00:00Z',
    })
    const previousSession = makeSession({
      id: 'import-previous',
      filename: 'previous.csv',
      status: 'committed',
      updatedAt: '2026-07-10T00:00:00Z',
    })
    vi.mocked(customFetch).mockResolvedValueOnce([processingSession, previousSession])

    render(<CsvImportPage />)
    await act(async () => {
      await Promise.resolve()
    })
    const processingRow = screen.getByRole('article', { name: 'CSV import processing.csv' })
    fireEvent.click(within(processingRow).getByRole('button', { name: 'View details' }))
    expect(screen.getByText('Workspace status: analyzing')).toBeInTheDocument()
    const listCallCount = csvListCalls().length

    await act(async () => {
      vi.advanceTimersByTime(1500)
      await Promise.resolve()
    })
    expect(csvListCalls()).toHaveLength(listCallCount)

    fireEvent.click(screen.getByRole('button', { name: 'Complete active import' }))
    expect(screen.getByText('Workspace status: committed')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'CSV imports' }))
    expect(screen.getByRole('article', { name: 'CSV import processing.csv' })).toHaveTextContent(
      'Imported'
    )
    expect(screen.getByRole('article', { name: 'CSV import previous.csv' })).toBeInTheDocument()
  })

  it('deletes an import from history after confirmation', async () => {
    const keepSession = makeSession({
      id: 'import-keep',
      filename: 'keep.csv',
      status: 'ready',
      updatedAt: '2026-07-12T00:00:00Z',
    })
    const deleteSession = makeSession({
      id: 'import-delete',
      filename: 'delete-me.csv',
      status: 'ready',
      updatedAt: '2026-07-11T00:00:00Z',
    })
    vi.mocked(customFetch)
      .mockResolvedValueOnce([keepSession, deleteSession])
      .mockResolvedValueOnce(undefined)

    render(<CsvImportPage />)
    const deleteRow = await screen.findByRole('article', { name: 'CSV import delete-me.csv' })
    fireEvent.click(within(deleteRow).getByRole('button', { name: 'Delete' }))

    expect(screen.getByRole('heading', { name: 'Delete import from history?' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))

    await waitFor(() => {
      expect(
        screen.queryByRole('article', { name: 'CSV import delete-me.csv' })
      ).not.toBeInTheDocument()
    })
    expect(screen.getByRole('article', { name: 'CSV import keep.csv' })).toBeInTheDocument()
    expect(customFetch).toHaveBeenCalledWith('/imports/import-delete', { method: 'DELETE' })
  })

  it('keeps uploads available when import history cannot be loaded', async () => {
    const restoredSession = makeSession({ filename: 'restored.csv' })
    vi.mocked(customFetch)
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce([restoredSession])

    render(<CsvImportPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Unable to load import history. You can still upload a CSV.'
    )
    expect(screen.getByRole('button', { name: /choose a csv file/i })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(
      await screen.findByRole('article', { name: 'CSV import restored.csv' })
    ).toBeInTheDocument()
    expect(csvListCalls()).toHaveLength(2)
  })

  it('adds Mapping to the workspace breadcrumb and navigates back to row review', async () => {
    const session = makeSession({ filename: 'cashbook.csv' })
    vi.mocked(customFetch).mockResolvedValueOnce([session])
    render(<CsvImportPage />)

    const historyRow = await screen.findByRole('article', { name: 'CSV import cashbook.csv' })
    fireEvent.click(within(historyRow).getByRole('button', { name: 'Review' }))
    fireEvent.click(screen.getByRole('button', { name: 'Open file setup' }))

    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' })
    expect(within(breadcrumb).getByText('Mapping')).toBeInTheDocument()
    expect(screen.getByText('Workspace view: file setup')).toBeInTheDocument()

    fireEvent.click(within(breadcrumb).getByRole('button', { name: 'cashbook.csv' }))
    expect(within(breadcrumb).queryByText('Mapping')).not.toBeInTheDocument()
    expect(screen.getByText('Workspace view: row review')).toBeInTheDocument()
  })

  it('accepts a CSV dropped onto the file picker without uploading it immediately', () => {
    render(<CsvImportPage />)
    const file = new File(['Date,Amount\n2026-07-01,-42'], 'dropped.csv', {
      type: 'text/csv',
    })

    fireEvent.drop(screen.getByRole('button', { name: /choose a csv file/i }), {
      dataTransfer: { files: [file] },
    })

    expect(screen.getByText('dropped.csv')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload and analyze' })).toBeEnabled()
    expect(csvUploadCalls()).toHaveLength(0)
  })

  it('rejects non-CSV and oversized files before upload', () => {
    render(<CsvImportPage />)
    const input = screen.getByLabelText('CSV file')

    fireEvent.change(input, {
      target: { files: [new File(['Date,Amount'], 'valid.csv', { type: 'text/csv' })] },
    })
    expect(screen.getByRole('button', { name: 'Upload and analyze' })).toBeEnabled()

    fireEvent.change(input, {
      target: { files: [new File(['hello'], 'notes.txt', { type: 'text/plain' })] },
    })
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a .csv file.')
    expect(screen.queryByText('valid.csv')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload and analyze' })).toBeDisabled()

    const oversizedFile = new File(['Date,Amount'], 'large.csv', { type: 'text/csv' })
    Object.defineProperty(oversizedFile, 'size', { value: 25 * 1024 * 1024 + 1 })
    fireEvent.change(input, { target: { files: [oversizedFile] } })

    expect(screen.getByRole('alert')).toHaveTextContent('CSV files must be 25 MB or smaller.')
    expect(screen.getByRole('button', { name: 'Upload and analyze' })).toBeDisabled()
    expect(csvUploadCalls()).toHaveLength(0)
  })

  it('exposes accessible replace and remove actions for the selected file', () => {
    render(<CsvImportPage />)
    const input = screen.getByLabelText('CSV file') as HTMLInputElement
    const file = new File(['Date,Amount'], 'statement.csv', { type: 'text/csv' })
    const inputClick = vi.spyOn(input, 'click')

    fireEvent.change(input, { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: 'Replace statement.csv' }))
    expect(inputClick).toHaveBeenCalledOnce()

    fireEvent.click(screen.getByRole('button', { name: 'Remove statement.csv' }))
    expect(screen.queryByText('statement.csv')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /choose a csv file/i })).toBeInTheDocument()
  })
})
