import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { ApiError } from '@/shared/api'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  fireEvent,
  screen,
  render as testingRender,
  waitFor,
  within,
} from '@testing-library/react'
import { type ReactElement, useState } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CsvImportReviewWorkspace } from './CsvImportReviewWorkspace'
import {
  acceptCsvReviewResolutionRows,
  approveCsvImport,
  approveCsvImportProposalGroup,
  assignCsvImportRows,
  confirmCsvImportAccounts,
  confirmCsvImportCategories,
  getCsvImport,
  getCsvImportProposalGroup,
  getCsvImportRow,
  getCsvImportRows,
  getCsvImportRowsBatch,
  getCsvReviewResolution,
  getLatestActiveCsvReviewResolution,
  listCsvImportAccountOptions,
  listCsvImportCategoryOptions,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
  retryCsvImport,
  reviewCsvImportRecurringCandidate,
  startCsvReviewResolution,
  updateCsvImportDuplicateDecisions,
  updateCsvImportMapping,
  updateCsvImportRow,
  updateCsvImportRowCurrency,
  updateCsvImportRowDecisions,
  updateCsvImportRowSettlement,
} from './api'
import type { CsvImportRow, CsvImportRowsResponse, CsvImportSession } from './types'

const toast = vi.hoisted(() => ({ error: vi.fn() }))
const accountsQueryMocks = vi.hoisted(() => ({
  useListAccountsAccountsGet: vi.fn(),
}))
const resolutionStreamMocks = vi.hoisted(() => ({
  handlers: null as null | {
    onSnapshot: (run: unknown) => void
    onRow: (event: unknown) => void
    onProtocolError?: (error: Error) => void
  },
  subscribe: vi.fn(),
}))

vi.mock('sonner', () => ({ toast }))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  getListAccountsAccountsGetQueryKey: () => ['/accounts'],
  useListAccountsAccountsGet: accountsQueryMocks.useListAccountsAccountsGet,
}))

vi.mock('./api', () => ({
  acceptCsvReviewResolution: vi.fn(),
  acceptCsvReviewResolutionRows: vi.fn(),
  approveCsvImport: vi.fn(),
  approveCsvImportProposalGroup: vi.fn(),
  assignCsvImportRows: vi.fn(),
  confirmCsvImportAccounts: vi.fn(),
  confirmCsvImportCategories: vi.fn(),
  csvImportLedgerAccountsFromResponse: vi.fn(() => []),
  getCsvImport: vi.fn(),
  getCsvImportProposalGroup: vi.fn(),
  getCsvImportRow: vi.fn(),
  getCsvImportRows: vi.fn(),
  getCsvImportRowsBatch: vi.fn(),
  getLatestActiveCsvReviewResolution: vi.fn(),
  getCsvReviewResolution: vi.fn(),
  listCsvImportAccountOptions: vi.fn(),
  listCsvImportCategoryOptions: vi.fn(),
  listCsvImportCategoryStrategies: vi.fn(),
  reanalyzeCsvImport: vi.fn(),
  reviewCsvImportRecurringCandidate: vi.fn(),
  rejectCsvReviewResolutionItem: vi.fn(),
  rejectCsvImportProposalGroup: vi.fn(),
  retryCsvImport: vi.fn(),
  startCsvReviewResolution: vi.fn(),
  updateCsvImportDuplicateDecisions: vi.fn(),
  updateCsvImportMapping: vi.fn(),
  updateCsvImportRow: vi.fn(),
  updateCsvImportRowCurrency: vi.fn(),
  updateCsvImportRowDecisions: vi.fn(),
  updateCsvImportRowSettlement: vi.fn(),
}))

