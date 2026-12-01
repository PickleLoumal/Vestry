import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { ApiError, customFetch } from '@/shared/api'

import { AccountDetailPage } from './AccountDetailPage'

vi.mock('@/components/accounts/AccountFavoriteButton', () => ({
  AccountFavoriteButton: () => null,
}))

const accountHooks = vi.hoisted(() => {
  const account = Object.fromEntries([
    ['id', 'acct_cash'],
    ['name', 'Cash account'],
    ['type', 'asset'],
    ['currency_code', 'HKD'],
    ['current_balance', 1234.56],
    ['include_net_worth', true],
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
  }
})

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  getReadAccountArchiveStateAccountsArchiveStateGetQueryKey: () => ['/accounts/archive-state'],
  readAccountArchiveStateAccountsArchiveStateGet: async () => ({ archived_account_ids: [] }),
  getListAccountsAccountsGetQueryKey: () => ['/accounts/'],
  getGetAccountAccountsAccountIdGetQueryKey: (id: string) => ['/accounts', id],
  updateAccountAccountsAccountIdPut: (accountId: string, data: unknown) =>
    accountHooks.updateAccount.mutateAsync({ accountId, data }),
  useGetAccountAccountsAccountIdGet: () => ({ data: accountHooks.account }),
  useListAccountsAccountsGet: () => ({
    data: { data: [accountHooks.account, ...accountHooks.otherAccounts] },
  }),
  useUpdateAccountAccountsAccountIdPut: () => accountHooks.updateAccount,
  listCreditCardStatementsAccountsAccountIdStatementsGet: (accountId: string) =>
    customFetch(`/accounts/${accountId}/statements`, { method: 'GET' }),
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

vi.mock('@/shared/api', async () => ({
  ApiError: (await import('@/shared/api/fetcher')).ApiError,
  customFetch: vi.fn(),
}))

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

      card_network: 'generic',
      card_last4: null,
      credit_card: null,
      is_system: false,
      system_purpose: null,
      managed_by_goal_id: null,
    })
  })

  it.each([
    ['statement', 'pointer', 1000],
    ['activity group', 'pointer', 1000],
    ['statement', 'keyboard', 1000],
    ['statement', 'pointer', 1600],
  ] as const)(
    'keeps the %s toggle in place after expand, scroll, collapse (%s, content height %s)',
    async (target, input, collapsedHeight) => {
      Object.assign(accountHooks.account, {
        type: 'credit_card',

        credit_card: { current_statement_date: '2026-06-14' },
      })
      accountHooks.transactions = [transactionFixture()]
      vi.mocked(customFetch).mockImplementation((url: string) =>
        Promise.resolve(
          url.endsWith('/statements')
            ? [statementFixture({ charge_transaction_ids: ['tx-1'] })]
            : []
        )
      )
      renderAccountDetailPage()
      const statementToggle = await screen.findByRole('button', {
        name: 'Collapse Statement June 2026',
      })
      const toggle =
        target === 'statement' ? statementToggle : screen.getByRole('button', { name: /Charges/ })
      const main = screen.getByRole('main')
      const scroller = main.parentElement!
      const activate = async () => {
        if (input === 'keyboard') {
          toggle.focus()
          await userEvent.keyboard('{Enter}')
        } else {
          await userEvent.click(toggle)
        }
      }

      // JSDOM has no layout. Model CSSOM's scroll-range clamp using the actual
      // disclosure state and content min-height; this is not browser visual QA.
      let offset = 0
      Object.defineProperties(scroller, {
        clientHeight: { configurable: true, value: 800 },
        scrollHeight: {
          configurable: true,
          get: () =>
            Math.max(
              toggle.getAttribute('aria-expanded') === 'true' ? 2400 : collapsedHeight,
              Number.parseFloat(main.style.minHeight) || 0
            ),
        },
        scrollTop: {
          configurable: true,
          get: () => {
            offset = Math.min(offset, scroller.scrollHeight - scroller.clientHeight)
            return offset
          },
          set: (value: number) => {
            offset = value
          },
        },
      })
      const toggleViewportTop = () => 800 - scroller.scrollTop
      await activate()
      await activate()
      scroller.scrollTop = 400
      fireEvent.scroll(scroller)
      const before = toggleViewportTop()
      await activate()
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      expect(toggleViewportTop()).toBe(before)

      // Repeated toggles do not accumulate empty height.
      await activate()
      await activate()
      expect(scroller.scrollHeight).toBe(Math.max(collapsedHeight, 1200))
      expect(toggleViewportTop()).toBe(before)

      // Release the retained tail only as the user scrolls back up.
      scroller.scrollTop = 250
      fireEvent.scroll(scroller)
      expect(scroller.scrollHeight).toBe(Math.max(collapsedHeight, 1050))
      expect(scroller.scrollTop).toBe(250)
      scroller.scrollTop = 0
      fireEvent.scroll(scroller)
      expect(scroller.scrollHeight).toBe(collapsedHeight)
      expect(main.style.minHeight).toBe('')
    }
  )

  it('renders the period-end balance with shared MoneyParts typography', async () => {
    vi.mocked(customFetch).mockImplementation(async (url) =>
      String(url).includes('/balance-history')
        ? ({ points: [{ date: '2026-10-16', balance: 1234.56 }] } as never)
        : ([] as never)
    )
    renderAccountDetailPage()

    await waitFor(() =>
      expect(screen.getByLabelText('Balance at period end')).toHaveTextContent('1,234.56')
    )
    expect(document.querySelector('[data-card-surface="vestry"]')).not.toBeNull()
    expect(document.querySelector('[data-card-surface="brand"]')).toBeNull()
  })

  it.each([
    ['reconciliation', { type: 'transfer', entry_kind: 'reconciliation' }, true],
    [
      'subscription charge',
      {
        type: 'expense',
        entry_kind: 'subscription_charge',
        subscription_id: 'sub-1',
      },
      true,
    ],
    ['payment', { type: 'transfer', entry_kind: 'transfer' }, false],
    ['expense', { type: 'expense', entry_kind: 'expense' }, false],
  ])(
    'opens a %s in account activity and deletes it only after confirmation',
    async (_label, source, accountingReadOnly) => {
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
      const amountButton = screen.getByRole('button', { name: 'Edit amount' })
      if (accountingReadOnly) expect(amountButton).toBeDisabled()
      else expect(amountButton).toBeEnabled()
      const deleteButton = screen.getByRole('button', {
        name: 'Delete transaction',
      })
      await userEvent.click(deleteButton)
      expect(accountHooks.deleteTransaction.mutateAsync).not.toHaveBeenCalled()
      await userEvent.click(deleteButton)
      expect(accountHooks.deleteTransaction.mutateAsync).toHaveBeenCalledExactlyOnceWith(
        accountHooks.transactions[0]
      )
      expect(accountHooks.updateTransaction.mutateAsync).not.toHaveBeenCalled()
    }
  )

  it.each([45678.9, -17914.84, 0])(
    'shows the canonical historical card balance %s',
    async (balance) => {
      Object.assign(accountHooks.account, { type: 'credit_card', current_balance: 999 })
      vi.mocked(customFetch).mockImplementation(async (url) =>
        String(url).includes('/balance-history')
          ? ({ points: [{ date: '2026-10-16', balance }] } as never)
          : ([] as never)
      )
      renderAccountDetailPage()
      await waitFor(() =>
        expect(screen.getByLabelText('Balance at period end')).toHaveTextContent(
          balance.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
        )
      )
    }
  )

  it('lets the account activity scrollport own unclipped rounded row bleed', () => {
    accountHooks.transactions = [transactionFixture({ description: 'Anytime Fitness' })]

    renderAccountDetailPage()

    const table = screen.getByRole('table', { name: 'Transaction activity' })
    expect(table.closest('.overflow-y-auto')).toHaveClass('min-h-0', 'flex-1')
    expect(table.parentElement).not.toHaveClass('overflow-hidden')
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

  it('opens the reconcile balance dialog and prefills the current balance', async () => {
    renderAccountDetailPage()

    const reconcileButton = screen.getByRole('button', { name: 'Reconcile balance' })
    expect(reconcileButton.querySelector('svg')).not.toBeNull()
    await userEvent.click(reconcileButton)

    const dialog = screen.getByRole('dialog')
    const dialogHeader = dialog.querySelector('header')
    expect(dialogHeader).not.toBeNull()
    expect(within(dialogHeader as HTMLElement).getByText('Reconcile')).toBeInTheDocument()
    const accountHeaderPill = dialogHeader?.querySelector('[data-account-mention-id]')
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
    vi.mocked(customFetch).mockImplementation(async (url: string) =>
      url.endsWith('/reconciliations/preview')
        ? { amount: '0.00', direction: 'increase', current_balance: '1234.56' }
        : []
    )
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

  it('retries from the refreshed preview without losing a cent in the stale balance', async () => {
    const liveQueries = await vi.importActual<typeof import('@/components/transactions/api')>(
      '@/components/transactions/api'
    )
    vi.mocked(invalidateLedgerDerivedQueries).mockImplementationOnce(
      liveQueries.invalidateLedgerDerivedQueries
    )
    const initialBalance = '1234.56'
    const latestBalance = '90071992547409.91'
    const target = '90071992547409.92'
    let stale = false
    vi.mocked(customFetch).mockImplementation(async (url: string) => {
      if (url.endsWith('/reconciliations/preview')) {
        return {
          amount: stale ? '0.01' : '90071992546175.36',
          direction: 'increase',
          current_balance: stale ? latestBalance : initialBalance,
        }
      }
      if (url.endsWith('/reconciliations/target-balance') && !stale) {
        stale = true
        throw new ApiError(409, 'Stale balance', {
          detail: { error: 'stale_balance', current_balance: latestBalance },
        })
      }
      return []
    })
    renderAccountDetailPage()
    await userEvent.click(screen.getByRole('button', { name: 'Reconcile balance' }))
    const dialog = within(screen.getByRole('dialog'))
    fireEvent.change(dialog.getByRole('textbox', { name: 'New balance' }), {
      target: { value: target },
    })
    const submit = dialog.getByRole('button', { name: 'Reconcile' })
    await waitFor(() => expect(submit).toBeEnabled())
    await userEvent.click(submit)
    expect(await dialog.findByText(/90,071,992,547,409\.91 HKD/)).toBeInTheDocument()
    expect(await dialog.findByLabelText('Increase adjustment of 0.01 HKD')).toBeInTheDocument()
    await userEvent.click(submit)
    expect(await screen.findByText('Balance reconciled.')).toBeInTheDocument()

    const writes = vi.mocked(customFetch).mock.calls
      .filter(([url]) => url.endsWith('/reconciliations/target-balance'))
      .map(([, init]) => init?.body as {
        expected_current_balance: string
        target_balance: string
        idempotency_key: string
      })
    expect(writes.map((write) => [write.expected_current_balance, write.target_balance])).toEqual([
      [initialBalance, target],
      [latestBalance, target],
    ])
    expect(writes[1].idempotency_key).not.toBe(writes[0].idempotency_key)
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
    expect(
      screen.queryByRole('heading', { name: 'Disable carry forward?' })
    ).not.toBeInTheDocument()

    expect(customFetch).toHaveBeenCalledWith(
      '/accounts/acct_cash/statements/stmt-1/carry-forward',
      {
        method: 'PATCH',
        body: {
          disabled: true,
          note: null,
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

    expect(
      await screen.findByText(
        'Following derived statements start without this balance. This statement, bank-confirmed amounts and account debt remain unchanged.'
      )
    ).toBeInTheDocument()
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
            settled_amount: 0,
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
            settled_amount: 0,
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
            cycle_state: 'naturally_closed',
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
    expect(screen.queryByLabelText('282.00 CNY')).not.toBeInTheDocument()
    await openStatementBreakdown()
    expect(within(screen.getByRole('dialog')).getByText('Manually closed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reopen statement' })).toBeVisible()
  })

  it('offers manual close for an expired historical statement', async () => {
    Object.assign(accountHooks.account, {
      name: 'Alipay Huabei',
      type: 'credit_card',
      currency_code: 'CNY',
      current_balance: -1723.48,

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
            settled_amount: 0,
            status: 'overdue',
            is_open: false,
            cycle_state: 'naturally_closed',
            obligation_state: 'unpaid',
            reminder_state: 'overdue',
            manual_close_actionable: true,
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
    await openStatementBreakdown('Statement April 2026')
    expect(screen.getByRole('button', { name: 'Close statement' })).toBeVisible()
  })

  it('manually closes a statement from statement details', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,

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
            settled_amount: 0,
            status: 'paid',
            cycle_state: 'naturally_closed',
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
              cycle_state: 'open',
              credit_transaction_ids: closed
                ? ['bound-payment']
                : ['bound-payment', 'unbound-credit'],
              activity_amounts: { 'bound-payment': 893.71, 'unbound-credit': 10 },
              cash_paid_amount: 893.71,
              settled_amount: 893.71,
              payments_credits: 893.71,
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
      expect(within(september).queryByText('60% paid')).not.toBeInTheDocument()
      expect(within(september).queryByText('paid', { exact: true })).not.toBeInTheDocument()
      expect(within(september).queryByText('due', { exact: true })).not.toBeInTheDocument()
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

  it('opens inline account properties after flipping the card', async () => {
    accountHooks.updateAccount.mutateAsync.mockResolvedValue({ success: true })
    renderAccountDetailPage()
    fireEvent.click(screen.getByRole('button', { name: 'Show back of Cash account' }))
    await userEvent.click(screen.getByRole('button', { name: 'Edit account' }))
    const input = screen.getByLabelText('Account name')
    await userEvent.clear(input)
    await userEvent.type(input, 'Travel card{Enter}')
    await waitFor(() =>
      expect(accountHooks.updateAccount.mutateAsync).toHaveBeenCalledWith({
        accountId: 'acct_cash',
        data: { name: 'Travel card' },
      })
    )
    expect(screen.queryByRole('button', { name: 'Card setup' })).not.toBeInTheDocument()
  })

  it('changes the network inline without sending structural fields or payment rules', async () => {
    accountHooks.updateAccount.mutateAsync.mockResolvedValue({ success: true })
    renderAccountDetailPage()
    fireEvent.click(screen.getByRole('button', { name: 'Show back of Cash account' }))
    await userEvent.click(screen.getByRole('button', { name: 'Edit network' }))
    await userEvent.click(screen.getByRole('button', { name: 'Amex' }))
    await waitFor(() =>
      expect(accountHooks.updateAccount.mutateAsync).toHaveBeenCalledWith({
        accountId: 'acct_cash',
        data: { card_network: 'amex' },
      })
    )
    expect(screen.queryByLabelText('Autopay')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Minimum payment rule')).not.toBeInTheDocument()
  })

  it('hides payment for a zero open forecast and keeps statement settings available', async () => {
    accountHooks.otherAccounts = [
      {
        id: 'cash',
        name: 'Cash',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 1000,
      },
    ]
    Object.assign(accountHooks.account, {
      name: 'Visa Gold',
      type: 'credit_card',

      credit_card: {
        statement_day: 14,
        payment_due_day: 8,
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
    expect(await screen.findByRole('heading', { name: 'Statement June 2026' })).toBeVisible()
    expect(screen.queryByText('forecast', { exact: true })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Record statement payment' })
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Make a payment' })).not.toBeInTheDocument()
    await openStatementBreakdown()
    expect(screen.queryByRole('button', { name: 'Disable carry forward' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Close statement' })).toBeVisible()
    expect(screen.getByRole('dialog').querySelector('details')).toBeNull()
  })

  it.each(['HKD', 'JPY'])(
    'only offers payment on the current issued statement in %s',
    async (currency) => {
      Object.assign(accountHooks.account, {
        type: 'credit_card',

        currency_code: currency,
        credit_card: { current_statement_date: '2026-06-14' },
      })
      vi.mocked(customFetch).mockImplementation((url: string) =>
        Promise.resolve(
          url.endsWith('/statements')
            ? [
                statementFixture({
                  id: 'future',
                  closing_date: '2026-07-14',
                  is_open: true,
                  cycle_state: 'open',
                  obligation_state: 'forecast',
                  timeline_node_state: 'pending',
                  spending_progress: {
                    as_of_date: '2026-06-16',
                    period_day_count: 56,
                    observed_day_count: 3,
                    daily_spend: [10, 20, 30],
                    cumulative_spend: [10, 30, 60],
                    daily_payments: [0, 0, 0],
                    cumulative_payments: [0, 0, 0],
                    projected_cumulative_spend: [],
                    closing_day: 31,
                  },
                }),
                statementFixture(),
                statementFixture({
                  id: 'history',
                  closing_date: '2026-05-14',
                  timeline_node_state: 'inactive',
                }),
              ]
            : []
        )
      )
      renderAccountDetailPage()
      const current = await screen.findByRole('heading', { name: 'Statement June 2026' })
      expect(screen.getAllByRole('button', { name: 'Record statement payment' })).toHaveLength(1)
      expect(
        within(current.closest('section')!).getByRole('button', {
          name: 'Record statement payment',
        })
      ).toBeVisible()
      for (const title of ['Statement July 2026', 'Statement May 2026']) {
        await userEvent.click(screen.getByRole('button', { name: `Expand ${title}` }))
        const section = screen.getByRole('heading', { name: title }).closest('section')!
        expect(within(section).queryByRole('button', { name: /payment/i })).not.toBeInTheDocument()
        if (title === 'Statement July 2026') {
          expect(
            within(section).getByRole('slider', { name: 'Statement cycle spending progress' })
          ).toBeVisible()
        }
      }
    }
  )

  it('does not offer payment before the first statement is issued even when marked current', async () => {
    Object.assign(accountHooks.account, {
      type: 'credit_card',

      credit_card: { current_statement_date: '2026-06-14' },
    })
    vi.mocked(customFetch).mockImplementation((url: string) =>
      Promise.resolve(
        url.endsWith('/statements')
          ? [
              statementFixture({
                is_open: true,
                cycle_state: 'open',
                obligation_state: 'forecast',
                spending_progress: {
                  as_of_date: '2026-06-01',
                  period_day_count: 56,
                  observed_day_count: 19,
                  daily_spend: [],
                  cumulative_spend: [],
                  daily_payments: [],
                  cumulative_payments: [],
                  projected_cumulative_spend: [],
                  closing_day: 31,
                },
              }),
            ]
          : []
      )
    )
    renderAccountDetailPage()
    await screen.findByRole('heading', { name: 'Statement June 2026' })
    expect(
      screen.queryByRole('button', { name: 'Record statement payment' })
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Make a payment' })).not.toBeInTheDocument()
  })

  it('offers asset accounts in every currency for statement payment', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,

      credit_card: {
        current_statement_date: '2026-06-14',
        statement_day: 14,
        payment_due_day: 8,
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

      credit_card: {
        current_statement_date: '2026-06-14',
        statement_day: 14,
        payment_due_day: 8,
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
    await userEvent.click(screen.getByRole('button', { name: 'Make a payment' }))
    expect(screen.getByLabelText('Payment amount in CNY')).toHaveValue('1500.00')
    await userEvent.click(screen.getByRole('button', { name: /Pay from:/ }))
    await userEvent.click(screen.getByText('USD current account'))
    await userEvent.type(screen.getByLabelText('Account debit in USD'), '200')
    await userEvent.clear(screen.getByLabelText('Payment amount in CNY'))
    await userEvent.type(screen.getByLabelText('Payment amount in CNY'), '1000')
    expect(screen.queryByRole('button', { name: /Underpayment handling/ })).not.toBeInTheDocument()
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

      credit_card: {
        current_statement_date: '2026-06-14',
        statement_day: 14,
        payment_due_day: 8,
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
            settled_amount: 200,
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
    await userEvent.click(screen.getByRole('button', { name: 'Make a payment' }))
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveValue('1800.00')
    await userEvent.click(screen.getByRole('button', { name: /Minimum amount due/ }))
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveValue('300.00')
  })

  it('reuses one idempotency key when a statement payment is retried', async () => {
    Object.assign(accountHooks.account, {
      name: 'HSBC Visa',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -1500,

      credit_card: {
        current_statement_date: '2026-06-14',
        statement_day: 14,
        payment_due_day: 8,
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
    await userEvent.click(screen.getByRole('button', { name: 'Make a payment' }))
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
    settled_amount: 0,
    cash_paid_amount: 0,
    cycle_cash_payments: 0,
    balance_basis_adjustment: 0,
    ledger_difference: 0,
    minimum_remaining_due: 1500,
    minimum_payment_available: true,
    full_payment_available: true,
    remaining_due: 1500,
    previous_balance_display: -1000,
    new_charges_display: -500,
    closing_balance_display: -1500,
    closing_balance_kind: 'owing',
    credit_activity_total: 0,
    correction_activity_total: 0,
    activity_amounts: { 'tx-1': -10, 'tx-post-close-charge': -36 },
    charge_transaction_ids: [],
    credit_transaction_ids: [],
    correction_transaction_ids: [],
    statement_credit_amount: 0,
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
    payment_attribution_basis: 'posting_date',
    excluded_carry_amount: 0,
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
