import type { AccountOption, MarketQuote } from '@/shared/api/generated/model'
import { fireEvent, render as renderView, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SubscriptionsTable } from './SubscriptionsTable'
import { buildSubscriptionFixture } from './testFixtures'

function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderView(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  })
}

const FX_RATES: MarketQuote[] = [
  { symbol: 'USDHKD', label: 'USD/HKD', price: 7.8, change_percent: 0, trend: 'flat' },
]

const ACCOUNT: AccountOption = {
  id: 'acct_card',
  name: 'Corporate card',
  type: 'expense',
  currency_code: 'HKD',
  current_balance: 0,
  card_network: 'visa',
  card_last4: '4242',
}

const SUBSCRIPTION = buildSubscriptionFixture({
  id: 'sub_figma',
  name: 'Figma',
  amount: 20,
  currency: 'USD',
  next_due_date: '2026-07-20',
  as_of: '2026-07-13',
  account_id: ACCOUNT.id,
})

describe('SubscriptionsTable', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('uses the overview money and account presentation and opens editing from the row', () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-07-13T12:00:00Z'))
    const onEdit = vi.fn()

    render(
      <SubscriptionsTable
        subscriptions={[SUBSCRIPTION]}
        accountsById={new Map([[ACCOUNT.id, ACCOUNT]])}
        baseCurrency="HKD"
        fxRates={FX_RATES}
        onEdit={onEdit}
      />
    )

    expect(screen.queryByRole('columnheader', { name: 'Actions' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('20 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('156 HKD')).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Subscriptions table' })).toHaveClass(
      'vestry-holdings-table'
    )
    expect(screen.getByText('Monthly')).toHaveClass('vestry-holdings-account')
    expect(screen.getByLabelText('20 USD').parentElement).toHaveClass(
      'vestry-holdings-account',
      'order-2'
    )
    expect(screen.getByText('Corporate card')).toBeInTheDocument()
    expect(screen.getByText('•••• 4242')).toBeInTheDocument()
    expect(screen.getByText('in 7 d')).toBeInTheDocument()
    expect(screen.queryByText(/Jul 20/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Automatic posting enabled')).toBeInTheDocument()
    expect(screen.queryByText('auto-post')).not.toBeInTheDocument()

    fireEvent.click(screen.getByText('Figma'))
    expect(onEdit).toHaveBeenCalledWith(SUBSCRIPTION)
  })

  it('keeps different frequencies in one table and uses offline FX and preserves paused states', () => {
    const onEdit = vi.fn()
    const yearly = buildSubscriptionFixture({
      id: 'yearly',
      name: 'Yearly plan',
      active: false,
      schedule: { ...SUBSCRIPTION.schedule, frequency: 'yearly' },
    })
    const { rerender } = render(
      <SubscriptionsTable
        subscriptions={[SUBSCRIPTION, yearly]}
        accountsById={new Map()}
        baseCurrency="HKD"
        onEdit={onEdit}
      />
    )
    expect(screen.getAllByRole('table')).toHaveLength(1)
    expect(screen.getAllByRole('row')).toHaveLength(3)
    expect(screen.getByText('Yearly')).toBeInTheDocument()
    expect(screen.getByLabelText('Paused')).toBeInTheDocument()
    expect(screen.queryByText('Paused')).not.toBeInTheDocument()
    expect(screen.queryByText('FX pending')).not.toBeInTheDocument()
    expect(screen.getByLabelText('156.82 HKD')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Monthly|Yearly$/ })).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Yearly').closest('tr')!)
    expect(onEdit).toHaveBeenCalledWith(yearly)
    rerender(
      <SubscriptionsTable
        subscriptions={[SUBSCRIPTION, yearly]}
        accountsById={new Map()}
        baseCurrency="HKD"
        fxRates={FX_RATES}
        onEdit={onEdit}
      />
    )
    expect(screen.getByLabelText('156 HKD')).toBeInTheDocument()
    expect(screen.queryByLabelText('156.82 HKD')).not.toBeInTheDocument()
  })
})
