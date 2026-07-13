import type { AccountOption, MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SubscriptionsTable } from './SubscriptionsTable'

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

const SUBSCRIPTION: SubscriptionResponse = {
  id: 'sub_figma',
  name: 'Figma',
  amount: 20,
  currency: 'USD',
  frequency: 'monthly',
  billing_anchor_date: '2026-07-20',
  next_due_date: '2026-07-20',
  created_at: '2026-07-01T00:00:00Z',
  paid_occurrence_dates: [],
  category_id: null,
  account_id: ACCOUNT.id,
  tags: [],
  auto_post: true,
  active: true,
}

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
        label="Monthly"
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
    expect(screen.getByText('Corporate card')).toBeInTheDocument()
    expect(screen.getByText('•••• 4242')).toBeInTheDocument()
    expect(screen.getByText('in 7 d')).toBeInTheDocument()
    expect(screen.queryByText(/Jul 20/)).not.toBeInTheDocument()

    fireEvent.click(screen.getByText('Figma'))
    expect(onEdit).toHaveBeenCalledWith(SUBSCRIPTION)
  })
})
