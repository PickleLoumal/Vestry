import { customFetch } from '@/shared/api/fetcher'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import {
  CsvImportCard,
  type CsvImportSession,
  CsvImportWorkspace,
  approveCsvImport,
  approveCsvImportProposalGroup,
  deleteCsvImport,
  deleteCsvImportRawData,
  getCsvImport,
  getCsvImportProposalGroup,
  getCsvImportRows,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
  retryCsvImport,
  updateCsvImportMapping,
  updateCsvImportRow,
  updateCsvImportRowDecisions,
  uploadCsvImport,
} from './index'

vi.mock('@/shared/api/fetcher', () => ({
  customFetch: vi.fn(),
}))

function makeSession(overrides: Partial<CsvImportSession> = {}): CsvImportSession {
  return {
    id: 'import-1',
    filename: 'hsbc-june.csv',
    status: 'ready',
    version: 4,
    ai_enabled: false,
    ai_used: false,
    row_count: 248,
    date_range: { start: '2026-06-01', end: '2026-06-30' },
    currencies: ['HKD'],
    counts: {
      total: 248,
      importable: 241,
      included: 238,
      excluded: 3,
      duplicates: 5,
      exceptions: 2,
    },
    progress: { stage: 'validate', completed: 248, total: 248, percent: 100 },
    entity_setup: {
      mapping_confirmed_at: '2026-07-11T01:00:30Z',
      accounts_confirmed_at: '2026-07-11T01:01:00Z',
      categories_confirmed_at: '2026-07-11T01:01:30Z',
      category_source: 'csv',
      strategy_id: null,
    },
    created_at: '2026-07-11T01:00:00Z',
    updated_at: '2026-07-11T01:03:00Z',
    ...overrides,
  }
}

describe('CSV import API', () => {
  it('uploads the selected CSV as multipart form data', async () => {
    const file = new File(['date,amount\n2026-07-01,42'], 'activity.csv', {
      type: 'text/csv',
    })
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1' })

    await uploadCsvImport(file, true)

    expect(customFetch).toHaveBeenCalledOnce()
    const [url, options] = vi.mocked(customFetch).mock.calls[0]
    expect(url).toBe('/imports/csv')
    expect(options?.method).toBe('POST')
    expect(options?.body).toBeInstanceOf(FormData)
    expect((options?.body as FormData).get('file')).toBe(file)
    expect((options?.body as FormData).get('ai_enabled')).toBe('true')
  })

  it('loads a persisted import session', async () => {
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1' })

    await getCsvImport('import-1')

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1', { method: 'GET' }, undefined)
  })

  it('loads a filtered page of normalized rows', async () => {
    vi.mocked(customFetch).mockResolvedValue({ items: [], page: 2, page_size: 50, total: 0 })

    await getCsvImportRows('import/1', {
      page: 2,
      page_size: 50,
      attention: 'incomplete',
      decision: 'include',
      resolution_status: 'failed',
      confidence: 'low',
      account_id: 'account 1',
    })

    expect(customFetch).toHaveBeenCalledWith(
      '/imports/import%2F1/rows?page=2&page_size=50&attention=incomplete&decision=include&resolution_status=failed&confidence=low&account_id=account+1',
      { method: 'GET' },
      undefined
    )
  })

  it('saves a versioned mapping plan', async () => {
    const body = {
      version: 3,
      mapping: {
        fields: [
          { canonical_field: 'date' as const, source_columns: ['Posting date'], confidence: 0.96 },
        ],
      },
    }
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1' })

    await updateCsvImportMapping('import-1', body)

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1/mapping', {
      method: 'PATCH',
      body,
    })
  })

  it('saves include and exclude decisions as one versioned batch', async () => {
    const body = {
      version: 4,
      decisions: [
        { row_id: 'row-1', decision: 'exclude' as const },
        { row_id: 'row-2', decision: 'include' as const },
      ],
    }
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1' })

    await updateCsvImportRowDecisions('import-1', body)

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1/rows/decisions', {
      method: 'PATCH',
      body,
    })
  })

  it('starts reanalysis from the current mapping version', async () => {
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1' })

    await reanalyzeCsvImport('import-1', 5)

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1/reanalyze', {
      method: 'POST',
      body: { version: 5 },
    })
  })

  it('approves a stable session version with an idempotency key', async () => {
    const body = { version: 5, idempotency_key: 'approve-import-1-5' }
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1' })

    await approveCsvImport('import-1', body)

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1/approve', {
      method: 'POST',
      body,
    })
  })

  it('retries a failed import task chain', async () => {
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1' })

    await retryCsvImport('import-1')

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1/retry', { method: 'POST' })
  })

  it('deletes retained raw financial data', async () => {
    vi.mocked(customFetch).mockResolvedValue(undefined)

    await deleteCsvImportRawData('import-1')

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1/raw-data', {
      method: 'DELETE',
    })
  })

  it('deletes an import session from history', async () => {
    vi.mocked(customFetch).mockResolvedValue(undefined)

    await deleteCsvImport('import-1')

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1', {
      method: 'DELETE',
    })
  })

  it('updates a staged row description', async () => {
    vi.mocked(customFetch).mockResolvedValue({ id: 'import-1', version: 5 })

    await updateCsvImportRow('import-1', 'row-1', {
      version: 4,
      description: 'Morning coffee',
    })

    expect(customFetch).toHaveBeenCalledWith('/imports/import-1/rows/row-1', {
      method: 'PATCH',
      body: { version: 4, description: 'Morning coffee' },
    })
  })

  it('loads and acts on the canonical recurring proposal cards', async () => {
    vi.mocked(customFetch).mockResolvedValue({ proposal_group: { group_id: 'group-1' } })

    await getCsvImportProposalGroup('group-1')
    await approveCsvImportProposalGroup('group-1', 3)
    await rejectCsvImportProposalGroup('group-1', 4)

    expect(customFetch).toHaveBeenNthCalledWith(1, '/agents/proposal-groups/group-1', {
      method: 'GET',
    })
    expect(customFetch).toHaveBeenNthCalledWith(2, '/agents/proposal-groups/group-1/approve-all', {
      method: 'POST',
      body: { expected_version: 3 },
    })
    expect(customFetch).toHaveBeenNthCalledWith(3, '/agents/proposal-groups/group-1/reject-all', {
      method: 'POST',
      body: { expected_version: 4 },
    })
  })
})

