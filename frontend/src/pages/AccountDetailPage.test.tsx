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
    data: { transactions: [] },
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
    notes: null,
    ...overrides,
  }
}
