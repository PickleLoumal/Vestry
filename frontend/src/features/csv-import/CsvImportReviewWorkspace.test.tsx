import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { ApiError } from '@/shared/api'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CsvImportReviewWorkspace } from './CsvImportReviewWorkspace'
import {
  approveCsvImport,
  approveCsvImportProposalGroup,
  assignCsvImportRows,
  confirmCsvImportAccounts,
  confirmCsvImportCategories,
  getCsvImport,
  getCsvImportProposalGroup,
  getCsvImportRows,
  listCsvImportAccountOptions,
  listCsvImportCategoryOptions,
  listCsvImportCategoryStrategies,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
  updateCsvImportMapping,
  updateCsvImportRow,
  updateCsvImportRowCurrency,
  updateCsvImportRowDecisions,
  updateCsvImportRowSettlement,
} from './api'
import type { CsvImportRow, CsvImportRowsResponse, CsvImportSession } from './types'

vi.mock('./api', () => ({
  approveCsvImport: vi.fn(),
  approveCsvImportProposalGroup: vi.fn(),
  assignCsvImportRows: vi.fn(),
  confirmCsvImportAccounts: vi.fn(),
  confirmCsvImportCategories: vi.fn(),
  getCsvImport: vi.fn(),
  getCsvImportProposalGroup: vi.fn(),
  getCsvImportRows: vi.fn(),
  listCsvImportAccountOptions: vi.fn(),
  listCsvImportCategoryOptions: vi.fn(),
  listCsvImportCategoryStrategies: vi.fn(),
  reanalyzeCsvImport: vi.fn(),
  rejectCsvImportProposalGroup: vi.fn(),
  retryCsvImport: vi.fn(),
  updateCsvImportMapping: vi.fn(),
  updateCsvImportRow: vi.fn(),
  updateCsvImportRowCurrency: vi.fn(),
  updateCsvImportRowDecisions: vi.fn(),
  updateCsvImportRowSettlement: vi.fn(),
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({
    data: {
      items: [
        {
          id: 'category-2',
          name: 'Travel',
          type: 'expense',
          full_path: 'Expenses / Travel',
          depth: 1,
          is_leaf: true,
          is_budgetable: true,
          color: '#A1A1AA',
        },
      ],
      total: 1,
    },
    isLoading: false,
  }),
}))

vi.mock('@/components/tool-permission/ToolPermissionCard', () => ({
  ToolPermissionCard: ({
    proposalGroup,
    canAct,
    onApproveProposalGroup,
    onRejectProposalGroup,
  }: {
    proposalGroup: ProposalGroupView
    canAct: boolean
    onApproveProposalGroup?: (messageId: number, groupId: string, version: number) => void
    onRejectProposalGroup?: (messageId: number, groupId: string, version: number) => void
  }) => (
    <article aria-label={`Proposal: ${proposalGroup.title}`}>
      <p>{proposalGroup.title}</p>
      <p>{proposalGroup.status}</p>
      <button
        type="button"
        disabled={!canAct}
        onClick={() => onApproveProposalGroup?.(0, proposalGroup.group_id, proposalGroup.version)}
      >
        Approve {proposalGroup.title}
      </button>
      <button
        type="button"
        disabled={!canAct}
        onClick={() => onRejectProposalGroup?.(0, proposalGroup.group_id, proposalGroup.version)}
      >
        Reject {proposalGroup.title}
      </button>
    </article>
  ),
}))

function makeSession(overrides: Partial<CsvImportSession> = {}): CsvImportSession {
  return {
    id: 'import-1',
    status: 'needs_input',
    version: 4,
    ai_enabled: true,
    ai_used: true,
    filename: 'hsbc-june.csv',
    row_count: 2,
    date_range: { start: '2026-06-01', end: '2026-06-30' },
    currencies: ['HKD'],
    counts: {
      total: 2,
      importable: 2,
      included: 0,
      excluded: 0,
      duplicates: 0,
      exceptions: 2,
    },
    account_matches: [
      {
        source_value: 'HSBC Current',
        entity_id: 'account-1',
        entity_name: 'HSBC Current',
        resolution: 'reuse',
        confidence: 0.98,
      },
    ],
    category_matches: [
      {
        source_value: 'Dining',
        entity_id: 'category-1',
        entity_name: 'Dining',
        path: ['Expenses', 'Dining'],
        resolution: 'reuse',
        confidence: 0.96,
      },
    ],
    entity_setup: {
      accounts_confirmed_at: '2026-07-17T01:00:30Z',
      categories_confirmed_at: '2026-07-17T01:00:45Z',
      category_source: 'csv',
      strategy_id: null,
    },
    questions: [],
    allowed_actions: ['view', 'edit_mapping', 'edit_decisions'],
    created_at: '2026-07-17T01:00:00Z',
    updated_at: '2026-07-17T01:01:00Z',
    ...overrides,
  }
}

