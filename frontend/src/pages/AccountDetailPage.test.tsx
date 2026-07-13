import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { customFetch } from '@/shared/api'

import { AccountDetailPage } from './AccountDetailPage'

const accountHooks = vi.hoisted(() => {
  const account = Object.fromEntries([
    ['id', 'acct_cash'],
    ['name', 'Cash account'],
    ['type', 'asset'],
    ['subtype', null],
    ['currency_code', 'HKD'],
    ['current_balance', 1234.56],
    ['include_net_worth', true],
    ['account_role', 'asset'],
    ['notes', null],
    ['card_network', 'generic'],
    ['card_last4', null],
    ['credit_card', null],
    ['last_activity_date', null],
  ])

  return {
    account,
    transactions: [] as Record<string, unknown>[],
    updateAccount: { mutateAsync: vi.fn() },
  }
})

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  getListAccountsAccountsGetQueryKey: () => ['/accounts/'],
  useListAccountsAccountsGet: () => ({
    data: { data: [accountHooks.account] },
  }),
  useUpdateAccountAccountsAccountIdPut: () => accountHooks.updateAccount,
}))

vi.mock('@/components/transactions/api', () => ({
  invalidateLedgerDerivedQueries: vi.fn(),
  useTransactionsList: () => ({
    data: { transactions: accountHooks.transactions },
    isLoading: false,
  }),
}))

vi.mock('@/shared/api', () => {
  class ApiError extends Error {
    status: number
    body: unknown

    constructor(status: number, body: unknown) {
      super('API error')
      this.status = status
      this.body = body
    }
  }

  return {
    ApiError,
    customFetch: vi.fn(),
  }
})

