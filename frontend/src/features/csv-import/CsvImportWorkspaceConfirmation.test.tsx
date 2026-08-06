import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { type ReactNode, createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CsvImportWorkspace } from './CsvImportWorkspace'
import { approveCsvImport, getCsvImport, getCsvImportRows } from './api'
import type { CsvImportSession } from './types'

vi.mock('framer-motion', () => {
  type MotionStubProps = {
    children?: ReactNode
    className?: string
    variants?: unknown
    initial?: unknown
    animate?: unknown
    exit?: unknown
    transition?: unknown
    [key: string]: unknown
  }

  const motionStub = (tag: 'div' | 'dl' | 'section') => {
    return (props: MotionStubProps) => {
      const domProps = {
        ...props,
        children: undefined,
        variants: undefined,
        initial: undefined,
        animate: undefined,
        exit: undefined,
        transition: undefined,
      }
      return createElement(tag, domProps, props.children)
    }
  }

  return {
    AnimatePresence: ({ children }: { children?: ReactNode }) => children,
    motion: {
      div: motionStub('div'),
      dl: motionStub('dl'),
      section: motionStub('section'),
    },
    useReducedMotion: () => false,
  }
})

vi.mock('./api', () => ({
  approveCsvImport: vi.fn(),
  approveCsvImportProposalGroup: vi.fn(),
  getCsvImport: vi.fn(),
  getCsvImportProposalGroup: vi.fn(),
  getCsvImportRows: vi.fn(),
  reanalyzeCsvImport: vi.fn(),
  rejectCsvImportProposalGroup: vi.fn(),
  updateCsvImportMapping: vi.fn(),
  updateCsvImportRowDecisions: vi.fn(),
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
    currencies: ['HKD', 'USD'],
    counts: {
      total: 248,
      importable: 241,
      included: 238,
      excluded: 3,
      duplicates: 5,
      exceptions: 2,
    },
    account_matches: [
      {
        source_value: 'HSBC Current',
        entity_id: 'account-1',
        entity_name: 'HSBC current account',
        resolution: 'reuse',
        confidence: 0.98,
      },
      {
        source_value: 'Unknown card',
        resolution: 'unresolved',
      },
    ],
    allowed_actions: ['approve'],
    created_at: '2026-07-11T01:00:00Z',
    updated_at: '2026-07-11T01:03:00Z',
    ...overrides,
  }
}

beforeEach(() => {
  vi.mocked(getCsvImportRows).mockReset()
  vi.mocked(getCsvImportRows).mockResolvedValue({
    items: [],
    page: 1,
    page_size: 50,
    total: 0,
    pages: 1,
  })
  vi.mocked(approveCsvImport).mockReset()
  vi.mocked(getCsvImport).mockReset()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('CsvImportWorkspace confirmation flow', () => {
  it('uses a second in-place confirmation step before sending approval', async () => {
    const session = makeSession()
    vi.mocked(approveCsvImport).mockResolvedValue(makeSession({ status: 'committing', version: 5 }))

    render(<CsvImportWorkspace open session={session} onOpenChange={vi.fn()} />)

    const continueButton = await screen.findByRole('button', { name: 'Continue to confirm' })
    expect(approveCsvImport).not.toHaveBeenCalled()

    fireEvent.click(continueButton)

    expect(await screen.findByRole('heading', { name: 'Confirm import' })).toBeInTheDocument()
    expect(screen.getAllByText('hsbc-june.csv').length).toBeGreaterThan(0)
    expect(screen.getByText('01 Jun 2026 – 30 Jun 2026')).toBeInTheDocument()
    expect(screen.getByText('HKD, USD')).toBeInTheDocument()
    expect(screen.getByText('Remaining')).toBeInTheDocument()
    expect(screen.getByText('Excluded')).toBeInTheDocument()
    expect(screen.getByText('Duplicates')).toBeInTheDocument()
    expect(screen.getByText('Exceptions')).toBeInTheDocument()
    expect(screen.getByText('HSBC current account')).toBeInTheDocument()
    expect(screen.queryByText('Unknown card')).not.toBeInTheDocument()
    expect(approveCsvImport).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Back to review' }))
    expect(await screen.findByRole('button', { name: 'Continue to confirm' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Continue to confirm' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Import 238 transactions' }))

    await waitFor(() => {
      expect(approveCsvImport).toHaveBeenCalledWith('import-1', {
        version: 4,
        idempotency_key: expect.stringMatching(/^csv-import-import-1-4-/),
      })
    })
  })

  it('reuses the same approval key when the final network request is retried', async () => {
    const onSessionChange = vi.fn()
    vi.mocked(approveCsvImport)
      .mockRejectedValueOnce(new Error('Temporary network failure'))
      .mockResolvedValueOnce(makeSession({ status: 'committing', version: 5 }))

    render(
      <CsvImportWorkspace
        open
        session={makeSession()}
        onOpenChange={vi.fn()}
        onSessionChange={onSessionChange}
      />
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Continue to confirm' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Import 238 transactions' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Temporary network failure')
    const firstKey = vi.mocked(approveCsvImport).mock.calls[0]?.[1].idempotency_key

    fireEvent.click(screen.getByRole('button', { name: 'Import 238 transactions' }))

    await waitFor(() => expect(approveCsvImport).toHaveBeenCalledTimes(2))
    expect(vi.mocked(approveCsvImport).mock.calls[1]?.[1].idempotency_key).toBe(firstKey)
    expect(onSessionChange).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'committing', version: 5 })
    )
    expect(await screen.findByText('Posting approved transactions')).toBeInTheDocument()
  })

  it('keeps approval gated by allowed actions', async () => {
    render(
      <CsvImportWorkspace
        open
        session={makeSession({ allowed_actions: ['delete_raw'] })}
        onOpenChange={vi.fn()}
      />
    )

    expect(await screen.findByRole('button', { name: 'Continue to confirm' })).toBeDisabled()
    expect(approveCsvImport).not.toHaveBeenCalled()
  })

  it('blocks dismissal while the durable ledger operation is committing', () => {
    const onOpenChange = vi.fn()

    render(
      <CsvImportWorkspace
        open
        session={makeSession({ status: 'committing', allowed_actions: [] })}
        onOpenChange={onOpenChange}
      />
    )

    expect(screen.getByText('Posting approved transactions')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close import workspace' })).not.toBeInTheDocument()

    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape', code: 'Escape' })
    expect(onOpenChange).not.toHaveBeenCalled()
  })

  it('renders an honest receipt and performs one delayed completed-session refresh', async () => {
    vi.useFakeTimers()
    const onSessionChange = vi.fn()
    const committedSession = makeSession({
      status: 'committed',
      allowed_actions: [],
      proposal_groups: [
        {
          group_id: 'proposal-group-1',
          kind: 'subscription',
          title: 'Recurring candidates',
          status: 'pending',
          item_count: 2,
        },
      ],
      proposal_warnings: ['One candidate needs a billing date review.'],
      reconciliation_accounts: [{ account_id: 'account-1', name: 'HSBC current account' }],
    })
    const refreshedSession = makeSession({
      ...committedSession,
      counts: { ...committedSession.counts, committed: 238 },
    })
    vi.mocked(getCsvImport).mockResolvedValue(refreshedSession)

    const { rerender } = render(
      <CsvImportWorkspace
        open
        session={committedSession}
        onOpenChange={vi.fn()}
        onSessionChange={onSessionChange}
      />
    )

    expect(screen.getByRole('heading', { name: 'Import complete' })).toBeInTheDocument()
    expect(screen.getByText('2 recurring proposals need separate review.')).toBeInTheDocument()
    expect(screen.getByText('One candidate needs a billing date review.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View transactions' })).toHaveAttribute(
      'href',
      '/transactions'
    )
    expect(screen.getByRole('link', { name: 'Reconcile HSBC current account' })).toHaveAttribute(
      'href',
      '/accounts/account-1'
    )
    expect(getCsvImportRows).not.toHaveBeenCalled()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })

    expect(getCsvImport).toHaveBeenCalledTimes(1)
    expect(getCsvImport).toHaveBeenCalledWith('import-1', expect.any(AbortSignal))
    expect(onSessionChange).toHaveBeenCalledWith(refreshedSession)

    rerender(
      <CsvImportWorkspace
        open
        session={refreshedSession}
        onOpenChange={vi.fn()}
        onSessionChange={onSessionChange}
      />
    )
    expect(screen.getByRole('heading', { name: '238 transactions imported' })).toBeInTheDocument()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(getCsvImport).toHaveBeenCalledTimes(1)
  })
})