function makeRow(overrides: Partial<CsvImportRow> = {}): CsvImportRow {
  return {
    id: 'row-1',
    row_number: 1,
    date: '2026-06-03',
    description: 'Coffee',
    amount: -42,
    currency: 'HKD',
    account: { id: 'account-1', name: 'HSBC Current' },
    category: { id: 'category-1', name: 'Dining', path: ['Expenses', 'Dining'] },
    transaction_type: 'expense',
    decision: 'pending',
    duplicate_status: 'none',
    confidence: 0.72,
    issues: ['Merchant needs confirmation.'],
    semantic: {
      layer: 1,
      status: 'needs_review',
      classification: 'card_purchase',
      confidence: 0.72,
      reason: 'Category was inferred from the merchant.',
      related_row_numbers: [],
    },
    raw: { Date: '2026-06-03', Description: 'Coffee', Amount: '-42' },
    ...overrides,
  }
}

function page(
  items: CsvImportRow[],
  overrides: Partial<CsvImportRowsResponse> = {}
): CsvImportRowsResponse {
  return {
    items,
    page: 1,
    page_size: 50,
    total: items.length,
    pages: 1,
    ...overrides,
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((nextResolve) => {
    resolve = nextResolve
  })
  return { promise, resolve }
}

function makeProposalGroup(
  overrides: Partial<ProposalGroupView> & Pick<ProposalGroupView, 'group_id' | 'title'>
): ProposalGroupView {
  return {
    kind: 'create_subscription',
    status: 'pending',
    summary: 'Detected from recurring CSV transactions.',
    version: 2,
    items: [
      {
        item_id: `${overrides.group_id}-item`,
        display_order: 0,
        action_type: 'create_subscription',
        status: 'pending',
        execution_result: null,
        current_revision: {
          revision_id: `${overrides.group_id}-revision`,
          summary: overrides.title,
          details: {},
          impact_snapshot: {},
          payload: {},
          status: 'pending',
        },
      },
    ],
    ...overrides,
  }
}

describe('CsvImportReviewWorkspace', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getCsvImport).mockReset()
    vi.mocked(getCsvImportProposalGroup).mockReset()
    vi.mocked(approveCsvImportProposalGroup).mockReset()
    vi.mocked(rejectCsvImportProposalGroup).mockReset()
    vi.mocked(listCsvImportAccountOptions).mockResolvedValue([])
    vi.mocked(listCsvImportCategoryOptions).mockResolvedValue([])
  })

  it('defaults needs-input imports to the pending queue and advances after an explicit row action', async () => {
    const rows = [
      makeRow(),
      makeRow({ id: 'row-2', row_number: 2, description: 'Groceries', confidence: 0.94 }),
    ]
    const session = makeSession({
      questions: [{ id: 'rows', prompt: 'Review unresolved rows before importing.' }],
    })
    const updatedSession = makeSession({
      version: 5,
      counts: { ...session.counts, included: 1, exceptions: 1 },
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page(rows, { page_size: 2, total: 2 }))
    vi.mocked(updateCsvImportRowDecisions).mockResolvedValue(updatedSession)
    const onSessionChange = vi.fn()

    render(
      <CsvImportReviewWorkspace session={session} pageSize={2} onSessionChange={onSessionChange} />
    )

    expect(await screen.findByRole('button', { name: 'Review row 1: Coffee' })).toHaveAttribute(
      'aria-current',
      'true'
    )
    expect(getCsvImportRows).toHaveBeenCalledWith(
      'import-1',
      { page: 1, page_size: 2, attention: 'incomplete' },
      expect.any(AbortSignal)
    )
    expect(screen.getAllByLabelText('72% confidence')).toHaveLength(2)
    const queue = screen.getByRole('table', { name: 'CSV rows awaiting review' })
    expect(within(queue).getByRole('columnheader', { name: 'Account' })).toBeInTheDocument()
    expect(within(queue).getByRole('columnheader', { name: 'Status' })).toBeInTheDocument()
    expect(within(queue).getByRole('columnheader', { name: 'Include' })).toBeInTheDocument()
    expect(within(queue).getAllByText('HSBC Current').length).toBeGreaterThan(0)
    expect(within(queue).getAllByLabelText('Include unset')).toHaveLength(2)
    expect(within(queue).queryByText('Pending')).not.toBeInTheDocument()
    expect(within(queue).queryByText('Merchant needs confirmation.')).not.toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Account matching' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /To review/i, pressed: true })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Back to CSV imports' })).not.toBeInTheDocument()
    const selectedRowDetail = screen.getByRole('complementary', { name: 'Selected CSV row' })
    expect(selectedRowDetail).toHaveClass('xl:w-[clamp(420px,35%,520px)]')
    expect(screen.getByRole('table', { name: 'CSV rows awaiting review' })).not.toHaveClass(
      'max-w-[1500px]'
    )
    expect(screen.queryByRole('button', { name: 'Close row details' })).not.toBeInTheDocument()
    const hideDetails = screen.getByRole('button', { name: 'Hide row details' })
    expect(hideDetails).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(hideDetails)
    expect(screen.queryByRole('complementary', { name: 'Selected CSV row' })).not.toBeInTheDocument()
    expect(selectedRowDetail).toHaveClass('xl:w-0')
    expect(screen.getByRole('button', { name: 'Show row details' })).toHaveAttribute(
      'aria-pressed',
      'false'
    )
    fireEvent.click(screen.getByRole('button', { name: 'Show row details' }))
    const restoredRowDetail = screen.getByRole('complementary', { name: 'Selected CSV row' })
    expect(within(restoredRowDetail).queryByText(/^Row 1$/)).not.toBeInTheDocument()
    const detailSummary = screen.getByTestId('csv-row-detail-summary')
    expect(detailSummary).toHaveClass('pb-7')
    expect(within(detailSummary).getByRole('heading', { name: 'Coffee' })).toHaveClass(
      '[overflow-wrap:anywhere]'
    )
    expect(within(restoredRowDetail).getByLabelText('72% confidence')).toBeInTheDocument()

    const secondRow = screen
      .getByRole('button', { name: 'Review row 2: Groceries' })
      .closest('[role="row"]')
    expect(secondRow).not.toBeNull()
    fireEvent.click(within(secondRow as HTMLElement).getAllByRole('cell')[4])
    expect(screen.getByRole('button', { name: 'Review row 2: Groceries' })).toHaveAttribute(
      'aria-current',
      'true'
    )

    const firstRow = screen
      .getByRole('button', { name: 'Review row 1: Coffee' })
      .closest('[role="row"]')
    expect(firstRow).not.toBeNull()
    fireEvent.click(within(firstRow as HTMLElement).getAllByRole('cell')[4])
    fireEvent.click(screen.getByRole('button', { name: 'Include row' }))

    await waitFor(() => {
      expect(updateCsvImportRowDecisions).toHaveBeenCalledWith('import-1', {
        version: 4,
        decisions: [{ row_id: 'row-1', decision: 'include' }],
      })
    })
    expect(screen.getByRole('button', { name: 'Review row 2: Groceries' })).toHaveAttribute(
      'aria-current',
      'true'
    )
    expect(onSessionChange).toHaveBeenCalledWith(updatedSession)
  })

  it('bulk assigns a category from the actions command menu', async () => {
    const session = makeSession()
    const updatedSession = makeSession({ version: 5 })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow()]))
    vi.mocked(listCsvImportAccountOptions).mockResolvedValue([{ id: 'account-2', name: 'Savings' }])
    vi.mocked(listCsvImportCategoryOptions).mockResolvedValue([
      {
        id: 'category-2',
        name: 'Travel',
        path: 'Expenses / Travel',
        type: 'expense',
      },
    ])
    vi.mocked(assignCsvImportRows).mockResolvedValue(updatedSession)

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByRole('button', { name: 'Actions' }))
    expect(await screen.findByRole('button', { name: 'Edit account…' })).toBeInTheDocument()
    const editCategory = screen.getByRole('button', { name: 'Edit category…' })
    await waitFor(() => expect(editCategory).toBeEnabled())
    fireEvent.click(editCategory)
    fireEvent.click((await screen.findByText('Travel')).closest('button') as HTMLButtonElement)

    await waitFor(() =>
      expect(assignCsvImportRows).toHaveBeenCalledWith(session.id, {
        version: 4,
        row_ids: ['row-1'],
        field: 'category',
        entity_id: 'category-2',
      })
    )
  })

  it('sets a missing currency directly on the reviewed row', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          currency: 'CNY',
          issues: ['Confirm the currency because the source file does not provide one.'],
        }),
      ])
    )
    vi.mocked(updateCsvImportRowCurrency).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(
      await screen.findByRole('button', { name: 'Confirm currency CNY for row 1' })
    )

    await waitFor(() =>
      expect(updateCsvImportRowCurrency).toHaveBeenCalledWith(session.id, 'row-1', {
        version: 4,
        currency: 'CNY',
      })
    )
  })

  it('clears a suggested currency and reveals the dashed selector', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          currency: 'CNY',
          issues: ['Confirm the currency because the source file does not provide one.'],
        }),
      ])
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(
      await screen.findByRole('button', { name: 'Clear suggested currency for row 1' })
    )

    const picker = await screen.findByRole('combobox', { name: 'Currency for row 1' })
    expect(picker).toHaveTextContent('Add currency')
    expect(updateCsvImportRowCurrency).not.toHaveBeenCalled()
  })

  it('maps a transfer received amount directly on the reviewed row', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          transaction_type: 'transfer',
          amount: 294.79,
          currency: 'CNY',
          settled_amount: null,
          settled_currency: null,
          counter_account: { id: 'account-2', name: 'USD account' },
          issues: [
            'This transfer moves from CNY to USD. Map the actual received amount or executed FX rate, or exclude this row.',
          ],
        }),
      ])
    )
    vi.mocked(updateCsvImportRowSettlement).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Add received amount for row 1' }))
    fireEvent.change(screen.getByLabelText('Received amount for row 1'), {
      target: { value: '40.75' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: 'Received currency for row 1' }))
    fireEvent.click(await screen.findByRole('option', { name: 'USD' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateCsvImportRowSettlement).toHaveBeenCalledWith(session.id, 'row-1', {
        version: 4,
        settled_amount: 40.75,
        settled_currency: 'USD',
      })
    )
  })

  it('edits a row description inline and synchronizes the detail panel', async () => {
    const session = makeSession()
    const updatedSession = makeSession({ version: 5 })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow()]))
    vi.mocked(updateCsvImportRow).mockResolvedValue(updatedSession)
    const onSessionChange = vi.fn()

    render(<CsvImportReviewWorkspace session={session} onSessionChange={onSessionChange} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Review row 1: Coffee' }))
    const input = screen.getByRole('textbox', { name: 'Edit description for row 1' })
    fireEvent.change(input, { target: { value: 'Morning coffee' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() => {
      expect(updateCsvImportRow).toHaveBeenCalledWith('import-1', 'row-1', {
        version: 4,
        description: 'Morning coffee',
      })
    })
    expect(
      await screen.findByRole('button', { name: 'Review row 1: Morning coffee' })
    ).toBeVisible()
    expect(
      within(screen.getByTestId('csv-row-detail-summary')).getByRole('heading', {
        name: 'Morning coffee',
      })
    ).toBeInTheDocument()
    expect(onSessionChange).toHaveBeenCalledWith(updatedSession)
  })

  it('keeps the resolved page visible without a skeleton while the next page loads', async () => {
    const nextPage = deferred<CsvImportRowsResponse>()
    vi.mocked(getCsvImportRows)
      .mockResolvedValueOnce(page([makeRow()], { page: 1, page_size: 1, total: 2, pages: 2 }))
      .mockReturnValueOnce(nextPage.promise)
      .mockResolvedValueOnce(page([makeRow()], { page: 1, page_size: 1, total: 1, pages: 1 }))
    vi.mocked(updateCsvImportRowDecisions).mockResolvedValue(
      makeSession({
        version: 5,
        counts: {
          total: 2,
          importable: 2,
          included: 0,
          excluded: 1,
          duplicates: 0,
          exceptions: 1,
          to_review: 1,
        },
      })
    )

    render(
      <CsvImportReviewWorkspace session={makeSession()} pageSize={1} onSessionChange={vi.fn()} />
    )

    expect(await screen.findByRole('button', { name: 'Review row 1: Coffee' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))

    await waitFor(() => expect(getCsvImportRows).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('button', { name: 'Review row 1: Coffee' })).toBeDisabled()
    expect(screen.getByText('Page 1 of 2').parentElement).toHaveTextContent('2 rows')
    expect(screen.getByText('Updating rows…')).toBeInTheDocument()
    expect(screen.queryByTestId('csv-review-skeleton')).not.toBeInTheDocument()

    nextPage.resolve(
      page([makeRow({ id: 'row-2', row_number: 2, description: 'Groceries' })], {
        page: 2,
        page_size: 1,
        total: 2,
        pages: 2,
      })
    )
    expect(await screen.findByRole('button', { name: 'Review row 2: Groceries' })).toBeEnabled()
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument()

    // Exclude leaves To review; Include would stay (Status may still be incomplete).
    fireEvent.click(screen.getByRole('button', { name: 'Exclude row' }))
    await waitFor(() => expect(getCsvImportRows).toHaveBeenCalledTimes(3))
    expect(await screen.findByText('Page 1 of 1')).toBeInTheDocument()
    expect(screen.getByText('Page 1 of 1').parentElement).toHaveTextContent('1 row')
  })

  it('routes optionless schema questions to setup and preserves a debit-credit mapping round trip', async () => {
    const session = makeSession({
      mapping: {
        fields: [
          {
            canonical_field: 'amount',
            source_columns: ['Debit', 'Credit'],
            transformation: 'debit_credit',
            confidence: 0.91,
          },
        ],
        amount_direction: 'debit_credit',
      },
      questions: [
        {
          id: 'review-schema-plan',
          prompt: 'AI file-schema analysis needs review before deterministic import.',
        },
      ],
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({ raw: { Debit: '42.00' } }),
        makeRow({
          id: 'row-2',
          row_number: 2,
          raw: { Credit: '20.00', 'Posting Date': '2026-06-04' },
        }),
      ])
    )
    const savedSession = makeSession({ ...session, version: 5 })
    const queuedSession = makeSession({ ...session, status: 'queued', version: 6 })
    vi.mocked(updateCsvImportMapping).mockResolvedValue(savedSession)
    vi.mocked(reanalyzeCsvImport).mockResolvedValue(queuedSession)

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(
      await screen.findByText('AI file-schema analysis needs review before deterministic import.')
    ).toBeInTheDocument()
    const creditSelect = await screen.findByLabelText('Vestry field for Credit')
    expect(creditSelect).toHaveValue('credit')
    expect(screen.getByLabelText('Vestry field for Posting Date')).toHaveValue('')
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping and reanalyze' }))

    await waitFor(() => expect(updateCsvImportMapping).toHaveBeenCalledOnce())
    const mapping = vi.mocked(updateCsvImportMapping).mock.calls[0][1].mapping
    expect(mapping.fields).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ canonical_field: 'debit', source_columns: ['Debit'] }),
        expect.objectContaining({ canonical_field: 'credit', source_columns: ['Credit'] }),
      ])
    )
    expect(mapping.fields).not.toEqual(
      expect.arrayContaining([expect.objectContaining({ canonical_field: 'amount' })])
    )
    expect(reanalyzeCsvImport).toHaveBeenCalledWith('import-1', 5)
  })

  it('shows transfer flow and settlement facts while blocking an invalid same-account include', async () => {
    const transferRow = makeRow({
      description: 'Currency transfer',
      amount: 533.37,
      currency: 'HKD',
      settled_amount: 10000,
      settled_currency: 'JPY',
      transaction_type: 'transfer',
      counter_account: { id: 'account-1', name: 'HSBC Current' },
      category: null,
      semantic: {
        layer: 2,
        status: 'paired',
        classification: 'transfer',
        confidence: 0.97,
        reason: 'Paired with the receiving side of the transfer.',
        related_row_numbers: [416],
      },
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([transferRow]))

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    expect(await screen.findByText('Accounts')).toBeInTheDocument()
    expect(screen.queryByText('From account')).not.toBeInTheDocument()
    expect(screen.queryByText('To account')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Related' })).toBeInTheDocument()
    expect(screen.getByText('CSV row 416')).toBeInTheDocument()
    expect(screen.getByText('Amounts')).toBeInTheDocument()
    expect(screen.queryByText('Sent')).not.toBeInTheDocument()
    expect(screen.queryByText('Received')).not.toBeInTheDocument()
    expect(screen.getByText(/a different destination account/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Include row' })).toBeDisabled()
    expect(screen.queryByText('Category')).not.toBeInTheDocument()
  })

  it('blocks include while a transfer is missing cross-currency settlement', async () => {
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          description: 'Currency transfer',
          transaction_type: 'transfer',
          account: { id: 'account-1', name: 'HKD account' },
          counter_account: { id: 'account-2', name: 'USD account' },
          issues: [
            'This transfer moves from HKD to USD. Map the actual received amount or executed FX rate in File setup, or exclude this row.',
          ],
        }),
      ])
    )

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    expect(await screen.findByText(/This transfer moves from HKD to USD/)).toBeInTheDocument()
    expect(screen.getByText(/valid FX settlement details/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Include row' })).toBeDisabled()
  })

  it('blocks a missing historical FX row and maps statement settlement in File setup', async () => {
    const row = makeRow({
      currency: 'USD',
      issues: [
        'Historical FX is unavailable for USD/HKD on 2026-06-03. Map an actual settled amount or executed FX rate in File setup, or exclude this row.',
      ],
      raw: {
        Date: '2026-06-03',
        Amount: '-42',
        'Statement settled': '327.60',
      },
    })
    const session = makeSession({
      mapping: {
        fields: [
          { canonical_field: 'date', source_columns: ['Date'], confidence: 1 },
          { canonical_field: 'amount', source_columns: ['Amount'], confidence: 1 },
        ],
        requires_historical_fx_input: true,
      },
      questions: [{ id: 'rows', prompt: 'Resolve pending rows before importing.' }],
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([row]))
    vi.mocked(updateCsvImportMapping).mockResolvedValue(makeSession({ ...session, version: 5 }))
    vi.mocked(reanalyzeCsvImport).mockResolvedValue(
      makeSession({ ...session, status: 'queued', version: 6 })
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(await screen.findByText(/Historical FX is unavailable/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Include row' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Mapping' }))

    const settledAmount = await screen.findByLabelText('Source column for Actual settled amount')
    fireEvent.change(settledAmount, { target: { value: 'Statement settled' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping and reanalyze' }))

    await waitFor(() => expect(updateCsvImportMapping).toHaveBeenCalledOnce())
    expect(vi.mocked(updateCsvImportMapping).mock.calls[0][1].mapping.fields).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          canonical_field: 'settled_amount',
          source_columns: ['Statement settled'],
        }),
      ])
    )
  })

  it('keeps Mapping open when the page controls setupOpen', async () => {
    const session = makeSession({
      status: 'ready',
      counts: {
        total: 1,
        importable: 1,
        included: 1,
        excluded: 0,
        duplicates: 0,
        exceptions: 0,
      },
      mapping: {
        fields: [
          { canonical_field: 'date', source_columns: ['Date'], confidence: 1 },
          { canonical_field: 'amount', source_columns: ['Amount'], confidence: 1 },
        ],
      },
      questions: [],
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow({ decision: 'include' })]))

    function Harness() {
      const [setupOpen, setSetupOpen] = useState(false)
      return (
        <CsvImportReviewWorkspace
          session={session}
          setupOpen={setupOpen}
          onSetupOpenChange={setSetupOpen}
          onSessionChange={vi.fn()}
        />
      )
    }

    render(<Harness />)

    fireEvent.click(await screen.findByRole('button', { name: 'Mapping' }))
    expect(await screen.findByRole('heading', { name: 'Column mapping' })).toBeInTheDocument()

    await act(async () => {
      await Promise.resolve()
    })
    expect(screen.getByRole('heading', { name: 'Column mapping' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Mapping' })).not.toBeInTheDocument()
  })

  it('keeps final import unavailable when the included preview fails', async () => {
    const includedRow = makeRow({ decision: 'include' })
    const session = makeSession({
      status: 'ready',
      counts: {
        total: 1,
        importable: 1,
        included: 1,
        excluded: 0,
        duplicates: 0,
        exceptions: 0,
      },
      allowed_actions: ['view', 'approve'],
      account_matches: [
        {
          source_value: 'HSBC Current',
          entity_id: 'account-1',
          entity_name: 'HSBC Current',
          resolution: 'reuse',
        },
        {
          source_value: 'Cash',
          entity_name: 'Cash',
          resolution: 'create',
        },
      ],
      category_matches: [
        {
          source_value: 'Dining',
          entity_id: 'category-1',
          entity_name: 'Dining',
          path: ['Expenses', 'Dining'],
          resolution: 'reuse',
        },
        {
          source_value: 'Travel',
          entity_name: 'Travel',
          path: ['Expenses', 'Travel'],
          resolution: 'create',
        },
      ],
    })
    vi.mocked(getCsvImportRows)
      .mockResolvedValueOnce(page([includedRow], { total: 1 }))
      .mockRejectedValueOnce(new Error('Preview unavailable'))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Continue to confirm' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Preview unavailable')
    expect(screen.getByRole('button', { name: 'Import 1 transaction' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Retry preview' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Back to review' })).toBeEnabled()
  })

  it('loads an included preview, requires a second confirmation, and reuses the approval key on retry', async () => {
    const includedRow = makeRow({ decision: 'include', confidence: 0.94 })
    const includedTransfer = makeRow({
      id: 'row-2',
      row_number: 2,
      description: 'Currency transfer',
      decision: 'include',
      amount: 533.37,
      currency: 'HKD',
      settled_amount: 10000,
      settled_currency: 'JPY',
      transaction_type: 'transfer',
      counter_account: { id: 'account-2', name: 'Cash' },
      category: null,
      semantic: {
        layer: 2,
        status: 'paired',
        classification: 'transfer',
        confidence: 0.97,
        reason: 'Paired with the receiving side of the transfer.',
        related_row_numbers: [416],
      },
    })
    const session = makeSession({
      status: 'ready',
      counts: {
        total: 2,
        importable: 2,
        included: 2,
        excluded: 0,
        duplicates: 0,
        exceptions: 0,
      },
      allowed_actions: ['view', 'approve'],
      account_matches: [
        {
          source_value: 'HSBC Current',
          entity_id: 'account-1',
          entity_name: 'HSBC Current',
          resolution: 'reuse',
        },
        {
          source_value: 'Cash',
          entity_name: 'Cash',
          resolution: 'create',
        },
      ],
      category_matches: [
        {
          source_value: 'Dining',
          entity_id: 'category-1',
          entity_name: 'Dining',
          path: ['Expenses', 'Dining'],
          resolution: 'reuse',
        },
        {
          source_value: 'Travel',
          entity_name: 'Travel',
          path: ['Expenses', 'Travel'],
          resolution: 'create',
        },
      ],
    })
    vi.mocked(getCsvImportRows).mockImplementation((_id, filters) => {
      if (filters.decision === 'include') {
        return Promise.resolve(page([includedRow, includedTransfer], { total: 2 }))
      }
      return Promise.resolve(page([includedRow, includedTransfer], { total: 2 }))
    })
    const committingSession = makeSession({ ...session, status: 'committing', version: 5 })
    const backgroundApproval = deferred<CsvImportSession>()
    vi.mocked(approveCsvImport)
      .mockRejectedValueOnce(new Error('Approval could not be submitted'))
      .mockReturnValueOnce(backgroundApproval.promise)
    const onSessionChange = vi.fn()

    render(<CsvImportReviewWorkspace session={session} onSessionChange={onSessionChange} />)

    const reviewQueue = await screen.findByRole('table', { name: 'CSV rows awaiting review' })
    expect(within(reviewQueue).getAllByLabelText('Included')).toHaveLength(2)
    expect(
      within(reviewQueue).queryByText('This row is currently included in the import.')
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continue to confirm' }))
    expect(approveCsvImport).not.toHaveBeenCalled()
    expect(
      await screen.findByRole('table', { name: 'Included transaction preview' })
    ).toBeInTheDocument()
    const facts = screen.getByRole('region', { name: 'Import facts' })
    const accounts = within(facts).getByText('Accounts').parentElement
    const categories = within(facts).getByText('Categories').parentElement
    expect(accounts).toHaveTextContent('HSBC Current; Cash')
    expect(categories).toHaveTextContent('Expenses / Dining; Expenses / Travel')
    expect(accounts).not.toHaveTextContent(/Reused|Will create/)
    expect(categories).not.toHaveTextContent(/Reused|Will create/)
    expect(screen.getByText('HSBC Current → Cash')).toBeInTheDocument()
    expect(screen.getByText(/Related row 416/)).toBeInTheDocument()
    expect(screen.getByText(/Sent/)).toBeInTheDocument()
    expect(screen.getByText(/Received/)).toBeInTheDocument()
    const confirmCard = screen.getByTestId('csv-confirm-card')
    expect(confirmCard).toHaveClass('max-w-4xl')
    expect(confirmCard.className).not.toContain('rounded-[16px]')
    expect(confirmCard.className).not.toContain('border-zinc-200')
    expect(confirmCard.parentElement).toHaveClass('px-6', 'lg:px-8')
    expect(screen.queryByText('Final approval')).not.toBeInTheDocument()
    expect(screen.queryByText('Check this batch before importing')).not.toBeInTheDocument()
    expect(screen.queryByText('This is the final approval step.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Back to review' }).closest('footer')).toHaveClass(
      'px-6',
      'lg:px-8'
    )
    expect(getCsvImportRows).toHaveBeenCalledWith(
      'import-1',
      { page: 1, page_size: 10, decision: 'include' },
      expect.any(AbortSignal)
    )

    fireEvent.click(screen.getByRole('button', { name: 'Import 2 transactions' }))
    expect(await screen.findByText('Approval could not be submitted')).toBeInTheDocument()
    const firstKey = vi.mocked(approveCsvImport).mock.calls[0][1].idempotency_key

    fireEvent.click(screen.getByRole('button', { name: 'Import 2 transactions' }))
    await waitFor(() => expect(approveCsvImport).toHaveBeenCalledTimes(2))
    expect(vi.mocked(approveCsvImport).mock.calls[1][1].idempotency_key).toBe(firstKey)
    expect(screen.getByRole('progressbar', { name: 'Background import progress' })).toHaveAttribute(
      'aria-valuetext',
      'Starting background import'
    )
    expect(onSessionChange).not.toHaveBeenCalled()

    await act(async () => backgroundApproval.resolve(committingSession))

    expect(
      await screen.findByRole('progressbar', { name: 'Background import progress' })
    ).toHaveAttribute('aria-valuetext', 'Import in progress')
    expect(onSessionChange).toHaveBeenCalledWith(committingSession)
  })

  it('reloads the latest session and rows after a stale-version response', async () => {
    const row = makeRow({ decision: 'include', issues: [], confidence: 0.96 })
    const session = makeSession({
      status: 'ready',
      counts: { ...makeSession().counts, included: 1, exceptions: 0 },
      allowed_actions: ['view', 'edit_decisions', 'approve'],
    })
    const latest = makeSession({
      ...session,
      version: 5,
      counts: { ...session.counts, included: 0, excluded: 1 },
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([row]))
    vi.mocked(updateCsvImportRowDecisions).mockRejectedValue(
      new ApiError(409, 'CSV import version is stale', {
        detail: { current_version: 5 },
      })
    )
    vi.mocked(getCsvImport).mockResolvedValue(latest)
    const onSessionChange = vi.fn()

    render(<CsvImportReviewWorkspace session={session} onSessionChange={onSessionChange} />)
    await screen.findByRole('button', { name: 'Review row 1: Coffee' })
    fireEvent.click(screen.getByRole('button', { name: 'Exclude row' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'This import changed elsewhere. The latest version is now loaded.'
    )
    expect(getCsvImport).toHaveBeenCalledWith('import-1')
    expect(onSessionChange).toHaveBeenCalledWith(latest)
    await waitFor(() => expect(getCsvImportRows).toHaveBeenCalledTimes(2))
  })

  it('keeps technical commit details out of the failed-state UI', () => {
    render(
      <CsvImportReviewWorkspace
        session={makeSession({
          status: 'failed',
          error:
            "TransactionWriteService.__init__() got an unexpected keyword argument 'profile_user_id'",
        })}
        onSessionChange={vi.fn()}
      />
    )

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Vestry could not post this batch. No ledger entries were posted.'
    )
    expect(screen.queryByText(/profile_user_id/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry analysis' })).toBeInTheDocument()
  })

  it('explains how to resolve a legacy cross-currency commit failure', () => {
    render(
      <CsvImportReviewWorkspace
        session={makeSession({
          status: 'failed',
          error:
            'Cross-currency transfer requires the actual received amount in the destination account',
        })}
        onSessionChange={vi.fn()}
      />
    )

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Retry analysis to identify the affected transfers. Then map the actual received amount or executed FX rate in Mapping, or exclude those rows.'
    )
    expect(screen.getByRole('button', { name: 'Review affected transfers' })).toBeInTheDocument()
  })

  it('loads recurring proposals inside the committed receipt and handles both decisions', async () => {
    const netflix = makeProposalGroup({ group_id: 'proposal-netflix', title: 'Netflix' })
    const icloud = makeProposalGroup({ group_id: 'proposal-icloud', title: 'iCloud' })
    const committed = makeSession({
      status: 'committed',
      counts: {
        total: 2,
        importable: 2,
        included: 2,
        excluded: 0,
        duplicates: 0,
        exceptions: 0,
        committed: 2,
      },
      proposal_groups: [
        {
          group_id: netflix.group_id,
          kind: netflix.kind,
          title: netflix.title,
          status: netflix.status,
          item_count: 1,
        },
        {
          group_id: icloud.group_id,
          kind: icloud.kind,
          title: icloud.title,
          status: icloud.status,
          item_count: 1,
        },
      ],
    })
    vi.mocked(getCsvImportProposalGroup).mockImplementation((groupId) => {
      if (groupId === netflix.group_id) return Promise.resolve(netflix)
      return Promise.resolve(icloud)
    })
    vi.mocked(approveCsvImportProposalGroup).mockResolvedValue({
      ...netflix,
      status: 'approved',
      version: 3,
    })
    vi.mocked(rejectCsvImportProposalGroup).mockResolvedValue({
      ...icloud,
      status: 'rejected',
      version: 3,
    })

    render(<CsvImportReviewWorkspace session={committed} onSessionChange={vi.fn()} />)

    expect(
      await screen.findByRole('heading', { name: 'Recurring items to review' })
    ).toBeInTheDocument()
    expect(screen.getByRole('article', { name: 'Proposal: Netflix' })).toBeInTheDocument()
    expect(screen.getByRole('article', { name: 'Proposal: iCloud' })).toBeInTheDocument()
    expect(screen.queryByText(/chat/i)).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Approve Netflix' }))
    await waitFor(() =>
      expect(approveCsvImportProposalGroup).toHaveBeenCalledWith('proposal-netflix', 2)
    )
    expect(
      within(screen.getByRole('article', { name: 'Proposal: Netflix' })).getByText('approved')
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Reject iCloud' }))
    await waitFor(() =>
      expect(rejectCsvImportProposalGroup).toHaveBeenCalledWith('proposal-icloud', 2)
    )
    expect(
      within(screen.getByRole('article', { name: 'Proposal: iCloud' })).getByText('rejected')
    ).toBeInTheDocument()
  })

  it('gates row review behind accounts then categories confirmation', async () => {
    const unconfirmed = makeSession({
      entity_setup: {
        accounts_confirmed_at: null,
        categories_confirmed_at: null,
      },
    })
    const accountsDone = makeSession({
      version: 5,
      entity_setup: {
        accounts_confirmed_at: '2026-07-17T01:00:30Z',
        categories_confirmed_at: null,
      },
    })
    const categoriesDone = makeSession({
      version: 6,
      entity_setup: {
        accounts_confirmed_at: '2026-07-17T01:00:30Z',
        categories_confirmed_at: '2026-07-17T01:00:45Z',
        category_source: 'csv',
      },
    })
    vi.mocked(confirmCsvImportAccounts).mockResolvedValue(accountsDone)
    vi.mocked(confirmCsvImportCategories).mockResolvedValue(categoriesDone)
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow()]))
    const onSessionChange = vi.fn()

    const { rerender } = render(
      <CsvImportReviewWorkspace
        session={unconfirmed}
        onSessionChange={onSessionChange}
      />
    )

    expect(screen.getByTestId('csv-accounts-confirm')).toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'CSV rows awaiting review' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm accounts' }))

    await waitFor(() => {
      expect(confirmCsvImportAccounts).toHaveBeenCalledWith(
        'import-1',
        expect.objectContaining({ version: 4 })
      )
      expect(onSessionChange).toHaveBeenCalledWith(accountsDone)
    })

    rerender(
      <CsvImportReviewWorkspace
        session={accountsDone}
        onSessionChange={onSessionChange}
      />
    )
    expect(await screen.findByTestId('csv-categories-confirm')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm categories' }))

    await waitFor(() => {
      expect(confirmCsvImportCategories).toHaveBeenCalled()
      expect(onSessionChange).toHaveBeenCalledWith(categoriesDone)
    })

    rerender(
      <CsvImportReviewWorkspace
        session={categoriesDone}
        onSessionChange={onSessionChange}
      />
    )
    expect(
      await screen.findByRole('table', { name: 'CSV rows awaiting review' })
    ).toBeInTheDocument()
  })

  it('refreshes a committed receipt until post-commit proposal references are durable', async () => {
    vi.useFakeTimers()
    const committed = makeSession({
      status: 'committed',
      counts: {
        total: 1,
        importable: 1,
        included: 1,
        excluded: 0,
        duplicates: 0,
        exceptions: 0,
        committed: 1,
      },
      proposal_groups: [],
    })
    const withProposal = makeSession({
      ...committed,
      version: 6,
      proposal_groups: [
        {
          group_id: 'proposal-netflix',
          kind: 'create_subscription',
          title: 'Netflix',
          status: 'pending',
          item_count: 1,
        },
      ],
    })
    vi.mocked(getCsvImport).mockResolvedValueOnce(committed).mockResolvedValueOnce(withProposal)
    const onSessionChange = vi.fn()

    render(<CsvImportReviewWorkspace session={committed} onSessionChange={onSessionChange} />)

    await act(async () => {
      vi.advanceTimersByTime(750)
      await Promise.resolve()
    })
    expect(getCsvImport).toHaveBeenCalledTimes(1)
    expect(onSessionChange).not.toHaveBeenCalled()

    await act(async () => {
      vi.advanceTimersByTime(1500)
      await Promise.resolve()
    })
    expect(getCsvImport).toHaveBeenCalledTimes(2)
    expect(onSessionChange).toHaveBeenCalledWith(withProposal)
    vi.useRealTimers()
  })
})
