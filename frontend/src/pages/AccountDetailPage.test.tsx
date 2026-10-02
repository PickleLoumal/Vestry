import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { customFetch } from '@/shared/api'

import { AccountDetailPage } from './AccountDetailPage'

const accountHooks = vi.hoisted(() => {
  const account = Object.fromEntries([
    ['id', 'acct_cash'],
    ['name', 'Cash account'],
    ['type', 'asset'],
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
    otherAccounts: [] as Record<string, unknown>[],
    transactions: [] as Record<string, unknown>[],
    updateTransaction: { mutateAsync: vi.fn(), isPending: false },
    deleteTransaction: { mutateAsync: vi.fn(), isPending: false },
    updateAccount: { mutateAsync: vi.fn() },
    deleteAccount: { mutateAsync: vi.fn(), isPending: false },
  }
})

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  getListAccountsAccountsGetQueryKey: () => ['/accounts/'],
  useListAccountsAccountsGet: () => ({
    data: { data: [accountHooks.account, ...accountHooks.otherAccounts] },
  }),
  useUpdateAccountAccountsAccountIdPut: () => accountHooks.updateAccount,
  useDeleteAccountAccountsAccountIdDelete: () => accountHooks.deleteAccount,
}))

vi.mock('@/components/transactions/api', () => ({
  invalidateLedgerDerivedQueries: vi.fn(),
  useTransactionsList: () => ({
    data: { transactions: accountHooks.transactions },
    isLoading: false,
  }),
  useUpdateTransaction: () => accountHooks.updateTransaction,
  useDeleteTransaction: () => accountHooks.deleteTransaction,
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({
    currency: 'HKD',
    ledger: null,
    isLoading: false,
    isError: false,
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
          <Route path="/accounts" element={<div>Accounts</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

async function openStatementBreakdown(title = 'Statement June 2026') {
  await userEvent.click(
    await screen.findByRole('button', { name: `Statement due details for ${title}` })
  )
  expect(await screen.findByRole('dialog')).toBeInTheDocument()
}

describe('AccountDetailPage', () => {
  afterEach(() => vi.unstubAllGlobals())
  beforeEach(() => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({
        matches: false,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        addListener: vi.fn(),
        removeListener: vi.fn(),
      }))
    )
    accountHooks.updateAccount.mutateAsync.mockReset()
    accountHooks.deleteAccount.mutateAsync.mockReset()
    accountHooks.updateTransaction.mutateAsync.mockReset()
    accountHooks.deleteTransaction.mutateAsync.mockReset()
    vi.mocked(customFetch).mockReset()
    vi.mocked(customFetch).mockResolvedValue([])
    accountHooks.otherAccounts = []
    accountHooks.transactions = []
    Object.assign(accountHooks.account, {
      id: 'acct_cash',
      name: 'Cash account',
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 1234.56,
      account_role: 'asset',
      card_network: 'generic',
      card_last4: null,
      credit_card: null,
      is_system: false,
      system_purpose: null,
      managed_by_goal_id: null,
    })
  })

  it('renders the account balance with shared MoneyParts typography', () => {
    renderAccountDetailPage()

    expect(screen.getAllByLabelText('1,234.56 HKD').length).toBeGreaterThan(0)
    expect(document.querySelector('[data-card-surface="vestry"]')).not.toBeNull()
    expect(document.querySelector('[data-card-surface="brand"]')).toBeNull()
  })

  it.each([
    ['reconciliation', { type: 'transfer', entry_kind: 'reconciliation' }],
    [
      'subscription charge',
      {
        type: 'expense',
        entry_kind: 'subscription_charge',
        subscription_id: 'sub-1',
      },
    ],
  ])(
    'opens a %s in account activity and allows deletion without editing amounts',
    async (_label, source) => {
      accountHooks.transactions = [
        transactionFixture({
          ...source,
          description: 'Historical transaction',
          destination_account_id: 'contra-1',
          destination_account: 'Reconciliation',
        }),
      ]
      vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true))
      accountHooks.deleteTransaction.mutateAsync.mockResolvedValue({
        success: true,
      })
      renderAccountDetailPage()

      await userEvent.click(
        screen.getByRole('button', {
          name: 'Review transaction: Historical transaction',
        })
      )
      expect(screen.getByRole('button', { name: 'Edit amount' })).toBeDisabled()
      const deleteButton = screen.getByRole('button', {
        name: 'Delete transaction',
      })
      await userEvent.click(deleteButton)
      expect(accountHooks.deleteTransaction.mutateAsync).not.toHaveBeenCalled()
      await userEvent.click(deleteButton)
      expect(accountHooks.deleteTransaction.mutateAsync).toHaveBeenCalledExactlyOnceWith('tx-1')
      expect(accountHooks.updateTransaction.mutateAsync).not.toHaveBeenCalled()
    }
  )

  it.each([
    [45678.9, '45,678.90 HKD'],
    [-17914.84, '-17,914.84 HKD'],
    [0, '0.00 HKD'],
  ])('uses the canonical signed card balance %s for the detail headline', (balance, formatted) => {
    Object.assign(accountHooks.account, { type: 'credit_card', current_balance: balance })
    renderAccountDetailPage()
    const label = screen.getByText('Balance', { selector: 'div.text-zinc-600' })
    expect(
      within(label.nextElementSibling as HTMLElement).getByLabelText(String(formatted))
    ).toBeInTheDocument()
    expect(screen.queryByText('Current amount owed')).not.toBeInTheDocument()
  })

  it('lets the account activity scrollport own unclipped rounded row bleed', () => {
    accountHooks.transactions = [transactionFixture({ description: 'Anytime Fitness' })]

    renderAccountDetailPage()

    const table = screen.getByRole('table', { name: 'Transaction activity' })
    expect(table.parentElement).toHaveClass('overflow-auto', 'scrollbar-hide')
    expect(table.parentElement?.parentElement).not.toHaveClass('overflow-auto')
    expect(within(table).getAllByRole('columnheader')[0]?.closest('thead')).not.toHaveClass(
      'sticky'
    )
  })

  it('keeps Goal-owned accounts read-only and points mutations back to the Goal', () => {
    Object.assign(accountHooks.account, {
      is_system: true,
      system_purpose: 'goal_funding',
      managed_by_goal_id: 'goal-1',
    })

    renderAccountDetailPage()

    expect(screen.getByRole('link', { name: 'Managed from its Goal' })).toHaveAttribute(
      'href',
      '/goals/goal-1'
    )
    expect(screen.queryByRole('button', { name: 'Card setup' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reconcile balance' })).not.toBeInTheDocument()
  })

  it('clears the full FX contract when editing a foreign purchase amount', async () => {
    const user = userEvent.setup()
    accountHooks.transactions = [
      transactionFixture({
        description: 'Foreign dinner',
        amount: 100,
        currency: 'USD',
        original_amount: 100,
        original_currency: 'USD',
        settled_amount: 780,
        settled_currency: 'HKD',
        executed_fx_rate: 7.8,
        entry_kind: 'foreign_purchase',
      }),
    ]
    accountHooks.updateTransaction.mutateAsync.mockResolvedValue({ success: true })

    renderAccountDetailPage()
    await user.click(await screen.findByText('Foreign dinner'))
    await user.click(await screen.findByRole('button', { name: 'Edit amount' }))
    const amountInput = screen.getByRole('spinbutton', { name: 'Edit amount' })
    await user.clear(amountInput)
    await user.type(amountInput, '120')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(accountHooks.updateTransaction.mutateAsync).toHaveBeenCalledTimes(1))
    expect(accountHooks.updateTransaction.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'tx-1',
        amount: 120,
        currency: 'USD',
        entry_kind: null,
        original_amount: 120,
        original_currency: 'USD',
        settled_amount: null,
        settled_currency: null,
        executed_fx_rate: null,
        fx_fee_amount: null,
        fx_fee_currency: null,
        fx_rate_source: null,
      })
    )
  })

  it('deletes an account through an explicit confirmation dialog', async () => {
    accountHooks.deleteAccount.mutateAsync.mockResolvedValue({
      data: { success: true, message: 'Account deleted successfully' },
      status: 200,
    })
    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Account actions' }))
    await userEvent.click(screen.getByRole('button', { name: 'Delete account' }))

    const confirmation = screen.getByRole('alertdialog')
    expect(within(confirmation).getByText('Cash account')).toBeInTheDocument()
    expect(within(confirmation).getByText('This action cannot be undone.')).toBeInTheDocument()

    await userEvent.click(within(confirmation).getByRole('button', { name: 'Delete permanently' }))

    await waitFor(() => {
      expect(accountHooks.deleteAccount.mutateAsync).toHaveBeenCalledWith({
        accountId: 'acct_cash',
      })
    })
  })

  it('offers reversible archive separately from permanent deletion', async () => {
    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Account actions' }))
    await userEvent.click(screen.getByRole('button', { name: 'Archive account' }))

    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith('/accounts/acct_cash/archive', {
        method: 'POST',
      })
    })
    expect(accountHooks.deleteAccount.mutateAsync).not.toHaveBeenCalled()
  })

  it('opens the reconcile balance dialog and prefills the current balance', async () => {
    renderAccountDetailPage()

    const reconcileButton = screen.getByRole('button', { name: 'Reconcile balance' })
    expect(reconcileButton.querySelector('svg')).not.toBeNull()
    await userEvent.click(reconcileButton)

    const dialog = screen.getByRole('dialog')
    const dialogHeader = dialog.querySelector('header')
    expect(dialogHeader).not.toBeNull()
    expect(within(dialogHeader as HTMLElement).getByText('Reconcile')).toBeInTheDocument()
    const accountHeaderPill = dialogHeader?.querySelector('[data-slot="vestry-account-pill"]')
    expect(accountHeaderPill).toHaveTextContent('Cash account')
    expect(
      within(dialog).getByRole('heading', { name: 'Reconcile current balance' })
    ).toBeInTheDocument()
    const accountPill = within(dialog).getByRole('button', { name: 'Account: Cash account' })
    expect(accountPill).toBeDisabled()
    expect(accountPill).toHaveTextContent('Cash account')
    expect(within(dialog).getByRole('button', { name: 'Date: Today' })).toBeInTheDocument()
    expect(screen.getByDisplayValue('1234.56')).toBeInTheDocument()
    const currencyPill = screen.getByRole('combobox', { name: 'Currency' })
    expect(currencyPill).toBeDisabled()
    expect(currencyPill).toHaveClass('disabled:opacity-100')
    expect(screen.getByPlaceholderText('What is this reconcile for?')).toHaveAttribute(
      'aria-label',
      'Description'
    )
    expect(screen.queryByText('Note')).not.toBeInTheDocument()
  })

  it('preserves the account currency minor units in reconciliation input', async () => {
    Object.assign(accountHooks.account, {
      currency_code: 'KWD',
      current_balance: 1.234,
    })

    renderAccountDetailPage()
    await userEvent.click(screen.getByRole('button', { name: 'Reconcile balance' }))

    const input = screen.getByDisplayValue('1.234')
    expect(input).toHaveAttribute('step', '0.001')
  })

  it('posts the editable reconciliation date selected from the shared date picker', async () => {
    const yesterday = new Date()
    yesterday.setDate(yesterday.getDate() - 1)
    const expectedDate = getLocalDateKey(yesterday)

    renderAccountDetailPage()
    await userEvent.click(screen.getByRole('button', { name: 'Reconcile balance' }))
    await userEvent.click(screen.getByRole('button', { name: 'Date: Today' }))
    await userEvent.click(screen.getByText('Yesterday'))
    await userEvent.click(screen.getByRole('button', { name: 'Reconcile' }))

    await waitFor(() =>
      expect(customFetch).toHaveBeenCalledWith(
        '/accounts/acct_cash/reconciliations/target-balance',
        expect.objectContaining({
          method: 'POST',
          body: expect.objectContaining({ date: expectedDate }),
        })
      )
    )
  })

  it('shows the original balance and the server adjustment preview', async () => {
    vi.mocked(customFetch).mockImplementation((url: string) =>
      Promise.resolve(
        url.endsWith('/reconciliations/preview') ? { direction: 'increase', amount: '265.44' } : []
      )
    )
    renderAccountDetailPage()
    await userEvent.click(screen.getByRole('button', { name: 'Reconcile balance' }))

    const dialog = screen.getByRole('dialog')
    const targetInput = within(dialog).getByRole('textbox', { name: 'New balance' })
    expect(targetInput).toHaveValue('1234.56')
    expect(within(dialog).queryByLabelText(/Current balance/)).not.toBeInTheDocument()

    await userEvent.clear(targetInput)
    await userEvent.type(targetInput, '1500')

    const adjustmentPill = await within(dialog).findByLabelText('Increase adjustment of 265.44 HKD')
    expect(adjustmentPill.closest('footer')).not.toBeNull()
    expect(adjustmentPill.querySelector('svg')).not.toBeNull()
    expect(within(dialog).queryByText('Adjustment')).not.toBeInTheDocument()
    expect(within(dialog).queryByText('Increase')).not.toBeInTheDocument()
    expect(adjustmentPill).toHaveTextContent('265.44 HKD')
  })

  it.each([200, -200])(
    'keeps a %s balance correction visible and deletable in its open cycle',
    async (correction) => {
      Object.assign(accountHooks.account, {
        name: 'Visa',
        type: 'credit_card',
        account_role: 'liability',
        credit_card: { credit_limit: 10000 },
      })
      accountHooks.transactions = [
        transactionFixture({
          type: 'transfer',
          entry_kind: 'reconciliation',
          amount: 200,
          date: '2026-06-02',
          description: 'Payment balance correction',
          source_account_id: correction > 0 ? 'contra-1' : 'acct_cash',
          destination_account_id: correction > 0 ? 'acct_cash' : 'contra-1',
        }),
      ]
      vi.mocked(customFetch).mockImplementation((url: string) =>
        Promise.resolve(
          url === '/accounts/acct_cash/statements'
            ? [
                statementFixture({
                  is_open: true,
                  balance_correction_amount: correction,
                  correction_activity_total: correction,
                  correction_transaction_ids: ['tx-1'],
                  activity_amounts: { 'tx-1': correction },
                }),
              ]
            : []
        )
      )
      renderAccountDetailPage()
      expect(await screen.findByText('Balance corrections')).toBeInTheDocument()
      expect(screen.queryByText('Payments & credits')).not.toBeInTheDocument()
      expect(screen.queryByText('Charges')).not.toBeInTheDocument()
      await userEvent.click(screen.getByText('Payment balance correction'))
      expect(screen.getByRole('button', { name: 'Delete transaction' })).toBeEnabled()
      await openStatementBreakdown()
      const line = screen.getByText('Balance correction', { selector: 'dt' })
      expect(line.parentElement?.nextElementSibling).toHaveTextContent(
        `${correction > 0 ? '+' : '-'}200.00 HKD`
      )
    }
  )

  it('disables statement carry forward from the statement breakdown dialog', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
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
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()
    await openStatementBreakdown()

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
      type: 'credit_card',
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
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()
    await openStatementBreakdown()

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
      type: 'credit_card',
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
            cycle_state: 'open',
            obligation_state: 'forecast',
            reminder_state: 'not_eligible',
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
            cycle_state: 'naturally_closed',
            obligation_state: 'unpaid',
            reminder_state: 'overdue',
          }),
        ])
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByText('Open')).toBeInTheDocument()
    expect(await screen.findByText('Overdue')).toBeInTheDocument()
    expect(screen.queryByText('current')).not.toBeInTheDocument()
  })

  it('shows a manually closed unpaid statement as closed instead of overdue', async () => {
    Object.assign(accountHooks.account, {
      name: 'Pluse CNY',
      type: 'credit_card',
      currency_code: 'CNY',
      current_balance: -282,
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
            statement_balance: 282,
            remaining_due: 282,
            status: 'overdue',
            manually_closed: true,
            manual_close_date: '2026-07-30',
            cycle_state: 'manually_closed',
            obligation_state: 'unpaid',
            reminder_disposition: 'user_suppressed',
            reminder_state: 'suppressed',
            reminder_reason: 'user_suppressed',
            recommendation_allowed: false,
          }),
        ])
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByText('Closed')).toBeInTheDocument()
    expect(screen.queryByText('Overdue')).not.toBeInTheDocument()
    expect(screen.getAllByLabelText('282.00 CNY').length).toBeGreaterThan(0)
    await openStatementBreakdown()
    expect(within(screen.getByRole('dialog')).getByText('Statement closed')).toBeInTheDocument()
  })

  it('does not offer manual close for an expired historical statement', async () => {
    Object.assign(accountHooks.account, {
      name: 'Alipay Huabei',
      type: 'credit_card',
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
            cycle_state: 'naturally_closed',
            obligation_state: 'unpaid',
            reminder_state: 'overdue',
            manual_close_actionable: false,
          }),
        ])
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByRole('heading', { name: 'Statement April 2026' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close statement' })).not.toBeInTheDocument()
  })

  it('manually closes a statement from statement details', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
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
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()
    await openStatementBreakdown()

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
      type: 'credit_card',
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
            charge_transaction_ids: ['tx-post-close-charge'],
            new_charges: 36,
            statement_balance: 36,
            is_open: true,
            status: 'open',
            cycle_state: 'open',
            obligation_state: 'forecast',
            reminder_state: 'not_eligible',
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
            cycle_state: 'manually_closed',
            obligation_state: 'paid',
            reminder_state: 'resolved',
            timeline_node_state: 'inactive',
            timeline_segment_state: 'inactive',
            manually_closed: true,
            manual_close_date: '2026-07-02',
          }),
        ])
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    expect(await screen.findByText('Post-close charge')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Statement July 2026' })).toBeInTheDocument()
  })

  it.each([true, false])(
    'keeps explicitly bound payment details with their statement (closed=%s)',
    async (closed) => {
      Object.assign(accountHooks.account, {
        name: 'Pluse HKD',
        type: 'credit_card',
        account_role: 'liability',
        currency_code: 'HKD',
        current_balance: -591.3,
        card_network: 'visa',
        credit_card: { statement_day: 19, payment_due_day: 3, credit_limit: 10000 },
      })
      accountHooks.transactions = [
        transactionFixture({
          id: 'bound-payment',
          type: 'transfer',
          entry_kind: 'transfer',
          description: 'Payment for September',
          date: '2026-09-17',
          amount: 893.71,
          source_account_id: 'funding',
          destination_account_id: 'acct_cash',
        }),
        transactionFixture({
          id: 'unbound-credit',
          type: 'transfer',
          entry_kind: 'transfer',
          description: 'Unbound transfer',
          date: '2026-09-17',
          amount: 10,
          source_account_id: 'funding',
          destination_account_id: 'acct_cash',
        }),
      ]
      vi.mocked(customFetch).mockImplementation((url: string) => {
        if (url === '/accounts/acct_cash/statements')
          return Promise.resolve([
            ...(closed
              ? [
                  statementFixture({
                    id: 'october',
                    credit_transaction_ids: ['unbound-credit'],
                    activity_amounts: { 'unbound-credit': 10 },
                    cycle_start_date: '2026-09-19',
                    closing_date: '2026-10-19',
                    due_date: '2026-11-03',
                    is_open: true,
                    cycle_state: 'open',
                    status: 'open',
                    statement_balance: 591.3,
                  }),
                ]
              : []),
            statementFixture({
              id: 'september',
              cycle_start_date: '2026-08-19',
              closing_date: '2026-09-19',
              due_date: '2026-10-03',
              manual_close_date: closed ? '2026-09-17' : null,
              is_open: !closed,
              manually_closed: closed,
              cycle_state: closed ? 'manually_closed' : 'open',
              credit_transaction_ids: closed
                ? ['bound-payment']
                : ['bound-payment', 'unbound-credit'],
              activity_amounts: { 'bound-payment': 893.71, 'unbound-credit': 10 },
              cash_paid_amount: 893.71,
              paid_amount: 893.71,
              payments_credits: 893.71,
              payment_progress_paid_percent: 60,
              payment_progress_label: '60% paid',
              statement_balance: 1485.01,
            }),
          ])
        if (url.endsWith('/payment-preview'))
          return Promise.resolve({
            payment_amount: '1000.00',
            funding_amount: '200.00',
            remaining_due: '500.00',
            card_credit: '0.00',
            snapshot_fingerprint: 'snapshot',
          })
        return Promise.resolve([])
      })
      renderAccountDetailPage()
      const september = (
        await screen.findByRole('heading', { name: 'Statement September 2026' })
      ).closest('section')!
      expect(within(september).getByText('Payment for September')).toBeInTheDocument()
      expect(within(september).getByText('60% paid')).toBeInTheDocument()
      if (closed) {
        const october = screen
          .getByRole('heading', { name: 'Statement October 2026' })
          .closest('section')!
        expect(within(october).queryByText('Payment for September')).not.toBeInTheDocument()
        expect(within(october).getByText('Unbound transfer')).toBeInTheDocument()
      } else {
        expect(within(september).getByText('Unbound transfer')).toBeInTheDocument()
      }
    }
  )

  it('edits credit card last 4 digits from card setup', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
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
    const last4Input = screen.getByLabelText('Card number')
    expect(last4Input).toHaveValue('8888')

    await userEvent.clear(last4Input)
    await userEvent.type(last4Input, '12ab345')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByRole('button', { name: /Save account/i }))

    expect(accountHooks.updateAccount.mutateAsync).toHaveBeenCalledWith({
      accountId: 'acct_cash',
      data: expect.objectContaining({
        card_network: 'visa',
        card_last4: '1234',
      }),
    })
  })

  it('edits the account card name from card setup', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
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
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    const cardNameInput = screen.getByLabelText('Account name')
    expect(cardNameInput).toHaveValue('HSBC Visa')

    await userEvent.clear(cardNameInput)
    await userEvent.type(cardNameInput, 'HSBC Pulse')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByRole('button', { name: /Save account/i }))

    expect(accountHooks.updateAccount.mutateAsync).toHaveBeenCalledWith({
      accountId: 'acct_cash',
      data: expect.objectContaining({
        name: 'HSBC Pulse',
      }),
    })
  })

  it('changes card brand without sending structural account fields', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC One',
      type: 'asset',
      currency_code: 'HKD',
      account_role: 'asset',
      card_network: 'mastercard',
      card_last4: '8888',
      credit_card: null,
    })

    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Card setup' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByRole('button', { name: 'Card brand' }))
    await userEvent.click(screen.getByRole('button', { name: 'Amex' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByRole('button', { name: /Save account/i }))

    const update = accountHooks.updateAccount.mutateAsync.mock.calls[0]?.[0]
    expect(update).toEqual({
      accountId: 'acct_cash',
      data: expect.objectContaining({ card_network: 'amex' }),
    })
    expect(update?.data).not.toHaveProperty('subtype')
    expect(update?.data).not.toHaveProperty('account_type')
    expect(update?.data).not.toHaveProperty('currency_code')
  })

  it('rejects a zero fixed minimum before saving card setup', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      card_network: 'visa',
      card_last4: '8888',
      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
        autopay_mode: 'off',
        minimum_payment_rule: 'issuer_default',
        minimum_payment_fixed_amount: null,
      },
    })

    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Card setup' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByLabelText('Minimum payment rule'))
    await userEvent.click(screen.getByRole('button', { name: 'Fixed amount' }))
    await userEvent.type(screen.getByLabelText('Fixed minimum payment amount'), '0')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))

    expect(
      screen.getByText('Fixed minimum payment amount must be greater than zero.')
    ).toBeInTheDocument()
    expect(accountHooks.updateAccount.mutateAsync).not.toHaveBeenCalled()
  })

  it('keeps manual recording available for a zero forecast and exposes settings directly', async () => {
    Object.assign(accountHooks.account, {
      name: 'Visa Gold',
      type: 'credit_card',
      account_role: 'liability',
      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
        minimum_payment_rule: 'issuer_default',
      },
    })
    vi.mocked(customFetch).mockImplementation((url: string) =>
      Promise.resolve(
        url.endsWith('/statements')
          ? [
              statementFixture({
                statement_balance: 0,
                remaining_due: 0,
                full_payment_available: false,
                is_open: true,
                cycle_state: 'open',
                obligation_state: 'forecast',
              }),
            ]
          : []
      )
    )
    renderAccountDetailPage()
    expect(await screen.findByText('forecast', { exact: true })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Record statement payment' }))
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveValue('')
    await userEvent.click(screen.getByRole('button', { name: 'Close statement payment' }))
    await openStatementBreakdown()
    expect(screen.getByRole('button', { name: 'Disable carry forward' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Close statement' })).toBeVisible()
    expect(screen.getByRole('dialog').querySelector('details')).toBeNull()
  })

  it('offers asset accounts in every currency for statement payment', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
        minimum_payment_rule: 'issuer_default',
        default_funding_account_id: null,
      },
    })
    accountHooks.otherAccounts = [
      {
        id: 'acct-hkd',
        name: 'HKD current account',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 8000,
      },
      {
        id: 'acct-usd',
        name: 'USD current account',
        type: 'asset',
        currency_code: 'USD',
        current_balance: 1000,
      },
    ]
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([statementFixture()])
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    await userEvent.click(await screen.findByRole('button', { name: 'Record statement payment' }))
    await userEvent.click(screen.getByRole('button', { name: /Pay from:/ }))

    expect(screen.getByText('HKD current account')).toBeInTheDocument()
    expect(screen.getByText('USD current account')).toBeInTheDocument()
  })

  it('posts a cross-currency custom repayment through the shared transfer UI', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC CNY',
      type: 'credit_card',
      currency_code: 'CNY',
      current_balance: -1500,
      account_role: 'liability',
      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
        minimum_payment_rule: 'issuer_default',
        default_funding_account_id: null,
      },
    })
    accountHooks.otherAccounts = [
      {
        id: 'acct-usd',
        name: 'USD current account',
        type: 'asset',
        currency_code: 'USD',
        current_balance: 1000,
      },
    ]
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([statementFixture()])
      }
      if (url === '/accounts/acct_cash/statements/stmt-1/pay') {
        return Promise.resolve({ statement: statementFixture(), transaction: {} })
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    await userEvent.click(await screen.findByRole('button', { name: 'Record statement payment' }))
    expect(screen.getByLabelText('Payment amount in CNY')).toHaveValue('1500.00')
    await userEvent.click(screen.getByRole('button', { name: /Pay from:/ }))
    await userEvent.click(screen.getByText('USD current account'))
    await userEvent.type(screen.getByLabelText('Account debit in USD'), '200')
    await userEvent.clear(screen.getByLabelText('Payment amount in CNY'))
    await userEvent.type(screen.getByLabelText('Payment amount in CNY'), '1000')
    expect(screen.queryByRole('button', { name: /Underpayment handling/ })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Review payment', exact: true }))
    await userEvent.click(
      await screen.findByRole('button', { name: 'Record payment', exact: true })
    )

    const paymentCall = vi
      .mocked(customFetch)
      .mock.calls.find(([url]) => url === '/accounts/acct_cash/statements/stmt-1/pay')
    expect(paymentCall?.[1]?.body).toEqual(
      expect.objectContaining({
        mode: 'custom',
        custom_amount: '1000.00',
        funding_account_id: 'acct-usd',
        funding_amount: '200.00',
        expected_snapshot_fingerprint: 'snapshot',
      })
    )
  })

  it('shows only the unpaid portion of the minimum after a partial payment', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1800,
      account_role: 'liability',
      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
        minimum_payment_rule: 'fixed_amount',
        minimum_payment_fixed_amount: 500,
        default_funding_account_id: 'acct-hkd',
      },
    })
    accountHooks.otherAccounts = [
      {
        id: 'acct-hkd',
        name: 'HKD current account',
        type: 'asset',
        currency_code: 'HKD',
      },
    ]
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([
          statementFixture({
            statement_balance: 2000,
            minimum_payment_due: 500,
            minimum_remaining_due: 300,
            paid_amount: 200,
            cash_paid_amount: 200,
            remaining_due: 1800,
          }),
        ])
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    await userEvent.click(await screen.findByRole('button', { name: 'Record statement payment' }))
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveValue('1800.00')
    await userEvent.click(screen.getByRole('button', { name: /Minimum amount due/ }))
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveValue('300.00')
  })

  it('prefills the full-balance minimum fallback in the shared details step', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      card_network: 'visa',
      card_last4: '8888',
      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
        autopay_mode: 'off',
        minimum_payment_rule: 'issuer_default',
      },
    })

    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Card setup' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByLabelText('Minimum payment rule'))

    expect(screen.getAllByText('Full statement balance fallback').length).toBeGreaterThan(0)
    expect(screen.queryByText('Issuer default')).not.toBeInTheDocument()
  })

  it('reuses one idempotency key when a statement payment is retried', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,
      account_role: 'liability',
      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
        minimum_payment_rule: 'issuer_default',
        default_funding_account_id: 'acct-hkd',
      },
    })
    accountHooks.otherAccounts = [
      {
        id: 'acct-hkd',
        name: 'HKD current account',
        type: 'asset',
        currency_code: 'HKD',
      },
    ]
    let paymentAttempts = 0
    vi.mocked(customFetch).mockImplementation((url: string, init?: { method?: string }) => {
      if (url === '/accounts/acct_cash/statements' && init?.method === 'GET') {
        return Promise.resolve([statementFixture()])
      }
      if (url === '/accounts/acct_cash/statements/stmt-1/pay') {
        paymentAttempts += 1
        if (paymentAttempts === 1) return Promise.reject(new Error('Network response lost'))
        return Promise.resolve({ statement: statementFixture(), transaction: {} })
      }
      if (url.endsWith('/payment-preview'))
        return Promise.resolve({
          payment_amount: '1000.00',
          funding_amount: '200.00',
          remaining_due: '500.00',
          card_credit: '0.00',
          snapshot_fingerprint: 'snapshot',
        })
      return Promise.resolve([])
    })

    renderAccountDetailPage()

    await userEvent.click(await screen.findByRole('button', { name: 'Record statement payment' }))
    await userEvent.click(screen.getByRole('button', { name: 'Review payment', exact: true }))
    await userEvent.click(
      await screen.findByRole('button', { name: 'Record payment', exact: true })
    )
    expect(await screen.findByText('Network response lost')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Record payment', exact: true }))

    const paymentCalls = vi
      .mocked(customFetch)
      .mock.calls.filter(([url]) => url === '/accounts/acct_cash/statements/stmt-1/pay')
    const firstBody = paymentCalls[0]?.[1]?.body as Record<string, unknown>
    const secondBody = paymentCalls[1]?.[1]?.body as Record<string, unknown>
    expect(firstBody.idempotency_key).toEqual(expect.any(String))
    expect(secondBody.idempotency_key).toBe(firstBody.idempotency_key)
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
    cash_paid_amount: 0,
    effective_paid_amount: 0,
    minimum_remaining_due: 1500,
    minimum_payment_available: true,
    full_payment_available: true,
    remaining_due: 1500,
    previous_balance_display: -1000,
    new_charges_display: -500,
    carry_forward_balance: -1500,
    carry_forward_kind: 'owing',
    later_applied_amount: 0,
    credit_activity_total: 0,
    correction_activity_total: 0,
    activity_amounts: { 'tx-1': -10, 'tx-post-close-charge': -36 },
    charge_transaction_ids: [],
    credit_transaction_ids: [],
    correction_transaction_ids: [],
    statement_credit_amount: 0,
    signed_remainder: 1500,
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
    cycle_state: 'naturally_closed',
    obligation_state: 'unpaid',
    payment_attribution_basis: 'effective_fifo_allocated',
    reminder_disposition: 'active',
    reminder_suppression_reason: null,
    reminder_disposition_updated_at: null,
    reminder_suppressed_by_actor: null,
    reminder_state: 'upcoming',
    reminder_reason: 'before_due',
    recommendation_allowed: true,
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