function renderAccountDetailPage() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/accounts/acct_cash']}>
        <Routes>
          <Route path="/accounts/:id" element={<AccountDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('AccountDetailPage', () => {
  beforeEach(() => {
    accountHooks.updateAccount.mutateAsync.mockReset()
    vi.mocked(customFetch).mockReset()
    vi.mocked(customFetch).mockResolvedValue([])
    accountHooks.transactions = []
    Object.assign(accountHooks.account, {
      id: 'acct_cash',
      name: 'Cash account',
      type: 'asset',
      subtype: null,
      currency_code: 'HKD',
      current_balance: 1234.56,
      account_role: 'asset',
      card_network: 'generic',
      card_last4: null,
      credit_card: null,
    })
  })

  it('opens the reconcile balance dialog without entering an update loop', async () => {
    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Reconcile balance' }))

    expect(screen.getByRole('heading', { name: 'Reconcile current balance' })).toBeInTheDocument()
    expect(screen.getByDisplayValue('1234.56')).toBeInTheDocument()
  })

  it('disables statement carry forward from the statement detail hover', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      card_network: 'visa',
      credit_card: {
        credit_limit: 10000,
        next_statement_amount: 1500,
        next_statement_new_charges: 500,
        next_statement_cycle_start: '2026-05-14',
        next_statement_cycle_end: '2026-06-14',
      },
    })
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([
          statementFixture({
            carry_forward_disabled: false,
          }),
        ])
      }
      if (url === '/accounts/acct_cash/statements/stmt-1/carry-forward') {
        return Promise.resolve(statementFixture({ carry_forward_disabled: true }))
      }
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    await userEvent.click(await screen.findByRole('button', { name: 'Disable carry forward' }))
    expect(screen.getByRole('heading', { name: 'Disable carry forward?' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Note (optional)'), 'Bank excludes this residual')
    await userEvent.click(screen.getByRole('button', { name: 'Disable carry' }))

    expect(customFetch).toHaveBeenCalledWith(
      '/accounts/acct_cash/statements/stmt-1/carry-forward',
      {
        method: 'PATCH',
        body: {
          disabled: true,
          note: 'Bank excludes this residual',
        },
      }
    )
  })

  it('restores disabled statement carry forward without confirmation', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      card_network: 'visa',
      credit_card: {
        credit_limit: 10000,
        next_statement_amount: 500,
        next_statement_new_charges: 500,
        next_statement_cycle_start: '2026-05-14',
        next_statement_cycle_end: '2026-06-14',
      },
    })
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([
          statementFixture({
            carry_forward_disabled: true,
            carry_forward_note: 'Bank excludes this residual',
          }),
        ])
      }
      if (url === '/accounts/acct_cash/statements/stmt-1/carry-forward') {
        return Promise.resolve(statementFixture({ carry_forward_disabled: false }))
      }
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByText('Carry forward')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Restore carry forward' }))

    expect(customFetch).toHaveBeenCalledWith(
      '/accounts/acct_cash/statements/stmt-1/carry-forward',
      {
        method: 'PATCH',
        body: {
          disabled: false,
          note: null,
        },
      }
    )
    expect(
      screen.queryByRole('heading', { name: 'Disable carry forward?' })
    ).not.toBeInTheDocument()
  })

  it('shows an empty open cycle as open and preserves overdue history', async () => {
    Object.assign(accountHooks.account, {
      name: 'Alipay Huabei',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'CNY',
      current_balance: -1723.48,
      account_role: 'liability',
      credit_card: {
        credit_limit: 5000,
        next_statement_amount: 0,
        next_statement_new_charges: 0,
        next_statement_cycle_start: '2026-07-01',
        next_statement_cycle_end: '2026-08-01',
      },
    })
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([
          statementFixture({
            id: 'stmt-august',
            cycle_start_date: '2026-07-01',
            closing_date: '2026-08-01',
            due_date: '2026-08-08',
            statement_balance: 0,
            paid_amount: 0,
            status: 'open',
            is_open: true,
          }),
          statementFixture({
            id: 'stmt-april',
            cycle_start_date: '2026-03-01',
            closing_date: '2026-04-01',
            due_date: '2026-04-08',
            statement_balance: 3075.66,
            paid_amount: 0,
            status: 'overdue',
            is_open: false,
          }),
        ])
      }
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByText('open')).toBeInTheDocument()
    expect(await screen.findByText('overdue')).toBeInTheDocument()
    expect(screen.queryByText('current')).not.toBeInTheDocument()
  })

  it('does not offer manual close for an expired historical statement', async () => {
    Object.assign(accountHooks.account, {
      name: 'Alipay Huabei',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'CNY',
      current_balance: -1723.48,
      account_role: 'liability',
      credit_card: {
        credit_limit: 5000,
        next_statement_amount: 0,
        next_statement_new_charges: 0,
        next_statement_cycle_start: '2026-07-01',
        next_statement_cycle_end: '2026-08-01',
      },
    })
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([
          statementFixture({
            id: 'stmt-april',
            cycle_start_date: '2026-03-01',
            closing_date: '2026-04-01',
            due_date: '2026-04-08',
            statement_balance: 3075.66,
            paid_amount: 0,
            status: 'overdue',
            is_open: false,
            manual_close_actionable: false,
          }),
        ])
      }
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByRole('heading', { name: 'Statement April 2026' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close statement' })).not.toBeInTheDocument()
  })

  it('manually closes a statement from statement details', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      card_network: 'visa',
      credit_card: {
        credit_limit: 10000,
        next_statement_amount: 1500,
        next_statement_new_charges: 500,
        next_statement_cycle_start: '2026-05-14',
        next_statement_cycle_end: '2026-06-14',
      },
    })
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([
          statementFixture({
            manually_closed: false,
          }),
        ])
      }
      if (url === '/accounts/acct_cash/statements/stmt-1/manual-close') {
        return Promise.resolve(
          statementFixture({
            manually_closed: true,
            manual_close_date: '2026-06-28',
          })
        )
      }
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    await userEvent.click(await screen.findByRole('button', { name: 'Close statement' }))

    expect(customFetch).toHaveBeenCalledWith('/accounts/acct_cash/statements/stmt-1/manual-close', {
      method: 'PATCH',
      body: {
        closed: true,
        close_date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
        note: null,
      },
    })
  })

  it('keeps post-closing charges in the next statement when a prior statement is manually closed later', async () => {
    Object.assign(accountHooks.account, {
      name: 'Visa Gold',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'HKD',
      current_balance: -5847.9,
      account_role: 'liability',
      card_network: 'visa',
      credit_card: {
        credit_limit: 10000,
        next_statement_amount: 5847.9,
        next_statement_new_charges: 5847.9,
        next_statement_cycle_start: '2026-06-14',
        next_statement_cycle_end: '2026-07-14',
      },
    })
    accountHooks.transactions = [
      transactionFixture({
        id: 'tx-post-close-charge',
        description: 'Post-close charge',
        date: '2026-06-17',
        source_account_id: 'acct_cash',
        source_account: 'Visa Gold',
        amount: 36,
      }),
    ]
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([
          statementFixture({
            id: 'stmt-july',
            cycle_start_date: '2026-06-14',
            closing_date: '2026-07-14',
            due_date: '2026-08-08',
            new_charges: 36,
            statement_balance: 36,
            is_open: true,
            status: 'open',
            timeline_node_state: 'active',
            timeline_segment_state: 'active',
          }),
          statementFixture({
            id: 'stmt-june',
            cycle_start_date: '2026-05-14',
            closing_date: '2026-06-14',
            due_date: '2026-07-08',
            new_charges: 0,
            statement_balance: 0,
            paid_amount: 0,
            status: 'paid',
            timeline_node_state: 'inactive',
            timeline_segment_state: 'inactive',
            manually_closed: true,
            manual_close_date: '2026-07-02',
          }),
        ])
      }
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByText('Post-close charge')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Statement July 2026' })).toBeInTheDocument()
  })

  it('edits credit card last 4 digits from card setup', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      card_network: 'visa',
      card_last4: '8888',
      credit_card: {
        issuer: 'HSBC',
        credit_limit: 10000,
        statement_day: 14,
        payment_due_day: 8,
        grace_period_days: 24,
        autopay_mode: 'off',
        minimum_payment_rule: 'issuer_default',
        minimum_payment_fixed_amount: null,
        default_funding_account_id: null,
        next_statement_amount: 500,
        next_statement_new_charges: 500,
        next_statement_cycle_start: '2026-05-14',
        next_statement_cycle_end: '2026-06-14',
      },
    })

    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Card setup' }))
    const last4Input = screen.getByLabelText('Last 4 digits')
    expect(last4Input).toHaveValue('8888')

    await userEvent.clear(last4Input)
    await userEvent.type(last4Input, '12ab345')
    await userEvent.click(screen.getByRole('button', { name: 'Save setup' }))

    expect(accountHooks.updateAccount.mutateAsync).toHaveBeenCalledWith({
      accountId: 'acct_cash',
      data: expect.objectContaining({
        account_role: 'liability',
        subtype: 'credit_card',
        card_network: 'visa',
        card_last4: '1234',
      }),
    })
  })

  it('edits the account card name from card setup', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      card_network: 'visa',
      card_last4: '8888',
      credit_card: {
        issuer: 'HSBC',
        credit_limit: 10000,
        statement_day: 14,
        payment_due_day: 8,
        grace_period_days: 24,
        autopay_mode: 'off',
        minimum_payment_rule: 'issuer_default',
        minimum_payment_fixed_amount: null,
        default_funding_account_id: null,
        next_statement_amount: 500,
        next_statement_new_charges: 500,
        next_statement_cycle_start: '2026-05-14',
        next_statement_cycle_end: '2026-06-14',
      },
    })

    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Card setup' }))
    const cardNameInput = screen.getByLabelText('Card name')
    expect(cardNameInput).toHaveValue('HSBC Visa')

    await userEvent.clear(cardNameInput)
    await userEvent.type(cardNameInput, 'HSBC Pulse')
    await userEvent.click(screen.getByRole('button', { name: 'Save setup' }))

    expect(accountHooks.updateAccount.mutateAsync).toHaveBeenCalledWith({
      accountId: 'acct_cash',
      data: expect.objectContaining({
        name: 'HSBC Pulse',
        account_role: 'liability',
        subtype: 'credit_card',
      }),
    })
  })
})

