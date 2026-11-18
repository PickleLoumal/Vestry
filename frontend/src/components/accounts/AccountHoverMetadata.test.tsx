import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { AccountResponse } from '@/shared/api'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import { listCreditCardStatementsAccountsAccountIdStatementsGet as loadStatements } from '@/shared/api/generated/endpoints/accounts/accounts'
import { AccountHoverMetadata } from './AccountHoverMetadata'
import { accountStatementsQueryOptions, currentAccountStatement } from './accountStatementsQuery'
import { CompactMoney } from '@/components/common/CompactMoney'
import { StatementCycleProgress } from '@/pages/AccountDetailPage/StatementCycleProgress'
vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  listCreditCardStatementsAccountsAccountIdStatementsGet: vi.fn(),
}))
const account = {
  id: 'card',
  name: 'Visa Gold',
  type: 'credit_card',
  currency_code: 'HKD',
  current_balance: 1,
  include_net_worth: true,
  card_network: 'visa',
  credit_card: { current_statement_date: '2026-10-14' },
} satisfies AccountResponse
const current = {
  account_id: 'card',
  closing_date: '2026-10-14',
  statement_balance: 12345,
  cash_paid_amount: 6542.85,
  spending_progress: { cumulative_payments: [6542.85] },
} as CreditCardStatementResponse
beforeEach(() => vi.mocked(loadStatements).mockReset())
it('defers statement reads until intent but shows cached payment status immediately', async () => {
  vi.mocked(loadStatements).mockResolvedValue([current])
  const client = new QueryClient()
  const content = (loadData: boolean) => (
    <QueryClientProvider client={client}>
      <AccountHoverMetadata account={account} loadData={loadData} />
    </QueryClientProvider>
  )
  const view = render(content(false))
  expect(loadStatements).not.toHaveBeenCalled()
  view.rerender(content(true))
  await screen.findByLabelText('Current statement payment: 53% paid')
  view.rerender(content(false))
  expect(screen.getByLabelText('Current statement payment: 53% paid')).toBeInTheDocument()
  expect(loadStatements).toHaveBeenCalledOnce()
  view.unmount()
  client.clear()
})
it('uses the current issued statement and reuses the account detail cache', () => {
  const client = new QueryClient()
  client.setQueryData(accountStatementsQueryOptions('card').queryKey, [
    {
      ...current,
      closing_date: '2026-11-14',
      spending_progress: { cumulative_payments: [0] },
    },
    current,
    {
      ...current,
      closing_date: '2026-09-14',
      spending_progress: { cumulative_payments: [12345] },
    },
  ])
  render(
    <QueryClientProvider client={client}>
      <AccountHoverMetadata account={account} />
    </QueryClientProvider>
  )
  expect(screen.getByText('Credit card')).toBeInTheDocument()
  expect(screen.getByText('Visa')).toBeInTheDocument()
  expect(screen.getByLabelText('Current statement payment: 53% paid')).toHaveTextContent(
    '53% of 12.3K HKD'
  )
  expect(loadStatements).not.toHaveBeenCalled()
  client.clear()
})
it('does not request statements for ordinary accounts', () => {
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      <AccountHoverMetadata account={{ ...account, type: 'asset', credit_card: null }} />
    </QueryClientProvider>
  )
  expect(screen.getByText('Asset')).toBeInTheDocument()
  expect(screen.queryByLabelText(/Current statement payment/)).not.toBeInTheDocument()
  expect(loadStatements).not.toHaveBeenCalled()
  client.clear()
})
it('does not substitute a future or another account statement', () => {
  expect(
    currentAccountStatement(account, [
      { ...current, closing_date: '2026-11-14' },
      { ...current, account_id: 'other' },
    ])
  ).toBeUndefined()
  expect(currentAccountStatement({ ...account, credit_card: null }, [current])).toBeUndefined()
})
it('reports failure without inventing a percentage', async () => {
  vi.mocked(loadStatements).mockRejectedValueOnce(new Error('offline'))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <AccountHoverMetadata account={account} />
    </QueryClientProvider>
  )
  await waitFor(() => expect(screen.getByText(/Could not load payment status/)).toBeInTheDocument())
  expect(screen.queryByLabelText(/Current statement payment/)).not.toBeInTheDocument()
  expect(loadStatements).toHaveBeenCalledWith(
    'card',
    expect.objectContaining({ signal: expect.any(AbortSignal) })
  )
  client.clear()
})
it.each([
  [7181.67, [0, 3000], '41.8%'],
  [7181.67, [0, 0], '0%'],
  [7181.67, [0, 8000], '111.4%'],
  [0, [0, 3000], '—'],
  [-100, [0, 3000], '—'],
  [7181.67, [], '41.8%'],
] as const)('shares the detail Payment metric for balance %s and payments %j', (balance, cumulative, label) => {
  const statement = {
    ...current,
    statement_balance: balance,
    settled_amount: 6099,
    cash_paid_amount: cumulative.at(-1) ?? 3000,
    cycle_start_date: '2026-09-14',
    due_date: '2026-11-08',
    new_charges: 3419,
    timeline_node_state: 'active',
    is_open: false,
    spending_progress: {
      as_of_date: '2026-10-15',
      period_day_count: 56,
      closing_day: 31,
      daily_spend: [3419, 0],
      cumulative_spend: [3419, 3419],
      daily_payments: [...cumulative],
      cumulative_payments: [...cumulative],
      daily_statement_balances: [balance, balance],
    },
  } as CreditCardStatementResponse
  const client = new QueryClient()
  client.setQueryData(accountStatementsQueryOptions(account.id).queryKey, [statement])
  render(
    <QueryClientProvider client={client}>
      <section aria-label="Sidebar preview">
        <AccountHoverMetadata account={account} loadData={false} />
      </section>
      <section aria-label="Statement detail">
        <StatementCycleProgress statement={statement} currency="HKD" />
      </section>
    </QueryClientProvider>
  )
  const sidebar = screen.getByRole('region', { name: 'Sidebar preview' })
  const detail = screen.getByRole('region', { name: 'Statement detail' })
  expect(sidebar).toHaveTextContent(`${label} of`)
  expect(within(detail).getByLabelText('Payment as percentage of statement amount')).toHaveTextContent(label)
  expect(loadStatements).not.toHaveBeenCalled()
  client.clear()
})
it.each([
  [12345, '-', '-12.3K HKD'],
  [2300000, '+', '+2.3M HKD'],
  [0, '', '0 HKD'],
])('formats %s compactly retaining direction and currency', (amount, sign, label) => {
  const { container } = render(<CompactMoney amount={Number(amount)} sign={String(sign)} currency="HKD" />)
  expect(container).toHaveTextContent(String(label))
})