vi.mock('./reviewResolutionStream', () => ({
  subscribeCsvReviewResolution: resolutionStreamMocks.subscribe,
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({
    data: {
      items: [
        {
          id: 'category-1',
          name: 'Dining',
          type: 'expense',
          parent_id: null,
          full_path: 'Dining',
          depth: 0,
          is_leaf: false,
          is_budgetable: true,
          color: '#A1A1AA',
        },
        {
          id: 'category-1-child',
          name: 'Dinner out',
          type: 'expense',
          parent_id: 'category-1',
          full_path: 'Dining / Dinner out',
          depth: 1,
          is_leaf: true,
          is_budgetable: true,
          color: '#A1A1AA',
        },
        {
          id: 'category-2',
          name: 'Travel',
          type: 'expense',
          parent_id: null,
          full_path: 'Expenses / Travel',
          depth: 0,
          is_leaf: true,
          is_budgetable: true,
          color: '#A1A1AA',
        },
      ],
      total: 3,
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

function render(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  return testingRender(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  })
}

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
      mapping_confirmed_at: '2026-07-17T01:00:15Z',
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
  const row: CsvImportRow = {
    id: 'row-1',
    row_number: 1,
    date: '2026-06-03',
    description: 'Coffee',
    amount: -42,
    currency: 'HKD',
    account: { id: 'account-1', name: 'HSBC Current' },
    category: { id: 'category-1', name: 'Dining', path: ['Expenses', 'Dining'] },
    transaction_type: 'expense',
    decision: 'include',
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
  // Server-shaped response doubles: real rows always carry structured issue
  // details plus a backend-computed readiness structure.
  row.issue_details ??= row.issues.map((message) => ({
    code: 'unknown',
    message,
    field: null,
  }))
  if (!row.readiness) {
    const transfer = row.transaction_type === 'transfer'
    const checklist = [
      { id: 'date', label: 'Date', done: Boolean(row.date) },
      { id: 'amount', label: 'Amount', done: Boolean(row.amount) },
      { id: 'currency', label: 'Currency', done: Boolean(row.currency) },
      { id: 'account', label: 'Account', done: Boolean(row.account) },
      {
        id: 'type',
        label: 'Type',
        done: ['expense', 'income', 'transfer'].includes(row.transaction_type ?? ''),
      },
      transfer
        ? { id: 'destination', label: 'Destination', done: Boolean(row.counter_account) }
        : { id: 'category', label: 'Category', done: Boolean(row.category) },
    ]
    row.readiness = {
      complete: checklist.every((item) => item.done),
      blockers: [],
      checklist,
    }
  }
  return row
}

function page(
  items: CsvImportRow[],
  overrides: Partial<CsvImportRowsResponse> = {}
): CsvImportRowsResponse {
  const transactionTypeCounts = items.reduce(
    (counts, row) => {
      counts[row.transaction_type] += 1
      return counts
    },
    { expense: 0, income: 0, transfer: 0 }
  )
  return {
    items,
    page: 1,
    page_size: 50,
    total: items.length,
    pages: 1,
    transaction_type_counts: transactionTypeCounts,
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
    resolutionStreamMocks.handlers = null
    resolutionStreamMocks.subscribe.mockImplementation((_sessionId, _runId, handlers) => {
      resolutionStreamMocks.handlers = handlers
      return vi.fn()
    })
    toast.error.mockReset()
    vi.mocked(getCsvImport).mockReset()
    vi.mocked(getCsvImportProposalGroup).mockReset()
    vi.mocked(getCsvImportRow).mockRejectedValue(new Error('row not configured'))
    vi.mocked(getCsvImportRowsBatch).mockRejectedValue(new Error('rows not configured'))
    vi.mocked(getLatestActiveCsvReviewResolution).mockResolvedValue(null)
    vi.mocked(approveCsvImportProposalGroup).mockReset()
    vi.mocked(rejectCsvImportProposalGroup).mockReset()
    vi.mocked(listCsvImportAccountOptions).mockResolvedValue([])
    vi.mocked(listCsvImportCategoryOptions).mockResolvedValue([])
    accountsQueryMocks.useListAccountsAccountsGet.mockReturnValue({ data: [] })
  })

  it('groups review filters into labeled rows', async () => {
    vi.mocked(getCsvImportRows).mockResolvedValueOnce(page([makeRow()]))

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    const rows = await screen.findByRole('group', { name: 'Row filter' })
    const decisions = screen.getByRole('group', { name: 'Decision filter' })
    const types = screen.getByRole('group', { name: 'Transaction type filter' })
    const intelligence = screen.getByRole('group', { name: 'Intelligence filter' })

    expect(rows.parentElement).toHaveTextContent('Rows')
    expect(within(rows).getByRole('button', { name: /To review/ })).toBeInTheDocument()
    expect(within(rows).getByRole('button', { name: /All rows/ })).toBeInTheDocument()
    expect(decisions.parentElement).toHaveTextContent('Decision')
    expect(within(decisions).getByRole('button', { name: /Included/ })).toBeInTheDocument()
    expect(within(decisions).getByRole('button', { name: /Excluded/ })).toBeInTheDocument()
    expect(types.parentElement).toHaveTextContent('Type')
    expect(within(types).getByRole('button', { name: /Expense/ })).toBeInTheDocument()
    expect(within(types).getByRole('button', { name: /Income/ })).toBeInTheDocument()
    expect(intelligence.parentElement).toHaveTextContent('Intelligence')
    expect(within(intelligence).getByRole('button', { name: /Unprocessed/ })).toBeInTheDocument()
    expect(within(intelligence).getByRole('button', { name: /Recurring/ })).toBeInTheDocument()
  })

  it('renders mapping and detail-column controls in the workspace header action target', async () => {
    vi.mocked(getCsvImportRows).mockResolvedValueOnce(page([makeRow()]))
    const session = makeSession({
      mapping: {
        fields: [{ canonical_field: 'date', source_columns: ['Date'], confidence: 1 }],
      },
    })

    function HeaderHarness() {
      const [headerActionsContainer, setHeaderActionsContainer] = useState<HTMLDivElement | null>(
        null
      )
      return (
        <>
          <header data-testid="csv-workspace-header">
            <div ref={setHeaderActionsContainer} />
          </header>
          <CsvImportReviewWorkspace
            session={session}
            headerActionsContainer={headerActionsContainer}
            onSessionChange={vi.fn()}
          />
        </>
      )
    }

    render(<HeaderHarness />)

    await screen.findByRole('button', { name: 'Review row 1: Coffee' })
    const header = screen.getByTestId('csv-workspace-header')
    expect(within(header).getByRole('button', { name: 'Mapping' })).toBeInTheDocument()
    expect(
      within(header).getByRole('button', { name: /(?:Show|Hide) row details/ })
    ).toBeInTheDocument()
    expect(
      within(screen.getByRole('region', { name: 'CSV review workspace' })).queryByRole('button', {
        name: 'Mapping',
      })
    ).not.toBeInTheDocument()
  })

  it('defaults needs-input imports to the to-review queue and keeps the sidebar on the edited row', async () => {
    const rows = [
      makeRow({ decision: 'exclude' }),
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
    expect(within(queue).getAllByLabelText('Excluded')).toHaveLength(1)
    expect(within(queue).getAllByLabelText('Included')).toHaveLength(1)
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
    expect(
      screen.queryByRole('complementary', { name: 'Selected CSV row' })
    ).not.toBeInTheDocument()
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
    fireEvent.click(screen.getByRole('switch', { name: 'Include row' }))

    await waitFor(() => {
      expect(updateCsvImportRowDecisions).toHaveBeenCalledWith('import-1', {
        version: 4,
        decisions: [{ row_id: 'row-1', decision: 'include' }],
      })
    })
    // Edits must not auto-advance — sidebar stays until the user picks another row.
    expect(screen.getByRole('button', { name: 'Review row 1: Coffee' })).toHaveAttribute(
      'aria-current',
      'true'
    )
    expect(
      within(screen.getByTestId('csv-row-detail-summary')).getByRole('heading', { name: 'Coffee' })
    ).toBeInTheDocument()
    expect(onSessionChange).toHaveBeenCalledWith(updatedSession)
  })

  it('resolves only selected rows and exposes one bulk accept action', async () => {
    const row = makeRow({
      transaction_type: 'income',
      category: { id: 'category-transfer', name: 'Transfer', type: 'expense' },
      issues: ['Choose an income category; the selected category is expense.'],
      issue_details: [
        {
          code: 'category_type_mismatch',
          message: 'Choose an income category; the selected category is expense.',
          field: 'category',
        },
      ],
      readiness: {
        complete: false,
        blockers: [{ code: 'category_type_mismatch', label: 'an income category' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'category', label: 'Category', done: false },
        ],
      },
    })
    const suggestion = {
      id: 'suggestion-1',
      run_id: 'run-1',
      row_id: row.id,
      checklist_id: 'category',
      field: 'category' as const,
      proposed_value: { id: 'category-income', name: 'Salary', type: 'income' },
      source: 'ai' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      confidence: 0.94,
      evidence: 'Allowed leaf',
      status: 'resolved' as const,
    }
    const run = {
      id: 'run-1',
      session_id: 'import-1',
      base_session_version: 4,
      selection_hash: 'selection-run-1',
      selected_row_ids: [row.id],
      status: 'ready' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      row_statuses: { [row.id]: 'ready' },
      token_usage: {},
      error: null,
      items: [suggestion],
      created_at: '2026-07-18T10:00:00Z',
      updated_at: '2026-07-18T10:00:01Z',
    }
    vi.mocked(getCsvImportRows)
      .mockResolvedValueOnce(page([row]))
      .mockResolvedValue(
        page([
          {
            ...row,
            ai_resolution_status: 'ready',
            suggestions: [suggestion],
          },
        ])
      )
    vi.mocked(startCsvReviewResolution).mockResolvedValue(run)
    vi.mocked(acceptCsvReviewResolutionRows).mockResolvedValue({
      session: makeSession({ version: 5 }),
      accepted_item_count: 1,
    })

    render(
      <CsvImportReviewWorkspace session={makeSession()} pageSize={2} onSessionChange={vi.fn()} />
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Review row 1: Coffee' }))
    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByRole('button', { name: 'Intelligence Resolve' }))

    await waitFor(() =>
      expect(startCsvReviewResolution).toHaveBeenCalledWith('import-1', {
        version: 4,
        row_ids: [row.id],
      })
    )
    expect(screen.getByText(/glm-4\.7-flash is resolving 1 selected row/)).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Accept 1 fixes' })).toBeInTheDocument()
    expect(
      await screen.findAllByLabelText('Accept AI category Salary and the other fixes in this run')
    ).not.toHaveLength(0)

    fireEvent.click(screen.getByRole('button', { name: 'Accept 1 fixes' }))
    await waitFor(() =>
      expect(acceptCsvReviewResolutionRows).toHaveBeenCalledWith('import-1', 4, [row.id])
    )
  })

  it('drops an invalidated AI run and refreshes the row for another resolve', async () => {
    const row = makeRow({
      category: null,
      ai_resolution_status: 'unprocessed',
      issues: ['Choose a category.'],
      issue_details: [
        { code: 'missing_category', message: 'Choose a category.', field: 'category' },
      ],
    })
    const suggestion = {
      id: 'suggestion-stale',
      run_id: 'run-stale',
      row_id: row.id,
      checklist_id: 'category',
      field: 'category' as const,
      proposed_value: { id: 'category-1', name: 'Dining', type: 'expense' },
      source: 'ai' as const,
      confidence: 0.94,
      evidence: 'Allowed leaf',
      status: 'resolved' as const,
    }
    const run = {
      id: 'run-stale',
      session_id: 'import-1',
      base_session_version: 4,
      selection_hash: 'selection-run-stale',
      selected_row_ids: [row.id],
      status: 'ready' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      row_statuses: { [row.id]: 'ready' },
      token_usage: {},
      error: null,
      items: [suggestion],
      created_at: '2026-07-18T10:00:00Z',
      updated_at: '2026-07-18T10:00:01Z',
    }
    vi.mocked(getCsvImportRows)
      .mockResolvedValueOnce(page([row]))
      .mockResolvedValueOnce(
        page([{ ...row, ai_resolution_status: 'ready', suggestions: [suggestion] }])
      )
      .mockResolvedValue(page([row]))
    vi.mocked(startCsvReviewResolution).mockResolvedValue(run)
    vi.mocked(acceptCsvReviewResolutionRows).mockRejectedValue(
      new ApiError(409, 'A selected resolution no longer clears every review; run it again', {
        detail: 'A selected resolution no longer clears every review; run it again',
      })
    )

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)
    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByRole('button', { name: 'Intelligence Resolve' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Accept 1 fixes' }))

    await waitFor(() => expect(getCsvImportRows).toHaveBeenCalledTimes(3))
    expect(screen.queryByRole('button', { name: 'Accept 1 fixes' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('AI unprocessed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Intelligence Resolve' })).toBeEnabled()
  })

  it('uses one live stream and projects row events while a run remains working', async () => {
    const row = makeRow({
      category: null,
      ai_resolution_status: 'unprocessed',
      issues: ['Choose a category.'],
      issue_details: [
        { code: 'missing_category', message: 'Choose a category.', field: 'category' },
      ],
    })
    const workingRun = {
      id: 'run-working',
      session_id: 'import-1',
      base_session_version: 4,
      selection_hash: 'selection-run-working',
      selected_row_ids: [row.id],
      status: 'working' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      row_statuses: { [row.id]: 'working' },
      token_usage: {},
      error: null,
      items: [],
      created_at: '2026-07-18T10:00:00Z',
      updated_at: '2026-07-18T10:00:01Z',
    }
    vi.mocked(getCsvImportRows).mockResolvedValue(page([row]))
    vi.mocked(startCsvReviewResolution).mockResolvedValue(workingRun)

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)
    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByRole('button', { name: 'Intelligence Resolve' }))

    await waitFor(() =>
      expect(resolutionStreamMocks.subscribe).toHaveBeenCalledWith(
        'import-1',
        'run-working',
        expect.any(Object)
      )
    )
    act(() => {
      resolutionStreamMocks.handlers?.onRow({
        event: 'row_resolved',
        run_id: 'run-working',
        session_id: 'import-1',
        row_id: row.id,
        row_status: 'ready',
        items: [
          {
            id: 'suggestion-live',
            run_id: 'run-working',
            row_id: row.id,
            checklist_id: 'category',
            field: 'category',
            proposed_value: { id: 'category-income', name: 'Salary', type: 'income' },
            source: 'resolution_agent',
            confidence: 0.94,
            evidence: 'Validated leaf category.',
            status: 'resolved',
          },
        ],
      })
    })
    expect(
      await screen.findAllByLabelText('Accept AI category Salary and the other fixes in this run')
    ).not.toHaveLength(0)
    expect(getCsvReviewResolution).not.toHaveBeenCalled()
  })

  it('restores the latest ready resolution and its selection after remount', async () => {
    const row = makeRow({
      category: null,
      ai_resolution_status: 'unprocessed',
      issues: ['Choose a category.'],
      issue_details: [
        { code: 'missing_category', message: 'Choose a category.', field: 'category' },
      ],
    })
    const suggestion = {
      id: 'suggestion-restored',
      run_id: 'run-restored',
      row_id: row.id,
      checklist_id: 'category',
      field: 'category' as const,
      proposed_value: { id: 'category-1', name: 'Dining', type: 'expense' },
      source: 'resolution_agent' as const,
      provider: 'openai',
      model: 'gpt-5.4-mini',
      confidence: 0.92,
      evidence: 'Validated leaf category.',
      status: 'resolved' as const,
    }
    const restoredRun = {
      id: 'run-restored',
      session_id: 'import-1',
      base_session_version: 4,
      selection_hash: 'selection-restored',
      selected_row_ids: [row.id],
      status: 'ready' as const,
      provider: 'openai',
      model: 'gpt-5.4-mini',
      row_statuses: { [row.id]: 'ready' },
      token_usage: {},
      trajectory: [],
      prompt_version: 'csv-resolution-agent-test-v1',
      error: null,
      items: [suggestion],
      created_at: '2026-08-04T10:00:00Z',
      updated_at: '2026-08-04T10:00:01Z',
    }
    vi.mocked(getCsvImportRows).mockResolvedValue(page([row]))
    vi.mocked(getLatestActiveCsvReviewResolution).mockResolvedValue(restoredRun)

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    expect(await screen.findByRole('button', { name: 'Accept 1 fixes' })).toBeEnabled()
    expect(screen.getByLabelText('Select row 1: Coffee')).toHaveAttribute('aria-checked', 'true')
    expect(getLatestActiveCsvReviewResolution).toHaveBeenCalledWith(
      'import-1',
      expect.any(AbortSignal)
    )
  })

  it('accepts ready AI fixes when the selection also contains rows that need the user', async () => {
    const readyRow = makeRow({
      id: 'row-ready',
      row_number: 1,
      category: null,
      ai_resolution_status: 'unprocessed',
      issues: ['Choose a category.'],
      issue_details: [
        { code: 'missing_category', message: 'Choose a category.', field: 'category' },
      ],
    })
    const needsUserRow = makeRow({
      id: 'row-needs-user',
      row_number: 2,
      description: 'Needs a manual category',
      category: null,
      ai_resolution_status: 'unprocessed',
      issues: ['Choose a category.'],
      issue_details: [
        { code: 'missing_category', message: 'Choose a category.', field: 'category' },
      ],
    })
    const suggestion = {
      id: 'suggestion-ready',
      run_id: 'run-mixed',
      row_id: readyRow.id,
      checklist_id: 'category',
      field: 'category' as const,
      proposed_value: { id: 'category-1', name: 'Dining', type: 'expense' },
      source: 'ai' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      confidence: 0.94,
      evidence: 'Allowed leaf',
      status: 'resolved' as const,
    }
    const run = {
      id: 'run-mixed',
      session_id: 'import-1',
      base_session_version: 4,
      selection_hash: 'selection-run-mixed',
      selected_row_ids: [readyRow.id, needsUserRow.id],
      status: 'ready' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      row_statuses: {
        [readyRow.id]: 'ready',
        [needsUserRow.id]: 'needs_user',
      },
      token_usage: {},
      error: null,
      items: [suggestion],
      created_at: '2026-07-18T10:00:00Z',
      updated_at: '2026-07-18T10:00:01Z',
    }
    const updatedSession = makeSession({ version: 5 })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([readyRow, needsUserRow]))
    vi.mocked(startCsvReviewResolution).mockResolvedValue(run)
    vi.mocked(acceptCsvReviewResolutionRows).mockResolvedValue({
      session: updatedSession,
      accepted_item_count: 1,
    })

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)
    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByLabelText('Select row 2: Needs a manual category'))
    fireEvent.click(screen.getByRole('button', { name: 'Intelligence Resolve' }))

    expect(await screen.findByRole('button', { name: 'Accept 1 fixes' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Accept 1 fixes' }))

    await waitFor(() =>
      expect(acceptCsvReviewResolutionRows).toHaveBeenCalledWith('import-1', 4, [readyRow.id])
    )
    await waitFor(() => {
      expect(screen.getByLabelText('Select row 1: Coffee')).not.toBeChecked()
      expect(screen.getByLabelText('Select row 2: Needs a manual category')).toBeChecked()
    })
  })

  it('keeps selected rows visible and dimmed after they leave the active filter', async () => {
    const row = makeRow({
      id: 'row-pin',
      row_number: 11,
      description: 'Pinned after resolve',
      category: null,
      ai_resolution_status: 'unprocessed',
      issues: ['Choose a category.'],
      issue_details: [
        { code: 'missing_category', message: 'Choose a category.', field: 'category' },
      ],
      readiness: {
        complete: false,
        blockers: [{ code: 'missing_category', label: 'Category' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'category', label: 'Category', done: false },
        ],
      },
    })
    const remaining = makeRow({
      id: 'row-remaining',
      row_number: 12,
      description: 'Still unprocessed',
      ai_resolution_status: 'unprocessed',
    })
    const suggestion = {
      id: 'suggestion-pin',
      run_id: 'run-pin',
      row_id: row.id,
      checklist_id: 'category',
      field: 'category' as const,
      proposed_value: { id: 'category-1', name: 'Dining', type: 'expense' },
      source: 'ai' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      confidence: 0.94,
      evidence: 'Allowed leaf',
      status: 'resolved' as const,
    }
    const run = {
      id: 'run-pin',
      session_id: 'import-1',
      base_session_version: 4,
      selection_hash: 'selection-run-pin',
      selected_row_ids: [row.id],
      status: 'ready' as const,
      provider: 'glm',
      model: 'glm-4.7-flash',
      row_statuses: { [row.id]: 'ready' },
      token_usage: {},
      error: null,
      items: [suggestion],
      created_at: '2026-07-18T10:00:00Z',
      updated_at: '2026-07-18T10:00:01Z',
    }
    let resolvedOnce = false
    vi.mocked(getCsvImportRows).mockImplementation(async (_id, filters) => {
      if (filters?.resolution_status === 'unprocessed') {
        if (resolvedOnce) {
          return page([remaining], {
            total: 1,
            resolution_status_counts: { unprocessed: 1, resolved: 1, needs_user: 0 },
          })
        }
        return page([row, remaining], {
          total: 2,
          resolution_status_counts: { unprocessed: 2, resolved: 0, needs_user: 0 },
        })
      }
      return page([row, remaining], { total: 2 })
    })
    vi.mocked(startCsvReviewResolution).mockImplementation(async () => {
      resolvedOnce = true
      return run
    })

    render(
      <CsvImportReviewWorkspace session={makeSession()} pageSize={2} onSessionChange={vi.fn()} />
    )

    fireEvent.click(await screen.findByRole('button', { name: /Unprocessed/ }))
    fireEvent.click(await screen.findByLabelText('Select row 11: Pinned after resolve'))
    expect(screen.getByText('1 selected')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Intelligence Resolve' }))
    await waitFor(() => expect(startCsvReviewResolution).toHaveBeenCalled())

    const pinned = await screen.findByLabelText('Select row 11: Pinned after resolve')
    expect(pinned.closest('[data-csv-review-row]')).toHaveAttribute(
      'data-csv-review-row-dimmed',
      'true'
    )
    expect(screen.getByText('1 selected')).toBeInTheDocument()
    expect(screen.getByLabelText('Select row 12: Still unprocessed')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Clear selection' }))
    await waitFor(() =>
      expect(screen.queryByLabelText('Select row 11: Pinned after resolve')).not.toBeInTheDocument()
    )
    expect(screen.getByLabelText('Select row 12: Still unprocessed')).toBeInTheDocument()
    expect(screen.queryByText('1 selected')).not.toBeInTheDocument()
  })

  it('filters AI failed rows on a dedicated Failed tab, not Needs you', async () => {
    const failed = makeRow({
      id: 'row-failed',
      row_number: 21,
      description: 'Resolver crashed',
      ai_resolution_status: 'failed',
    })
    const needsYou = makeRow({
      id: 'row-needs',
      row_number: 22,
      description: 'Needs a human',
      ai_resolution_status: 'needs_user',
    })
    vi.mocked(getCsvImportRows).mockImplementation(async (_id, filters) => {
      if (filters?.resolution_status === 'failed') {
        return page([failed], {
          total: 1,
          resolution_status_counts: {
            unprocessed: 0,
            resolved: 0,
            applied: 0,
            needs_user: 1,
            failed: 1,
          },
        })
      }
      if (filters?.resolution_status === 'needs_user') {
        return page([needsYou], {
          total: 1,
          resolution_status_counts: {
            unprocessed: 0,
            resolved: 0,
            applied: 0,
            needs_user: 1,
            failed: 1,
          },
        })
      }
      return page([failed, needsYou], {
        total: 2,
        resolution_status_counts: {
          unprocessed: 0,
          resolved: 0,
          applied: 0,
          needs_user: 1,
          failed: 1,
        },
      })
    })

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    expect(await screen.findByRole('button', { name: /Failed 1/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Needs you 1/ })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Failed 1/ }))
    await waitFor(() =>
      expect(getCsvImportRows).toHaveBeenCalledWith(
        'import-1',
        expect.objectContaining({ resolution_status: 'failed' }),
        expect.anything()
      )
    )
    expect(await screen.findByLabelText('Select row 21: Resolver crashed')).toBeInTheDocument()
    expect(screen.queryByLabelText('Select row 22: Needs a human')).not.toBeInTheDocument()
    const failedIcon = screen.getByLabelText('AI failed')
    expect(failedIcon).toBeInTheDocument()
    expect(failedIcon).toHaveClass('text-red-500')
  })

  it('paginates Resolved and Applied as separate AI resolution filters', async () => {
    const ready = makeRow({
      id: 'row-ready',
      row_number: 31,
      description: 'Ready to accept',
      ai_resolution_status: 'ready',
    })
    const applied = makeRow({
      id: 'row-applied',
      row_number: 32,
      description: 'Already applied',
      ai_resolution_status: 'accepted',
    })
    const counts = {
      unprocessed: 0,
      resolved: 1,
      applied: 1,
      needs_user: 0,
      failed: 0,
    }
    vi.mocked(getCsvImportRows).mockImplementation(async (_id, filters) => {
      if (filters?.resolution_status === 'resolved') {
        return page([ready], { page_size: 50, total: 1, resolution_status_counts: counts })
      }
      if (filters?.resolution_status === 'applied') {
        return page([applied], { page_size: 50, total: 1, resolution_status_counts: counts })
      }
      return page([ready, applied], {
        page_size: 50,
        total: 2,
        resolution_status_counts: counts,
      })
    })

    render(
      <CsvImportReviewWorkspace session={makeSession()} pageSize={50} onSessionChange={vi.fn()} />
    )

    expect(await screen.findByRole('button', { name: /Resolved 1/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Applied 1/ })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Resolved 1/ }))
    await waitFor(() =>
      expect(getCsvImportRows).toHaveBeenCalledWith(
        'import-1',
        expect.objectContaining({
          page: 1,
          page_size: 50,
          resolution_status: 'resolved',
        }),
        expect.anything()
      )
    )
    expect(await screen.findByLabelText('Select row 31: Ready to accept')).toBeInTheDocument()
    expect(screen.queryByLabelText('Select row 32: Already applied')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Applied 1/ }))
    await waitFor(() =>
      expect(getCsvImportRows).toHaveBeenCalledWith(
        'import-1',
        expect.objectContaining({
          page: 1,
          page_size: 50,
          resolution_status: 'applied',
        }),
        expect.anything()
      )
    )
    const appliedRequest = vi
      .mocked(getCsvImportRows)
      .mock.calls.find(([, filters]) => filters?.resolution_status === 'applied')
    expect(appliedRequest?.[1]).not.toHaveProperty('attention')
    expect(await screen.findByLabelText('Select row 32: Already applied')).toBeInTheDocument()
    expect(screen.queryByLabelText('Select row 31: Ready to accept')).not.toBeInTheDocument()
    expect(screen.getByLabelText('AI fixes applied')).toBeInTheDocument()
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

  it('combines the transaction type filter with the current review filter', async () => {
    const candidate = {
      id: 'recurring-coffee-plan',
      detected_kind: 'subscription' as const,
      review_status: 'pending' as const,
      classification: null,
      merchant: 'Coffee plan',
      cadence: 'monthly',
      amount: 42,
      currency: 'HKD',
      confidence: 0.92,
      occurrences: 3,
      row_numbers: [1, 8, 15],
      details: {
        name: 'Coffee plan',
        amount: '42',
        currency: 'HKD',
        schedule: {
          frequency: 'monthly' as const,
          effective_from: '2026-06-03',
          timezone: 'Asia/Hong_Kong',
          day_mode: 'day_of_month' as const,
          day_of_month: 3,
        },
      },
    }
    const session = makeSession({ recurring_candidates: [candidate] })
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page(
        [
          makeRow({
            recurring: candidate,
          }),
        ],
        { recurring_count: 1 }
      )
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Review row 1: Coffee' }))
    expect(screen.getByRole('button', { name: 'Expense 1' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Income 0' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Recurring 1' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Properties' }).parentElement).toHaveTextContent(
      'Monthly'
    )
    expect(screen.getAllByLabelText('3 recurring occurrences').length).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: 'Expense 1' }))

    await waitFor(() => {
      expect(getCsvImportRows).toHaveBeenLastCalledWith(
        session.id,
        {
          page: 1,
          page_size: 50,
          attention: 'incomplete',
          transaction_type: 'expense',
        },
        expect.any(AbortSignal)
      )
    })

    fireEvent.click(screen.getByRole('button', { name: /Included/i }))
    await waitFor(() => {
      expect(getCsvImportRows).toHaveBeenLastCalledWith(
        session.id,
        {
          page: 1,
          page_size: 50,
          decision: 'include',
          transaction_type: 'expense',
        },
        expect.any(AbortSignal)
      )
    })

    fireEvent.click(screen.getByRole('button', { name: 'Expense 1' }))
    await waitFor(() => {
      expect(getCsvImportRows).toHaveBeenLastCalledWith(
        session.id,
        { page: 1, page_size: 50, decision: 'include' },
        expect.any(AbortSignal)
      )
    })

    fireEvent.click(screen.getByRole('button', { name: 'Recurring 1' }))
    await waitFor(() => {
      expect(getCsvImportRows).toHaveBeenLastCalledWith(
        session.id,
        { page: 1, page_size: 50, decision: 'include', recurring_only: true },
        expect.any(AbortSignal)
      )
    })
    const recurringTable = screen.getByRole('table', { name: 'CSV rows awaiting review' })
    expect(recurringTable).toBeInTheDocument()
    expect(within(recurringTable).getByLabelText('3 recurring occurrences')).toHaveTextContent('3')
  })

  it('keeps recurring flags in the unified to-review queue and row detail', async () => {
    const candidates = Array.from({ length: 16 }, (_, index) => ({
      id: `recurring-${index + 1}`,
      detected_kind: 'subscription' as const,
      review_status: 'pending' as const,
      classification: null,
      merchant: `Recurring item ${index + 1}`,
      cadence: 'monthly',
      amount: 20 + index,
      currency: 'HKD',
      confidence: 0.9,
      occurrences: 3,
      row_numbers: [index + 1],
      details: {
        name: `Recurring item ${index + 1}`,
        amount: String(20 + index),
        currency: 'HKD',
        schedule: {
          frequency: 'monthly' as const,
          effective_from: '2026-06-03',
          timezone: 'Asia/Hong_Kong',
          day_mode: 'day_of_month' as const,
          day_of_month: 3,
        },
      },
      confirmed_fields: [],
      required_fields: ['recurring_type', 'schedule'] as const,
    }))
    const rows = candidates.map((candidate, index) =>
      makeRow({
        id: `row-${index + 1}`,
        row_number: index + 1,
        description: candidate.merchant,
        recurring: candidate,
        issues: ['Confirm recurring type.', 'Confirm the effective recurring schedule.'],
        issue_details: [
          {
            code: 'recurring_recurring_type',
            field: 'recurring_type',
            message: 'Confirm recurring type.',
          },
          {
            code: 'recurring_schedule',
            field: 'schedule',
            message: 'Confirm the effective recurring schedule.',
          },
        ],
      })
    )
    const initialSession = makeSession({
      counts: {
        ...makeSession().counts,
        total: 755,
        included: 709,
        excluded: 46,
        exceptions: 0,
        to_review: 0,
        pending: 709,
      },
    })
    const analyzedSession = makeSession({
      ...initialSession,
      version: 5,
      counts: {
        ...initialSession.counts,
        to_review: 16,
      },
      recurring_candidates: candidates,
    })
    const installmentCandidate = {
      ...candidates[0],
      classification: 'installment' as const,
      review_status: 'pending' as const,
      confirmed_fields: ['recurring_type'] as const,
      required_fields: [
        'recurring_type',
        'frequency',
        'installment_amount',
        'installments_total',
        'installments_paid',
        'total_amount',
      ] as const,
      details: {
        ...candidates[0].details,
        installment_amount: '20',
        installments_total: 12,
        installments_paid: 3,
        total_amount: '',
      },
    }
    let recurringTypeUpdated = false
    vi.mocked(getCsvImportRows).mockImplementation(() => {
      const responseRows = recurringTypeUpdated
        ? [{ ...rows[0], recurring: installmentCandidate }, ...rows.slice(1)]
        : rows
      return Promise.resolve(page(responseRows, { total: 16, recurring_count: 16 }))
    })
    vi.mocked(reviewCsvImportRecurringCandidate).mockImplementation(async () => {
      recurringTypeUpdated = true
      return makeSession({
        ...analyzedSession,
        version: 6,
        recurring_candidates: [installmentCandidate, ...candidates.slice(1)],
      })
    })

    const view = (session: CsvImportSession) => (
      <CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />
    )
    const { rerender } = render(view(initialSession))

    await waitFor(() =>
      expect(getCsvImportRows).toHaveBeenLastCalledWith(
        initialSession.id,
        { page: 1, page_size: 50, attention: 'incomplete' },
        expect.any(AbortSignal)
      )
    )

    rerender(view(analyzedSession))

    expect(await screen.findByRole('button', { name: 'To review 16' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(screen.getByRole('button', { name: 'Recurring 16' })).toHaveAttribute(
      'aria-pressed',
      'false'
    )
    expect(
      await screen.findByRole('table', { name: 'CSV rows awaiting review' })
    ).toBeInTheDocument()
    expect(screen.getAllByLabelText('3 recurring occurrences').length).toBeGreaterThan(0)
    fireEvent.click(screen.getByRole('button', { name: 'Review row 1: Recurring item 1' }))

    expect(await screen.findByTestId('csv-row-detail-summary')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Properties' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Review' })).toBeInTheDocument()
    expect(screen.getByText('Confirm recurring type.')).toBeInTheDocument()
    expect(screen.getByText('Confirm the effective recurring schedule.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Name')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirm & import' })).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: 'Choose a different cadence' }))
    expect(screen.getByLabelText('Recurring cadence').parentElement).toHaveClass('border-dashed')

    fireEvent.click(screen.getByRole('button', { name: 'Choose a different recurring type' }))
    fireEvent.change(screen.getByLabelText('Recurring type'), {
      target: { value: 'installment' },
    })

    await waitFor(() =>
      expect(reviewCsvImportRecurringCandidate).toHaveBeenCalledWith(
        analyzedSession.id,
        candidates[0].id,
        expect.objectContaining({
          version: 5,
          classification: 'installment',
          confirmed_fields: ['recurring_type'],
        })
      )
    )
    expect(await screen.findByText('Payment per period')).toBeInTheDocument()
    expect(screen.getByText('Total installments')).toBeInTheDocument()
    expect(screen.getByText('Already paid')).toBeInTheDocument()
    expect(screen.getAllByText('Total repayment').length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: 'Confirm' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit payment per period' })).toHaveAccessibleName(
      'Edit payment per period'
    )
    expect(screen.getByLabelText('20.00 HKD')).toBeInTheDocument()

    fireEvent.mouseEnter(screen.getByLabelText('Total installments property'))
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Total installments')
    fireEvent.mouseLeave(screen.getByLabelText('Total installments property'))

    fireEvent.click(screen.getByRole('button', { name: 'Edit payment per period' }))
    expect(screen.getByLabelText('Payment per period currency')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByLabelText('Payment per period currency')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Edit already paid' }))
    expect(screen.getByRole('spinbutton', { name: 'Already paid' })).toHaveClass(
      'border-dashed',
      'w-14'
    )
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    fireEvent.click(screen.getByRole('button', { name: 'Edit total installments' }))
    expect(screen.getByRole('spinbutton', { name: 'Total installments' })).toHaveClass(
      'border-dashed',
      'w-14'
    )
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    fireEvent.click(screen.getByRole('button', { name: 'Add total repayment' }))
    expect(screen.getByRole('spinbutton', { name: 'Total repayment' })).toBeInTheDocument()
    expect(screen.getByLabelText('Total repayment currency')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    fireEvent.click(screen.getByRole('button', { name: 'Recurring 16' }))
    await waitFor(() =>
      expect(getCsvImportRows).toHaveBeenLastCalledWith(
        analyzedSession.id,
        { page: 1, page_size: 50, attention: 'incomplete', recurring_only: true },
        expect.any(AbortSignal)
      )
    )
    expect(
      await screen.findByRole('table', { name: 'CSV rows awaiting review' })
    ).toBeInTheDocument()
    expect(screen.getByTestId('csv-row-detail-summary')).toBeInTheDocument()
  })

  it('retries a bulk assignment against the authoritative version after a stale response', async () => {
    const session = makeSession()
    const updatedSession = makeSession({ version: 6 })
    vi.mocked(assignCsvImportRows).mockReset()
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow()]))
    vi.mocked(listCsvImportCategoryOptions).mockResolvedValue([
      {
        id: 'category-2',
        name: 'Travel',
        path: 'Expenses / Travel',
        type: 'expense',
      },
    ])
    vi.mocked(assignCsvImportRows)
      .mockRejectedValueOnce(
        new ApiError(409, 'CSV import version is stale', {
          detail: { message: 'CSV import version is stale', current_version: 5 },
        })
      )
      .mockResolvedValueOnce(updatedSession)
    const onSessionChange = vi.fn()

    render(<CsvImportReviewWorkspace session={session} onSessionChange={onSessionChange} />)

    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByRole('button', { name: 'Actions' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit category…' }))
    fireEvent.click((await screen.findByText('Travel')).closest('button') as HTMLButtonElement)

    await waitFor(() => expect(assignCsvImportRows).toHaveBeenCalledTimes(2))
    expect(assignCsvImportRows).toHaveBeenNthCalledWith(1, session.id, {
      version: 4,
      row_ids: ['row-1'],
      field: 'category',
      entity_id: 'category-2',
    })
    expect(assignCsvImportRows).toHaveBeenNthCalledWith(2, session.id, {
      version: 5,
      row_ids: ['row-1'],
      field: 'category',
      entity_id: 'category-2',
    })
    expect(onSessionChange).toHaveBeenCalledWith(updatedSession)
    expect(screen.queryByText(/changed elsewhere/i)).not.toBeInTheDocument()
  })

  it('keeps the bulk selection and reports a business conflict without claiming an external edit', async () => {
    const session = makeSession()
    vi.mocked(assignCsvImportRows).mockReset()
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow()]))
    vi.mocked(listCsvImportCategoryOptions).mockResolvedValue([
      {
        id: 'category-2',
        name: 'Travel',
        path: 'Expenses / Travel',
        type: 'expense',
      },
    ])
    vi.mocked(assignCsvImportRows).mockRejectedValue(
      new ApiError(409, 'Transfer rows cannot be assigned a category', {
        detail: 'Transfer rows cannot be assigned a category',
      })
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByRole('button', { name: 'Actions' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit category…' }))
    fireEvent.click((await screen.findByText('Travel')).closest('button') as HTMLButtonElement)

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Transfer rows cannot be assigned a category')
    )
    expect(getCsvImport).not.toHaveBeenCalled()
    expect(screen.getByText('1 selected')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText(/changed elsewhere/i)).not.toBeInTheDocument()
  })

  it('keeps the detail sidebar across repeated include/exclude toggles after leaving the filter', async () => {
    const row = makeRow({
      id: 'row-sticky',
      row_number: 9,
      description: 'Sticky decision',
      decision: 'include',
      issues: ['Merchant needs confirmation.'],
    })
    const session = makeSession({
      counts: { ...makeSession().counts, to_review: 1, exceptions: 1 },
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([row], { total: 1 }))
    vi.mocked(updateCsvImportRowDecisions).mockImplementation(async (_id, body) =>
      makeSession({
        version: 5,
        counts: {
          ...session.counts,
          included: body.decisions[0]?.decision === 'include' ? 1 : 0,
          excluded: body.decisions[0]?.decision === 'exclude' ? 1 : 0,
        },
      })
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)
    expect(await screen.findByRole('heading', { name: 'Sticky decision' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('switch', { name: 'Include row' }))
    await waitFor(() => expect(updateCsvImportRowDecisions).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('heading', { name: 'Sticky decision' })).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Include row' })).not.toBeChecked()

    // Second toggle used to clear the retained pin and blank the sidebar.
    fireEvent.click(screen.getByRole('switch', { name: 'Include row' }))
    await waitFor(() => expect(updateCsvImportRowDecisions).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('heading', { name: 'Sticky decision' })).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Include row' })).toBeChecked()
  })

  it('keeps the detail sidebar on the edited row when a silent refresh drops it from to-review', async () => {
    const incomplete = makeRow({
      id: 'row-keep',
      row_number: 7,
      description: 'Keep me open',
      category: null,
      readiness: {
        complete: false,
        blockers: [{ code: 'missing_category', label: 'a category' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'category', label: 'Category', done: false },
        ],
      },
      issues: ['Choose a category for this row.'],
      issue_details: [
        {
          code: 'missing_category',
          message: 'Choose a category for this row.',
          field: 'category',
        },
      ],
    })
    const other = makeRow({
      id: 'row-other',
      row_number: 8,
      description: 'Other open item',
      category: null,
      readiness: {
        complete: false,
        blockers: [{ code: 'missing_category', label: 'a category' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'category', label: 'Category', done: false },
        ],
      },
    })
    const session = makeSession({
      counts: { ...makeSession().counts, to_review: 2, exceptions: 2 },
    })
    vi.mocked(getCsvImportRows)
      .mockResolvedValueOnce(page([incomplete, other], { total: 2 }))
      .mockResolvedValue(page([other], { total: 1 }))
    vi.mocked(assignCsvImportRows).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(
      await screen.findByRole('button', { name: 'Review row 7: Keep me open' })
    ).toHaveAttribute('aria-current', 'true')

    fireEvent.click(screen.getByRole('button', { name: 'Set category for row 7' }))
    fireEvent.click(
      (await screen.findByRole('option', { name: 'Expenses / Travel' })).closest(
        '[cmdk-item]'
      ) as HTMLElement
    )

    await waitFor(() => expect(assignCsvImportRows).toHaveBeenCalled())
    await waitFor(() => expect(getCsvImportRows).toHaveBeenCalledTimes(2))

    // Row left the to-review queue, but the sidebar must stay on it.
    expect(
      screen.queryByRole('button', { name: 'Review row 7: Keep me open' })
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Review row 8: Other open item' })
    ).toBeInTheDocument()
    expect(
      within(screen.getByTestId('csv-row-detail-summary')).getByRole('heading', {
        name: 'Keep me open',
      })
    ).toBeInTheDocument()
  })

  it('keeps the sidebar when issue resolution flips the session needs_input → ready', async () => {
    // Real parent wires onSessionChange → session prop. The last to-review
    // fix flips status; a hard reset on status used to blank the sidebar.
    const incomplete = makeRow({
      id: 'row-last',
      row_number: 3,
      description: 'Last open row',
      category: null,
      readiness: {
        complete: false,
        blockers: [{ code: 'missing_category', label: 'a category' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'category', label: 'Category', done: false },
        ],
      },
      issues: ['Choose a category for this row.'],
      issue_details: [
        {
          code: 'missing_category',
          message: 'Choose a category for this row.',
          field: 'category',
        },
      ],
    })
    const initial = makeSession({
      status: 'needs_input',
      counts: { ...makeSession().counts, to_review: 1, exceptions: 1, total: 1 },
    })
    let assigned = false
    vi.mocked(getCsvImportRows).mockImplementation(async () =>
      assigned ? page([], { total: 0 }) : page([incomplete], { total: 1 })
    )
    vi.mocked(assignCsvImportRows).mockImplementation(async () => {
      assigned = true
      return makeSession({
        version: 5,
        status: 'ready',
        counts: {
          ...initial.counts,
          to_review: 0,
          exceptions: 0,
          included: 1,
          importable: 1,
        },
      })
    })
    vi.mocked(getCsvImportRow).mockResolvedValue({
      ...incomplete,
      category: { id: 'category-2', name: 'Travel' },
      issues: [],
      issue_details: [],
      readiness: {
        complete: true,
        blockers: [],
        checklist:
          incomplete.readiness?.checklist.map((item) => ({
            ...item,
            done: true,
          })) ?? [],
      },
    })

    function Harness() {
      const [session, setSession] = useState(initial)
      return <CsvImportReviewWorkspace session={session} onSessionChange={setSession} />
    }

    render(<Harness />)

    expect(await screen.findByRole('heading', { name: 'Last open row' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Set category for row 3' }))
    fireEvent.click(
      (await screen.findByRole('option', { name: 'Expenses / Travel' })).closest(
        '[cmdk-item]'
      ) as HTMLElement
    )

    await waitFor(() => expect(assignCsvImportRows).toHaveBeenCalled())
    await waitFor(() =>
      expect(
        screen.queryByRole('button', { name: 'Review row 3: Last open row' })
      ).not.toBeInTheDocument()
    )

    // Queue empty (filter) + session now ready — sidebar must stay mounted.
    expect(
      within(screen.getByTestId('csv-row-detail-summary')).getByRole('heading', {
        name: 'Last open row',
      })
    ).toBeInTheDocument()
    expect(screen.queryByText('No row selected')).not.toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByText('Choose a category for this row.')).not.toBeInTheDocument()
    )
  })

  it('sets a missing currency directly on the reviewed row', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          currency: 'CNY',
          issues: ['Confirm the currency because the source file does not provide one.'],
          issue_details: [
            {
              code: 'currency_confirmation_required',
              message: 'Confirm the currency because the source file does not provide one.',
              field: 'currency',
            },
          ],
        }),
      ])
    )
    vi.mocked(updateCsvImportRowCurrency).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Confirm currency CNY for row 1' }))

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
          issue_details: [
            {
              code: 'currency_confirmation_required',
              message: 'Confirm the currency because the source file does not provide one.',
              field: 'currency',
            },
          ],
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

  it('confirms a suggested received amount into a solid filled pill immediately', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          transaction_type: 'transfer',
          amount: 294.79,
          currency: 'CNY',
          settled_amount: 294.79,
          settled_currency: 'CNY',
          counter_account: { id: 'account-2', name: '花呗' },
          issues: ['Confirm the received amount suggested from the source transfer.'],
          issue_details: [
            {
              code: 'settlement_confirmation_required',
              message: 'Confirm the received amount suggested from the source transfer.',
              field: 'settled_amount',
            },
          ],
          readiness: {
            complete: false,
            blockers: [{ code: 'fx_settlement', label: 'valid FX settlement details' }],
            checklist: [
              { id: 'date', label: 'Date', done: true },
              { id: 'amount', label: 'Amount', done: true },
              { id: 'currency', label: 'Currency', done: true },
              { id: 'account', label: 'Account', done: true },
              { id: 'type', label: 'Type', done: true },
              { id: 'destination', label: 'Destination', done: true },
              { id: 'fx', label: 'FX settlement', done: false },
            ],
          },
        }),
      ])
    )
    vi.mocked(updateCsvImportRowSettlement).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(
      await screen.findByRole('button', {
        name: 'Confirm received amount 294.79 CNY for row 1',
      })
    )

    // Optimistic: Prefill ✓ → solid edit pill, Review soft-issue gone.
    const filled = await screen.findByRole('button', {
      name: 'Edit received amount for row 1',
    })
    expect(filled).toHaveClass('border-[0.5px]')
    expect(filled).not.toHaveClass('border-dashed')
    expect(
      screen.queryByText('Confirm the received amount suggested from the source transfer.')
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Add received amount for row 1' })
    ).not.toBeInTheDocument()

    await waitFor(() =>
      expect(updateCsvImportRowSettlement).toHaveBeenCalledWith(session.id, 'row-1', {
        version: 4,
        settled_amount: 294.79,
        settled_currency: 'CNY',
      })
    )
  })

  it('decides the transaction type from the direction-issue control', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          transaction_type: null,
          issues: ['Decide whether this neutral row is income, expense or transfer.'],
          issue_details: [
            {
              code: 'neutral_transaction',
              message: 'Decide whether this neutral row is income, expense or transfer.',
              field: 'direction',
            },
          ],
        }),
      ])
    )
    vi.mocked(updateCsvImportRow).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    // The issue is anchored by code; the control + alert live on Classification.
    fireEvent.click(await screen.findByRole('button', { name: 'Review row 1: Coffee' }))
    await waitFor(() =>
      expect(document.querySelector('[data-issue-code="neutral_transaction"]')).toBeInTheDocument()
    )
    expect(
      screen.getByLabelText('Decide whether this neutral row is income, expense or transfer.')
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Transaction type for row 1' }))
    fireEvent.click(
      within(screen.getByLabelText('Choose transaction type for row 1')).getByRole('button', {
        name: 'Transfer',
      })
    )

    await waitFor(() =>
      expect(updateCsvImportRow).toHaveBeenCalledWith('import-1', 'row-1', {
        version: 4,
        transaction_type: 'transfer',
      })
    )
  })

  it('records duplicate decisions from the Related section', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          duplicate_status: 'possible',
          duplicate_decision: 'none',
          duplicate_matches: [{ transaction_id: 'csv-row:2', kind: 'in_file', confidence: 0.9 }],
          issues: ['A similar transaction already exists.'],
          issue_details: [
            {
              code: 'possible_duplicate',
              message: 'A similar transaction already exists.',
              field: 'duplicate',
            },
          ],
        }),
      ])
    )
    vi.mocked(updateCsvImportDuplicateDecisions).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Not a duplicate' }))

    await waitFor(() =>
      expect(updateCsvImportDuplicateDecisions).toHaveBeenCalledWith('import-1', {
        version: 4,
        row_ids: ['row-1'],
        decision: 'not_duplicate',
        match_transaction_id: 'csv-row:2',
      })
    )
  })

  it('renders per-match duplicate actions for every Related match', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          duplicate_status: 'possible',
          duplicate_decision: 'none',
          duplicate_matches: [
            {
              transaction_id: 'csv-row:54',
              kind: 'in_file',
              confidence: 0.95,
              description: 'Match A',
            },
            {
              transaction_id: 'csv-row:53',
              kind: 'in_file',
              confidence: 0.9,
              description: 'Match B',
            },
          ],
        }),
      ])
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(
      await screen.findByTestId('csv-row-row-1-duplicate-actions-csv-row:54')
    ).toBeInTheDocument()
    expect(screen.getByTestId('csv-row-row-1-duplicate-actions-csv-row:53')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Not a duplicate' })).toHaveLength(2)
    expect(screen.getAllByRole('button', { name: 'Skip as duplicate' })).toHaveLength(2)
  })

  it('clears the category warning once a category is assigned', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          category: null,
          issues: ['Choose a category for this row.'],
          issue_details: [
            {
              code: 'missing_category',
              message: 'Choose a category for this row.',
              field: 'category',
            },
          ],
          readiness: {
            complete: false,
            blockers: [{ code: 'missing_category', label: 'a category' }],
            checklist: [
              { id: 'date', label: 'Date', done: true },
              { id: 'amount', label: 'Amount', done: true },
              { id: 'currency', label: 'Currency', done: true },
              { id: 'account', label: 'Account', done: true },
              { id: 'type', label: 'Type', done: true },
              { id: 'category', label: 'Category', done: false },
            ],
          },
        }),
      ])
    )
    vi.mocked(assignCsvImportRows).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(await screen.findByLabelText('Choose a category for this row.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Set category for row 1' }))
    fireEvent.click(
      (await screen.findByRole('option', { name: 'Expenses / Travel' })).closest(
        '[cmdk-item]'
      ) as HTMLElement
    )

    await waitFor(() => expect(assignCsvImportRows).toHaveBeenCalled())
    await waitFor(() => {
      expect(screen.queryByLabelText('Choose a category for this row.')).not.toBeInTheDocument()
    })
  })

  it('skips selected rows as duplicates from the bulk actions menu', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({ duplicate_status: 'possible' }),
        makeRow({ id: 'row-2', row_number: 2, description: 'Coffee again' }),
      ])
    )
    vi.mocked(updateCsvImportDuplicateDecisions).mockResolvedValue(makeSession({ version: 5 }))

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByLabelText('Select row 1: Coffee'))
    fireEvent.click(screen.getByLabelText('Select row 2: Coffee again'))
    fireEvent.click(screen.getByRole('button', { name: 'Actions' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Skip selected as duplicates' }))

    await waitFor(() => {
      expect(updateCsvImportDuplicateDecisions).toHaveBeenCalledTimes(1)
      const [, body] = vi.mocked(updateCsvImportDuplicateDecisions).mock.calls[0]
      expect(body.decision).toBe('confirmed_duplicate')
      expect([...body.row_ids].sort()).toEqual(['row-1', 'row-2'])
    })
  })

  it('narrows the Add subcategory picker to direct leaves of the parent category', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          // Non-leaf ledger parent → refine entry point (is_leaf, not path length).
          category: { id: 'category-1', name: 'Dining', path: ['Dining'] },
        }),
      ])
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Choose a subcategory for row 1' }))

    expect(await screen.findByRole('option', { name: 'Dining / Dinner out' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Expenses / Travel' })).not.toBeInTheDocument()
  })

  it('does not offer Add subcategory when the assigned category is a leaf', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          // Single-segment path, but ledger marks this as a leaf — no refine UI.
          category: { id: 'category-2', name: 'Travel', path: ['Travel'] },
        }),
      ])
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(await screen.findByText('Travel')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Choose a subcategory for row 1' })
    ).not.toBeInTheDocument()
  })

  it('keeps the parent category as a non-interactive pill when a leaf is assigned', async () => {
    const session = makeSession()
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          category: {
            id: 'category-1-child',
            name: 'Dinner out',
            path: ['Dining', 'Dinner out'],
          },
        }),
      ])
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Review row 1: Coffee' }))
    const parentPill = await screen.findByTestId('csv-category-parent-pill')
    expect(parentPill).toHaveTextContent('Dining')
    expect(parentPill).toHaveClass('rounded-full')
    expect(parentPill.tagName).toBe('SPAN')
    expect(screen.getByRole('button', { name: 'Change category for row 1' })).toHaveTextContent(
      'Dinner out'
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
    const rowTwoButton = await screen.findByRole('button', { name: 'Review row 2: Groceries' })
    expect(rowTwoButton).toBeEnabled()
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument()

    // Exclude leaves To review; Include would stay (Status may still be incomplete).
    fireEvent.click(rowTwoButton)
    fireEvent.click(screen.getByRole('switch', { name: 'Include row' }))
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
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping' }))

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

  it('maps transaction type and hides entirely empty or non-column question options', async () => {
    const session = makeSession({
      mapping: {
        fields: [
          { canonical_field: 'date', source_columns: ['Date'], transformation: 'date_parse' },
          { canonical_field: 'amount', source_columns: ['Amount'], transformation: 'signed' },
        ],
      },
      entity_setup: {
        ...makeSession().entity_setup,
        mapping_confirmed_at: null,
      },
      questions: [
        {
          id: 'default_currency',
          prompt: 'Choose the file currency.',
          options: [
            { value: 'CNY', label: 'CNY' },
            { value: 'AED', label: 'AED' },
          ],
        },
      ],
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(
      page([
        makeRow({
          raw: { Date: '2026-07-01', Amount: '42', Direction: '收入', Empty: '' },
        }),
        makeRow({
          id: 'row-2',
          row_number: 2,
          raw: {
            Date: '2026-07-02',
            Amount: '50',
            Direction: 'Transfer',
            Empty: '  ',
            Later: 'present',
          },
        }),
      ])
    )
    vi.mocked(updateCsvImportMapping).mockResolvedValue(makeSession({ ...session, version: 5 }))
    vi.mocked(reanalyzeCsvImport).mockResolvedValue(
      makeSession({ ...session, status: 'queued', version: 6 })
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(await screen.findByLabelText('Vestry field for Direction')).toBeInTheDocument()
    expect(screen.getByLabelText('Vestry field for Later')).toBeInTheDocument()
    expect(screen.queryByLabelText('Vestry field for Empty')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Vestry field for CNY')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Vestry field for AED')).not.toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Choose the file currency.'), {
      target: { value: 'CNY' },
    })
    fireEvent.click(screen.getByLabelText('Vestry field for Direction'))
    expect(screen.getByText('Transaction')).toBeInTheDocument()
    expect(screen.getByText('Settlement')).toBeInTheDocument()
    expect(screen.getByText('Classification')).toBeInTheDocument()
    expect(screen.getByText('Category')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Transaction type' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping' }))

    await waitFor(() => expect(updateCsvImportMapping).toHaveBeenCalledOnce())
    expect(vi.mocked(updateCsvImportMapping).mock.calls[0][1].mapping.fields).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          canonical_field: 'direction',
          source_columns: ['Direction'],
          transformation: 'identity',
        }),
      ])
    )
  })

  it('renders Review from the backend missing_category issue', async () => {
    // Review is issue-driven only — the backend reconcile emits missing_category.
    const row = makeRow({
      category: null,
      issues: ['Choose a category for this row.'],
      issue_details: [
        {
          code: 'missing_category',
          message: 'Choose a category for this row.',
          field: 'category',
        },
      ],
      readiness: {
        complete: false,
        blockers: [{ code: 'missing_category', label: 'a category' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'category', label: 'Category', done: false },
        ],
      },
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([row]))

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Review row 1: Coffee' }))
    expect(await screen.findByRole('heading', { name: 'Review' })).toBeInTheDocument()
    expect(screen.getByText('Choose a category for this row.')).toBeInTheDocument()
    expect(screen.getByLabelText('Choose a category for this row.')).toBeInTheDocument()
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
      readiness: {
        complete: false,
        blockers: [{ code: 'same_transfer_account', label: 'a different destination account' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'destination', label: 'Destination', done: false },
        ],
      },
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([transferRow]))

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    expect(await screen.findByText('Accounts')).toBeInTheDocument()
    expect(screen.queryByText('From account')).not.toBeInTheDocument()
    expect(screen.queryByText('To account')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Related' })).toBeInTheDocument()
    expect(screen.getByText(/Transfer pair/)).toBeInTheDocument()
    expect(screen.getByText(/CSV row 416/)).toBeInTheDocument()
    expect(screen.getByText(/Paired with the receiving side of the transfer/)).toBeInTheDocument()
    expect(screen.getByText('Amounts')).toBeInTheDocument()
    expect(screen.queryByText('Sent')).not.toBeInTheDocument()
    expect(screen.queryByText('Received')).not.toBeInTheDocument()
    expect(screen.getByLabelText(/a different destination account/)).toBeInTheDocument()
    // Readiness blockers keep the row in review but never gate the Include
    // action itself — the row stays included and holds approve instead.
    expect(screen.getByRole('switch', { name: 'Include row' })).toBeChecked()
    expect(screen.getByRole('switch', { name: 'Include row' })).toBeEnabled()
    expect(screen.queryByText('Category')).not.toBeInTheDocument()
  })

  it('keeps a transfer missing cross-currency settlement in review without gating include', async () => {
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
          issue_details: [
            {
              code: 'cross_currency_transfer_missing_settlement',
              message:
                'This transfer moves from HKD to USD. Map the actual received amount or executed FX rate in File setup, or exclude this row.',
              field: 'settlement',
            },
          ],
          readiness: {
            complete: false,
            blockers: [{ code: 'fx_settlement', label: 'valid FX settlement details' }],
            checklist: [
              { id: 'date', label: 'Date', done: true },
              { id: 'amount', label: 'Amount', done: true },
              { id: 'currency', label: 'Currency', done: true },
              { id: 'account', label: 'Account', done: true },
              { id: 'type', label: 'Type', done: true },
              { id: 'destination', label: 'Destination', done: true },
              { id: 'fx', label: 'FX settlement', done: false },
            ],
          },
        }),
      ])
    )

    render(<CsvImportReviewWorkspace session={makeSession()} onSessionChange={vi.fn()} />)

    expect(await screen.findByText(/This transfer moves from HKD to USD/)).toBeInTheDocument()
    expect(screen.getAllByLabelText(/This transfer moves from HKD to USD/).length).toBeGreaterThan(
      0
    )
    // The FX blocker keeps the row in review; include/exclude stays a plain
    // action (switch remains enabled so the user can still exclude).
    expect(screen.getByRole('switch', { name: 'Include row' })).toBeEnabled()
  })

  it('blocks a missing historical FX row and maps statement settlement in File setup', async () => {
    const row = makeRow({
      currency: 'USD',
      issues: [
        'Historical FX is unavailable for USD/HKD on 2026-06-03. Map an actual settled amount or executed FX rate in File setup, or exclude this row.',
      ],
      issue_details: [
        {
          code: 'missing_historical_fx_rate',
          message:
            'Historical FX is unavailable for USD/HKD on 2026-06-03. Map an actual settled amount or executed FX rate in File setup, or exclude this row.',
          field: 'settlement',
        },
      ],
      readiness: {
        complete: false,
        blockers: [{ code: 'fx_settlement', label: 'valid FX settlement details' }],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'currency', label: 'Currency', done: true },
          { id: 'account', label: 'Account', done: true },
          { id: 'type', label: 'Type', done: true },
          { id: 'category', label: 'Category', done: true },
          { id: 'fx', label: 'FX settlement', done: false },
        ],
      },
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
      questions: [{ id: 'rows', prompt: 'Resolve rows that need review before importing.' }],
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page([row]))
    vi.mocked(updateCsvImportMapping).mockResolvedValue(makeSession({ ...session, version: 5 }))
    vi.mocked(reanalyzeCsvImport).mockResolvedValue(
      makeSession({ ...session, status: 'queued', version: 6 })
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(await screen.findByText(/Historical FX is unavailable/)).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Include row' })).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: 'Mapping' }))

    const settledAmount = await screen.findByLabelText('Source column for Actual settled amount')
    fireEvent.change(settledAmount, { target: { value: 'Statement settled' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping' }))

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

  it('submits directly from review without loading a second confirmation preview', async () => {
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
    const committingSession = makeSession({ ...session, status: 'committing', version: 5 })
    vi.mocked(approveCsvImport).mockResolvedValue(committingSession)
    const onSessionChange = vi.fn()

    render(<CsvImportReviewWorkspace session={session} onSessionChange={onSessionChange} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Confirm & import' }))
    await waitFor(() =>
      expect(approveCsvImport).toHaveBeenCalledWith('import-1', {
        version: 4,
        idempotency_key: expect.any(String),
      })
    )
    expect(getCsvImportRows).toHaveBeenCalledTimes(1)
    expect(
      screen.queryByRole('table', { name: 'Included transaction preview' })
    ).not.toBeInTheDocument()
    expect(onSessionChange).toHaveBeenCalledWith(committingSession)
  })

  it('uses the server pending count after a partial import', async () => {
    const rows = [
      makeRow({ id: 'pending-1', row_number: 697, issues: [] }),
      makeRow({ id: 'pending-2', row_number: 698, issues: [] }),
      makeRow({ id: 'pending-3', row_number: 699, issues: [] }),
    ]
    const session = makeSession({
      status: 'ready',
      counts: {
        total: 699,
        importable: 699,
        included: 699,
        excluded: 0,
        duplicates: 0,
        exceptions: 0,
        committed: 696,
        pending: 3,
      },
      allowed_actions: ['view', 'approve'],
    })
    vi.mocked(getCsvImportRows).mockResolvedValue(page(rows, { total: 3 }))
    vi.mocked(approveCsvImport).mockResolvedValue(
      makeSession({ ...session, status: 'committing', version: 5 })
    )

    render(<CsvImportReviewWorkspace session={session} onSessionChange={vi.fn()} />)

    expect(await screen.findByText('3 ready to import')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm & import' }))
    await waitFor(() =>
      expect(approveCsvImport).toHaveBeenCalledWith('import-1', {
        version: 4,
        idempotency_key: expect.any(String),
      })
    )
  })

  it('submits directly and reuses the approval key on retry', async () => {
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
    fireEvent.click(screen.getByRole('button', { name: 'Confirm & import' }))
    await waitFor(() => expect(approveCsvImport).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Approval could not be submitted'))
    const firstKey = vi.mocked(approveCsvImport).mock.calls[0][1].idempotency_key
    expect(
      screen.queryByRole('table', { name: 'Included transaction preview' })
    ).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm & import' }))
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
    ).toHaveAttribute('aria-valuetext', '0 of 2 imported')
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
    fireEvent.click(screen.getByRole('switch', { name: 'Include row' }))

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
          failed_operation: 'commit',
          counts: {
            ...makeSession().counts,
            included: 699,
            committed: 696,
            pending: 3,
          },
          error:
            "TransactionWriteService.__init__() got an unexpected keyword argument 'profile_user_id'",
        })}
        onSessionChange={vi.fn()}
      />
    )

    expect(screen.getByRole('alert')).toHaveTextContent(
      '696 transactions were already imported. Your staged corrections were preserved; return to review and import the remaining 3 transactions.'
    )
    expect(screen.queryByText(/profile_user_id/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Return to review' })).toBeInTheDocument()
  })

  it('preserves staged edits after a cross-currency commit failure', () => {
    render(
      <CsvImportReviewWorkspace
        session={makeSession({
          status: 'failed',
          failed_operation: 'commit',
          counts: {
            ...makeSession().counts,
            included: 1,
            pending: 1,
          },
          error:
            'Cross-currency transfer requires the actual received amount in the destination account',
        })}
        onSessionChange={vi.fn()}
      />
    )

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Your reviewed rows and corrections were preserved; return to review and try the import again.'
    )
    expect(screen.getByRole('button', { name: 'Return to review' })).toBeInTheDocument()
  })

  it('recovers a failed commit into row review without reanalyzing', async () => {
    const failed = makeSession({
      status: 'failed',
      failed_operation: 'commit',
      counts: {
        ...makeSession().counts,
        included: 2,
        committed: 1,
        pending: 1,
      },
      error: 'Worker interrupted during commit',
    })
    const recovered = makeSession({
      status: 'needs_input',
      version: 5,
      failed_operation: null,
      counts: {
        ...failed.counts,
        to_review: 1,
      },
    })
    vi.mocked(retryCsvImport).mockResolvedValue(recovered)
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow()]))

    function Harness() {
      const [session, setSession] = useState(failed)
      return <CsvImportReviewWorkspace session={session} onSessionChange={setSession} />
    }

    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: 'Return to review' }))

    expect(await screen.findByRole('button', { name: 'Review row 1: Coffee' })).toBeInTheDocument()
    expect(retryCsvImport).toHaveBeenCalledWith('import-1')
    expect(screen.queryByText('Import paused')).not.toBeInTheDocument()
  })

  it('keeps analysis failures on the analysis retry path', () => {
    render(
      <CsvImportReviewWorkspace
        session={makeSession({
          status: 'failed',
          failed_operation: 'analysis',
          error: 'Unable to map transaction fields',
        })}
        onSessionChange={vi.fn()}
      />
    )

    expect(screen.getByRole('alert')).toHaveTextContent('Unable to map transaction fields')
    expect(screen.getByRole('button', { name: 'Retry analysis' })).toBeInTheDocument()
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
        mapping_confirmed_at: '2026-07-17T01:00:15Z',
        accounts_confirmed_at: null,
        categories_confirmed_at: null,
      },
    })
    const accountsDone = makeSession({
      version: 5,
      entity_setup: {
        mapping_confirmed_at: '2026-07-17T01:00:15Z',
        accounts_confirmed_at: '2026-07-17T01:00:30Z',
        categories_confirmed_at: null,
      },
    })
    const categoriesDone = makeSession({
      version: 6,
      entity_setup: {
        mapping_confirmed_at: '2026-07-17T01:00:15Z',
        accounts_confirmed_at: '2026-07-17T01:00:30Z',
        categories_confirmed_at: '2026-07-17T01:00:45Z',
        category_source: 'csv',
      },
    })
    vi.mocked(confirmCsvImportAccounts).mockResolvedValue(accountsDone)
    vi.mocked(confirmCsvImportCategories).mockResolvedValue(categoriesDone)
    vi.mocked(getCsvImportRows).mockResolvedValue(page([makeRow()]))
    const onSessionChange = vi.fn()

    const view = (session: CsvImportSession) => (
      <MemoryRouter>
        <CsvImportReviewWorkspace session={session} onSessionChange={onSessionChange} />
      </MemoryRouter>
    )
    const { rerender } = render(view(unconfirmed))

    expect(screen.getByTestId('csv-accounts-confirm')).toBeInTheDocument()
    expect(
      screen.queryByRole('table', { name: 'CSV rows awaiting review' })
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm accounts' }))

    await waitFor(() => {
      expect(confirmCsvImportAccounts).toHaveBeenCalledWith(
        'import-1',
        expect.objectContaining({ version: 4 })
      )
      expect(onSessionChange).toHaveBeenCalledWith(accountsDone)
    })

    rerender(view(accountsDone))
    expect(await screen.findByTestId('csv-categories-confirm')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm categories' }))

    await waitFor(() => {
      expect(confirmCsvImportCategories).toHaveBeenCalled()
      expect(onSessionChange).toHaveBeenCalledWith(categoriesDone)
    })

    rerender(view(categoriesDone))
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
