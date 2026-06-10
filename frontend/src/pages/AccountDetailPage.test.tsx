import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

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
  })

  it('opens the reconcile balance dialog without entering an update loop', async () => {
    renderAccountDetailPage()

    await userEvent.click(screen.getByRole('button', { name: 'Reconcile balance' }))

    expect(screen.getByRole('heading', { name: 'Reconcile current balance' })).toBeInTheDocument()
    expect(screen.getByDisplayValue('1234.56')).toBeInTheDocument()
  })
})