describe('CsvImportCard', () => {
  it('maps a queued session to the Analyze step without inventing progress', () => {
    render(
      <CsvImportCard
        session={makeSession({
          status: 'queued',
          ai_enabled: true,
          counts: {
            total: 0,
            importable: 0,
            included: 0,
            excluded: 0,
            duplicates: 0,
            exceptions: 0,
          },
          progress: { stage: 'upload', completed: 0, total: 1, percent: 0 },
        })}
        onOpenWorkspace={vi.fn()}
      />
    )

    const journey = screen.getByRole('list', { name: 'CSV import progress' })
    expect(journey.querySelector('[data-stage="upload"]')).toHaveAttribute(
      'data-stage-state',
      'completed'
    )
    expect(journey.querySelector('[data-stage="analyze"]')).toHaveAttribute('aria-current', 'step')
    expect(journey.querySelector('[data-stage="review"]')).toHaveAttribute(
      'data-stage-state',
      'upcoming'
    )
    expect(screen.getByText('Queued for analysis')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Analyzing CSV import' })).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.getByText('AI fallback is available for uncertain rows.')).toBeInTheDocument()
  })

  it('routes a ready import through review instead of approving from the card', () => {
    const onOpenWorkspace = vi.fn()
    const onApprove = vi.fn()

    render(
      <CsvImportCard
        session={makeSession()}
        onOpenWorkspace={onOpenWorkspace}
        onApprove={onApprove}
      />
    )

    expect(screen.getByRole('heading', { name: 'hsbc-june.csv' })).toBeInTheDocument()
    expect(screen.getByText('Ready to import')).toBeInTheDocument()
    expect(screen.getByText('238')).toBeInTheDocument()
    expect(screen.getByText('Included')).toBeInTheDocument()
    expect(
      screen.getByText('Deterministic analysis. AI is off for this import.')
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Review and import' }))
    expect(onOpenWorkspace).toHaveBeenCalledOnce()
    expect(onApprove).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
  })

  it('shows a committed receipt, transaction link, and required reconciliation', () => {
    render(
      <CsvImportCard
        session={makeSession({
          status: 'committed',
          counts: {
            ...makeSession().counts,
            committed: 237,
          },
          reconciliation_accounts: [{ account_id: 'account-1', name: 'HSBC current account' }],
        })}
        onOpenWorkspace={vi.fn()}
      />
    )

    expect(screen.getByRole('heading', { name: 'Import receipt' })).toBeInTheDocument()
    expect(screen.getByText('237 transactions imported')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View transactions' })).toHaveAttribute(
      'href',
      '/transactions'
    )
    expect(screen.getByText('Reconcile the opening balance')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Reconcile HSBC current account' })).toHaveAttribute(
      'href',
      '/accounts/account-1'
    )
  })

  it('does not invent a committed transaction count when the receipt omits it', () => {
    render(
      <CsvImportCard session={makeSession({ status: 'committed' })} onOpenWorkspace={vi.fn()} />
    )

    expect(screen.getByText('Import complete')).toBeInTheDocument()
    expect(screen.queryByText(/\d+ transactions imported/)).not.toBeInTheDocument()
  })

  it('keeps the server error visible in a quiet failed-state alert', () => {
    render(
      <CsvImportCard
        session={makeSession({
          status: 'failed',
          error: 'The uploaded file could not be decoded as UTF-8.',
        })}
        onOpenWorkspace={vi.fn()}
        onRetry={vi.fn()}
      />
    )

    expect(screen.getByText('Import failed')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(
      'The uploaded file could not be decoded as UTF-8.'
    )
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})

describe('CsvImportWorkspace', () => {
  it('asks a mapping question and reanalyzes with the selected answer', async () => {
    const session = makeSession({
      status: 'needs_input',
      questions: [
        {
          id: 'date',
          prompt: 'Which CSV column contains the transaction date?',
          options: [],
        },
      ],
      mapping: {
        fields: [
          {
            canonical_field: 'amount',
            source_columns: ['Value'],
            transformation: 'signed',
            confidence: 1,
          },
        ],
      },
    })
    const onSessionChange = vi.fn()
    vi.mocked(customFetch).mockImplementation((url, options) => {
      if (url === '/imports/import-1/rows?page=1&page_size=50') {
        return Promise.resolve({
          items: [
            {
              id: 'row-1',
              row_number: 1,
              decision: 'include',
              duplicate_status: 'none',
              confidence: 0.5,
              issues: ['Date is unresolved'],
              raw: { When: '2026-06-01', Narrative: 'Coffee', Value: '-42' },
            },
          ],
          page: 1,
          page_size: 50,
          total: 1,
          pages: 1,
        })
      }
      if (url === '/imports/import-1/mapping' && options?.method === 'PATCH') {
        return Promise.resolve(makeSession({ ...session, version: 5 }))
      }
      if (url === '/imports/import-1/reanalyze' && options?.method === 'POST') {
        return Promise.resolve(makeSession({ status: 'queued', version: 5 }))
      }
      throw new Error(`Unhandled request: ${options?.method || 'GET'} ${url}`)
    })

    render(
      <CsvImportWorkspace
        open
        session={session}
        onOpenChange={vi.fn()}
        onSessionChange={onSessionChange}
      />
    )

    fireEvent.change(
      await screen.findByLabelText('Which CSV column contains the transaction date?'),
      { target: { value: 'When' } }
    )
    fireEvent.click(screen.getByRole('button', { name: 'Apply answers and reanalyze' }))

    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith('/imports/import-1/mapping', {
        method: 'PATCH',
        body: {
          version: 4,
          mapping: expect.objectContaining({
            fields: expect.arrayContaining([
              expect.objectContaining({
                canonical_field: 'date',
                source_columns: ['When'],
              }),
            ]),
          }),
        },
      })
      expect(customFetch).toHaveBeenCalledWith('/imports/import-1/reanalyze', {
        method: 'POST',
        body: { version: 5 },
      })
    })
    expect(onSessionChange).toHaveBeenCalledWith(expect.objectContaining({ status: 'queued' }))
  })

  it('loads normalized rows alongside the inferred ledger mapping', async () => {
    const session = makeSession({
      mapping: {
        fields: [
          {
            canonical_field: 'date',
            source_columns: ['Posting date'],
            confidence: 0.97,
          },
          {
            canonical_field: 'description',
            source_columns: ['Narrative'],
            confidence: 0.94,
          },
        ],
        default_currency: 'HKD',
      },
      account_matches: [
        {
          source_value: 'Card 4242',
          entity_id: 'account-1',
          entity_name: 'HSBC Visa •••• 4242',
          resolution: 'reuse',
          confidence: 0.98,
        },
      ],
      category_matches: [
        {
          source_value: 'Restaurants',
          entity_id: 'category-1',
          entity_name: 'Dining out',
          path: ['Food', 'Dining out'],
          resolution: 'reuse',
          confidence: 0.91,
        },
      ],
    })
    vi.mocked(customFetch).mockImplementation((url) => {
      if (url === '/imports/import-1/rows?page=1&page_size=50') {
        return Promise.resolve({
          items: [
            {
              id: 'row-1',
              row_number: 18,
              date: '2026-06-14',
              description: 'Coffee House',
              amount: '-68',
              currency: 'HKD',
              account: { id: 'account-1', name: 'HSBC Visa •••• 4242' },
              category: {
                id: 'category-1',
                name: 'Dining out',
                path: ['Food', 'Dining out'],
              },
              decision: 'include',
              duplicate_status: 'none',
              confidence: 0.94,
              issues: [],
            },
          ],
          page: 1,
          page_size: 50,
          total: 1,
          pages: 1,
        })
      }
      throw new Error(`Unhandled request: ${url}`)
    })

    render(
      <CsvImportWorkspace open session={session} onOpenChange={vi.fn()} onSessionChange={vi.fn()} />
    )

    expect(await screen.findByText('Coffee House')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Import workspace' })).toBeInTheDocument()
    expect(screen.getByText('Posting date')).toBeInTheDocument()
    expect(screen.getAllByText('HSBC Visa •••• 4242').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Dining out').length).toBeGreaterThan(0)
  })

  it('filters and pages rows without loading the full file into the table', async () => {
    vi.mocked(customFetch).mockImplementation((url) => {
      if (String(url).startsWith('/imports/import-1/rows?')) {
        const page = String(url).includes('page=2') ? 2 : 1
        return Promise.resolve({
          items: [],
          page,
          page_size: 50,
          total: 51,
          pages: 2,
        })
      }
      throw new Error(`Unhandled request: ${url}`)
    })

    render(<CsvImportWorkspace open session={makeSession()} onOpenChange={vi.fn()} pageSize={50} />)

    await screen.findByText('No matching rows')
    fireEvent.change(screen.getByRole('combobox', { name: 'Decision filter' }), {
      target: { value: 'exclude' },
    })

    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith(
        '/imports/import-1/rows?page=1&page_size=50&decision=exclude',
        { method: 'GET' },
        expect.any(AbortSignal)
      )
    })

    fireEvent.click(screen.getByRole('button', { name: 'Next page' }))
    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith(
        '/imports/import-1/rows?page=2&page_size=50&decision=exclude',
        { method: 'GET' },
        expect.any(AbortSignal)
      )
    })
  })

  it('persists an include or exclude decision against the current session version', async () => {
    const session = makeSession()
    const updatedSession = makeSession({
      version: 5,
      counts: { ...session.counts, included: 237, excluded: 4 },
    })
    const onSessionChange = vi.fn()
    vi.mocked(customFetch).mockImplementation((url, options) => {
      if (url === '/imports/import-1/rows?page=1&page_size=50') {
        return Promise.resolve({
          items: [
            {
              id: 'row-1',
              row_number: 18,
              date: '2026-06-14',
              description: 'Coffee House',
              amount: '-68',
              currency: 'HKD',
              decision: 'include',
              duplicate_status: 'none',
              confidence: 0.94,
              issues: [],
            },
          ],
          page: 1,
          page_size: 50,
          total: 1,
          pages: 1,
        })
      }
      if (url === '/imports/import-1/rows/decisions' && options?.method === 'PATCH') {
        return Promise.resolve(updatedSession)
      }
      throw new Error(`Unhandled request: ${options?.method || 'GET'} ${url}`)
    })

    render(
      <CsvImportWorkspace
        open
        session={session}
        onOpenChange={vi.fn()}
        onSessionChange={onSessionChange}
      />
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Exclude row 18' }))

    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith('/imports/import-1/rows/decisions', {
        method: 'PATCH',
        body: {
          version: 4,
          decisions: [{ row_id: 'row-1', decision: 'exclude' }],
        },
      })
    })
    expect(await screen.findByRole('button', { name: 'Include row 18' })).toBeInTheDocument()
    expect(onSessionChange).toHaveBeenCalledWith(updatedSession)
  })

  it('approves the included rows with a versioned idempotent request', async () => {
    const session = makeSession()
    const committingSession = makeSession({ status: 'committing', version: 5 })
    const onSessionChange = vi.fn()
    vi.mocked(customFetch).mockImplementation((url, options) => {
      if (url === '/imports/import-1/rows?page=1&page_size=50') {
        return Promise.resolve({ items: [], page: 1, page_size: 50, total: 0, pages: 1 })
      }
      if (url === '/imports/import-1/approve' && options?.method === 'POST') {
        return Promise.resolve(committingSession)
      }
      throw new Error(`Unhandled request: ${options?.method || 'GET'} ${url}`)
    })

    render(
      <CsvImportWorkspace
        open
        session={session}
        onOpenChange={vi.fn()}
        onSessionChange={onSessionChange}
      />
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Continue to confirm' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Import 238 transactions' }))

    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith('/imports/import-1/approve', {
        method: 'POST',
        body: {
          version: 4,
          idempotency_key: expect.stringMatching(/^csv-import-import-1-4-/),
        },
      })
    })
    expect(onSessionChange).toHaveBeenCalledWith(committingSession)
  })
})
