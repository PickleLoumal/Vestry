import type { AccountOption, MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { SubscriptionCalendarView } from './SubscriptionCalendarView'

function buildSubscription(overrides: Partial<SubscriptionResponse> = {}): SubscriptionResponse {
  return {
    id: 'sub_1',
    name: 'Netflix',
    amount: 128,
    currency: 'HKD',
    frequency: 'monthly',
    billing_anchor_date: '2026-05-24',
    next_due_date: '2026-05-24',
    created_at: '2026-05-01T00:00:00Z',
    paid_occurrence_dates: [],
    category_id: null,
    account_id: 'acct_1',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}

describe('SubscriptionCalendarView', () => {
  it('shows charges on a monthly calendar and opens editing from the selected day', () => {
    const onEdit = vi.fn()
    const account: AccountOption = {
      id: 'acct_1',
      name: 'Daily card',
      type: 'expense',
      currency_code: 'HKD',
      current_balance: 0,
      card_network: 'mastercard',
      card_last4: '8899',
    }

    render(
      <SubscriptionCalendarView
        today={new Date('2026-05-24T00:00:00')}
        baseCurrency="HKD"
        accountsById={new Map([[account.id, account]])}
        onEdit={onEdit}
        subscriptions={[
          buildSubscription(),
          buildSubscription({
            id: 'sub_2',
            name: 'iCloud',
            amount: 78,
            frequency: 'weekly',
            billing_anchor_date: '2026-05-03',
            next_due_date: '2026-05-24',
            auto_post: false,
          }),
          buildSubscription({
            id: 'sub_paused',
            name: 'Paused service',
            active: false,
          }),
        ]}
      />
    )

    expect(screen.getByText('Billing calendar')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /24 May, 2 charges/ })).toBeInTheDocument()
    expect(screen.getByText('Netflix')).toBeInTheDocument()
    expect(screen.getByText('iCloud')).toBeInTheDocument()
    expect(screen.getAllByText('Daily card').length).toBeGreaterThan(0)
    expect(screen.getAllByText('•••• 8899').length).toBeGreaterThan(0)
    expect(screen.queryByText('Paused service')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Edit Netflix subscription' }))

    expect(onEdit).toHaveBeenCalledWith(expect.objectContaining({ name: 'Netflix' }))
  })

  it('converts selected-day totals to the reporting currency while preserving row currencies', () => {
    const fxRates: MarketQuote[] = [
      { symbol: 'HKD=X', label: 'USD/HKD', price: 7.8, change_percent: 0, trend: 'flat' },
    ]

    render(
      <SubscriptionCalendarView
        today={new Date('2026-06-03T00:00:00')}
        baseCurrency="HKD"
        fxRates={fxRates}
        onEdit={vi.fn()}
        subscriptions={[
          buildSubscription({
            id: 'sub_codex',
            name: 'Codex',
            amount: 20,
            currency: 'USD',
            billing_anchor_date: '2026-05-03',
            next_due_date: '2026-06-03',
          }),
          buildSubscription({
            id: 'sub_google',
            name: 'Google One',
            amount: 19.99,
            currency: 'USD',
            billing_anchor_date: '2026-05-03',
            next_due_date: '2026-06-03',
          }),
        ]}
      />
    )

    expect(screen.getAllByLabelText('311.92 HKD').length).toBeGreaterThan(0)
    expect(
      screen.queryByText('2 charges clearing HK$312 converted to HKD.')
    ).not.toBeInTheDocument()
    expect(screen.getByLabelText('20 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('156 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('19.99 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('155.92 HKD')).toBeInTheDocument()
  })

  it('projects calendar marks from the billing anchor instead of the computed next due date', () => {
    render(
      <SubscriptionCalendarView
        today={new Date('2026-06-01T00:00:00')}
        baseCurrency="HKD"
        onEdit={vi.fn()}
        subscriptions={[
          buildSubscription({
            id: 'sub_anchor',
            name: 'Anchor Service',
            billing_anchor_date: '2026-05-03',
            next_due_date: '2026-06-10',
          }),
        ]}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /3 Jun, 1 charge/ }))

    expect(screen.getByText('Anchor Service')).toBeInTheDocument()
  })

  it('uses a future anchor as recurrence phase for earlier visible months', () => {
    render(
      <SubscriptionCalendarView
        today={new Date('2026-05-27T00:00:00')}
        baseCurrency="HKD"
        onEdit={vi.fn()}
        subscriptions={[
          buildSubscription({
            id: 'sub_future_anchor',
            name: 'Future Anchor',
            billing_anchor_date: '2026-06-03',
            next_due_date: '2026-06-03',
            created_at: '2026-03-20T00:00:00Z',
          }),
        ]}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /3 May, 1 charge/ }))

    expect(screen.getByText('Future Anchor')).toBeInTheDocument()
  })

  it('renders occurrence status from matched paid dates', () => {
    render(
      <SubscriptionCalendarView
        today={new Date('2026-05-27T00:00:00')}
        baseCurrency="HKD"
        onEdit={vi.fn()}
        subscriptions={[
          buildSubscription({
            id: 'sub_paid',
            name: 'Paid Service',
            billing_anchor_date: '2026-06-08',
            next_due_date: '2026-06-08',
            created_at: '2026-03-20T00:00:00Z',
            paid_occurrence_dates: ['2026-05-08'],
          }),
          buildSubscription({
            id: 'sub_overdue',
            name: 'Overdue Service',
            billing_anchor_date: '2026-06-10',
            next_due_date: '2026-05-10',
            created_at: '2026-03-20T00:00:00Z',
          }),
        ]}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /8 May, 1 charge/ }))
    expect(screen.getByText('Paid')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /10 May, 1 charge/ }))
    expect(screen.getByText('Overdue')).toBeInTheDocument()
  })

  it('does not render anchor occurrences before the subscription was created', () => {
    render(
      <SubscriptionCalendarView
        today={new Date('2026-06-01T00:00:00')}
        baseCurrency="HKD"
        onEdit={vi.fn()}
        subscriptions={[
          buildSubscription({
            id: 'sub_new',
            name: 'New Service',
            billing_anchor_date: '2026-05-03',
            next_due_date: '2026-07-03',
            created_at: '2026-06-10T00:00:00Z',
          }),
        ]}
      />
    )

    expect(screen.queryByRole('button', { name: /3 Jun, 1 charge/ })).not.toBeInTheDocument()
  })

  it('renders a recently backdated anchor as due even when the plan was created later', () => {
    render(
      <SubscriptionCalendarView
        today={new Date('2026-07-06T00:00:00')}
        baseCurrency="HKD"
        onEdit={vi.fn()}
        subscriptions={[
          buildSubscription({
            id: 'sub_backdated',
            name: 'Backdated Service',
            billing_anchor_date: '2026-07-03',
            next_due_date: '2026-07-03',
            created_at: '2026-07-06T00:00:00Z',
          }),
        ]}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /3 Jul, 1 charge/ }))
    expect(screen.getByText('Backdated Service')).toBeInTheDocument()
    expect(screen.getByText('Overdue')).toBeInTheDocument()
  })
})
