import type {
  AccountOption,
  MarketQuote,
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { SubscriptionCalendar } from './SubscriptionCalendar'
import { SubscriptionCalendarView } from './SubscriptionCalendarView'
import { useSubscriptionOccurrences } from './api'

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  useSubscriptionOccurrences: vi.fn(),
}))

function buildSubscription(overrides: Partial<SubscriptionResponse> = {}): SubscriptionResponse {
  const schedule = {
    revision_id: 'revision_1',
    frequency: 'monthly' as const,
    subscription_date: '2026-05-24',
    effective_from: '2026-05-24',
    effective_until: null,
    timezone: 'Asia/Hong_Kong',
  }
  return {
    id: 'sub_1',
    name: 'Netflix',
    amount: 128,
    currency: 'HKD',
    schedule,
    schedule_revisions: [schedule],
    next_due_date: '2026-05-24',
    next_due_occurrence_key: 'subscription:sub_1:revision_1:2026-05-24',
    outstanding_occurrence_keys: [],
    posted_occurrence_keys: [],
    occurrence_bindings: [],
    pause_intervals: [],
    as_of: '2026-05-24',
    version: 1,
    created_at: '2026-05-01T00:00:00Z',
    updated_at: '2026-05-01T00:00:00Z',
    category_id: null,
    account_id: 'acct_1',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}

function buildOccurrence(
  subscription: SubscriptionResponse,
  overrides: Partial<SubscriptionOccurrenceResponse> = {}
): SubscriptionOccurrenceResponse {
  const dueDate = overrides.due_date ?? '2026-05-24'
  return {
    subscription_id: subscription.id,
    subscription_name: subscription.name,
    occurrence_key: `subscription:${subscription.id}:${subscription.schedule.revision_id}:${dueDate}`,
    schedule_revision_id: subscription.schedule.revision_id,
    due_date: dueDate,
    amount: subscription.amount,
    currency: subscription.currency,
    account_id: subscription.account_id,
    category_id: subscription.category_id ?? null,
    tags: subscription.tags,
    ...overrides,
  }
}

function setOccurrences(items: SubscriptionOccurrenceResponse[]) {
  vi.mocked(useSubscriptionOccurrences).mockReturnValue({
    data: items,
  } as ReturnType<typeof useSubscriptionOccurrences>)
}

describe('SubscriptionCalendarView', () => {
  it('preserves icon nodes through selection and refreshed occurrence maps so fan transitions can run', () => {
    const day = new Date(2026, 4, 24)
    const subscriptions = [buildSubscription(), buildSubscription({ id: 'sub_2', name: 'iCloud' })]
    const view = (selected?: Date) => (
      <SubscriptionCalendar
        month={new Date(2026, 4, 1)}
        today={day}
        selected={selected}
        onMonthChange={vi.fn()}
        onSelect={vi.fn()}
        subscriptionsByDate={new Map([['2026-05-24', subscriptions]])}
      />
    )
    const { container, rerender } = render(view())
    const icons = container.querySelector('[data-calendar-icons="2"]')
    const firstIcon = icons?.firstElementChild
    expect(firstIcon).not.toBeNull()
    rerender(view(day))
    expect(container.querySelector('[data-calendar-icons="2"]')).toBe(icons)
    expect(icons?.firstElementChild).toBe(firstIcon)
    expect(icons?.closest('button')).toHaveAttribute('data-selected-single', 'true')
    rerender(view())
    expect(container.querySelector('[data-calendar-icons="2"]')).toBe(icons)
    expect(icons?.closest('button')).not.toHaveAttribute('data-selected-single')
  })

  beforeEach(() => setOccurrences([]))

  it('distinguishes failed date loading from an empty billing day', () => {
    vi.mocked(useSubscriptionOccurrences).mockReturnValue({
      data: undefined,
      isError: true,
    } as ReturnType<typeof useSubscriptionOccurrences>)
    render(
      <SubscriptionCalendarView
        today={new Date('2026-05-24T00:00:00')}
        baseCurrency="HKD"
        onEdit={vi.fn()}
        subscriptions={[buildSubscription()]}
      />
    )
    expect(screen.getByRole('alert')).toHaveTextContent('Unable to load billing dates')
    expect(screen.queryByText('No bills on this date')).not.toBeInTheDocument()
  })

  it('renders only canonical occurrence facts and opens the matching subscription', () => {
    const netflix = buildSubscription()
    const icloud = buildSubscription({
      id: 'sub_2',
      name: 'iCloud',
      amount: 78,
      auto_post: false,
    })
    const paused = buildSubscription({ id: 'sub_paused', name: 'Paused service', active: false })
    setOccurrences([buildOccurrence(netflix, { amount: 99 }), buildOccurrence(icloud)])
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
        subscriptions={[netflix, icloud, paused]}
      />
    )

    expect(screen.getByRole('button', { name: /24 May, 2 charges/ })).toBeInTheDocument()
    const day = screen.getByRole('button', { name: /24 May, 2 charges/ })
    expect(day).toHaveAttribute('data-day-tile')
    expect(day.querySelector('[data-day-marker]')).toBeNull()
    expect(screen.getByRole('button', { name: 'Edit Netflix subscription' })).toHaveTextContent(
      '24th, May'
    )
    expect(screen.queryByText('Paid')).not.toBeInTheDocument()
    expect(screen.queryByText('Pending')).not.toBeInTheDocument()
    expect(screen.queryByText('Auto-post')).not.toBeInTheDocument()
    expect(screen.queryByText('Manual')).not.toBeInTheDocument()
    expect(screen.queryByText('Paused service')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Edit Netflix subscription' }))
    expect(onEdit).toHaveBeenCalledWith(netflix)
    expect(screen.getByLabelText('99 HKD')).toBeInTheDocument()
    expect(screen.queryByLabelText('128 HKD')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /25 May, no charges/ }))
    expect(screen.getByRole('button', { name: /25 May, no charges, selected/ })).toHaveAttribute(
      'data-selected-single',
      'true'
    )
    expect(
      screen.queryByRole('button', { name: 'Edit Netflix subscription' })
    ).not.toBeInTheDocument()
    expect(screen.getByText('No bills on this date')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /24 May, 2 charges/ }))
    expect(screen.getByRole('button', { name: 'Edit Netflix subscription' })).toBeInTheDocument()
  })

  it('converts occurrence totals while preserving each subscription currency', () => {
    const codex = buildSubscription({ id: 'sub_codex', name: 'Codex', amount: 20, currency: 'USD' })
    const google = buildSubscription({
      id: 'sub_google',
      name: 'Google One',
      amount: 19.99,
      currency: 'USD',
    })
    setOccurrences([buildOccurrence(codex), buildOccurrence(google)])
    const fxRates: MarketQuote[] = [
      { symbol: 'HKD=X', label: 'USD/HKD', price: 7.8, change_percent: 0, trend: 'flat' },
    ]

    render(
      <SubscriptionCalendarView
        today={new Date('2026-05-24T00:00:00')}
        baseCurrency="HKD"
        fxRates={fxRates}
        onEdit={vi.fn()}
        subscriptions={[codex, google]}
      />
    )

    expect(screen.queryByText('Selected total')).not.toBeInTheDocument()
    expect(screen.queryByText('Charges')).not.toBeInTheDocument()
    expect(screen.getByLabelText('20 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('156 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('19.99 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('155.92 HKD')).toBeInTheDocument()
  })
})