function statementFixture(
  overrides: Partial<Record<string, unknown>> = {}
): Record<string, unknown> {
  return {
    id: 'stmt-1',
    account_id: 'acct_cash',
    ledger_id: 'ledger-1',
    cycle_start_date: '2026-05-14',
    closing_date: '2026-06-14',
    due_date: '2026-07-08',
    previous_balance: 1000,
    new_charges: 500,
    payments_credits: 0,
    statement_balance: 1500,
    minimum_payment_due: 1500,
    paid_amount: 0,
    payment_progress_label: '0% paid',
    payment_progress_kind: 'paid',
    payment_progress_paid_percent: 0,
    payment_progress_overpaid_percent: 0,
    status: 'unpaid',
    timeline_node_state: 'active',
    timeline_segment_state: 'active',
    source: 'derived',
    is_confirmed: false,
    is_open: false,
    carry_forward_disabled: false,
    carry_forward_note: null,
    carry_forward_updated_at: null,
    manually_closed: false,
    manual_close_date: null,
    manual_close_note: null,
    manual_close_updated_at: null,
    manual_close_actionable: true,
    notes: null,
    ...overrides,
  }
}

function transactionFixture(
  overrides: Partial<Record<string, unknown>> = {}
): Record<string, unknown> {
  return {
    id: 'tx-1',
    type: 'expense',
    amount: 10,
    currency: 'HKD',
    amount_base: 10,
    reporting_currency: 'HKD',
    original_amount: null,
    original_currency: null,
    settled_amount: null,
    settled_currency: null,
    executed_fx_rate: null,
    description: 'Transaction',
    date: '2026-06-01',
    source_account: 'Visa Gold',
    source_account_id: 'acct_cash',
    destination_account: '',
    destination_account_id: null,
    category: null,
    category_id: null,
    category_name: null,
    category_path: null,
    category_icon_key: null,
    tags: [],
    exclude_from_budget: false,
    exclude_from_ei: false,
    entry_kind: 'expense',
    subscription_id: null,
    subscription_name: null,
    subscription_source_url: null,
    subscription_icon_key: null,
    subscription_icon_url: null,
    ...overrides,
  }
}
