import type { SubscriptionResponse } from '@/shared/api/generated/model'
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
    next_billing_date: '2026-05-24',
    category_id: null,
    account_id: 'acct_1',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}

describe('SubscriptionCalendarView', () => {
  it('shows charges on a monthly calendar and opens edit from the selected day', () => {
    const onEdit = vi.fn()

    render(
      <SubscriptionCalendarView
        today={new Date('2026-05-24T00:00:00')}
        baseCurrency="HKD"
        onEdit={onEdit}
        subscriptions={[
          buildSubscription(),
          buildSubscription({
            id: 'sub_2',
            name: 'iCloud',
            amount: 78,
            frequency: 'weekly',
            next_billing_date: '2026-05-03',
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
    expect(screen.queryByText('Paused service')).not.toBeInTheDocument()

    fireEvent.click(screen.getAllByRole('button', { name: 'Edit' })[0])

    expect(onEdit).toHaveBeenCalledWith(expect.objectContaining({ name: 'Netflix' }))
  })
})
