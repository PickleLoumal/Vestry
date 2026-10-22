import { fireEvent, render, screen, within, waitFor } from '@testing-library/react'
import type { TransactionResponse } from '@/components/transactions/types'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WeeklySummary } from './WeeklySummary'
import { DEFAULT_ICON_APPEARANCE, saveIconAppearance } from '@/components/icons/iconAppearance'

const mocks = vi.hoisted(() => ({
  query: {} as Record<string, unknown>,
  transactions: {} as Record<string, TransactionResponse[]>,
  listQuery: vi.fn(),
  pending: false,
  today: '2026-10-22',
  categories: [] as {
    id: string
    name: string
    full_path: string
    icon_key: string | null
    color: string | null
  }[],
}))
vi.mock('@/components/transactions/api', () => ({
  useTransactionsList: (params: { startDate: string }) => {
    mocks.listQuery(params)
    return {
      data: mocks.pending ? undefined : { transactions: Object.values(mocks.transactions).flat() },
      isPending: mocks.pending,
      isError: false,
    }
  },
  useDeleteTransaction: () => ({ mutateAsync: vi.fn() }),
}))
vi.mock('@/components/subscriptions/ledger', () => ({
  useSubscriptionYearChargeCounts: () => null,
}))
vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({ data: { items: mocks.categories } }),
}))
beforeEach(() => {
  mocks.pending = false
  mocks.today = '2026-10-22'
  mocks.categories = []
})
vi.mock('@/features/automations/insights', () => ({ useOverviewInsights: () => mocks.query }))
vi.mock('@/hooks/useLocalDateKey', () => ({ useLocalDateKey: () => mocks.today }))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
afterEach(() => {
  saveIconAppearance({ defaults: null, overrides: {} })
  vi.restoreAllMocks()
})

function feed(loading = false) {
  return {
    timezone: 'Asia/Hong_Kong',
    daily_transactions: {
      automation_id: '11111111-1111-4111-8111-111111111111',
      automation_status: 'active',
      items: Array.from({ length: 7 }, (_, index) => ({
        date: `2026-10-${21 - index}`,
        title: loading ? null : `Daily insight ${index}`,
        text: loading ? null : `Recorded activity for day ${index}.`,
        status: loading ? 'refreshing' : 'ready',
        stale: false,
        generated_at: loading ? null : '2026-10-21T12:00:00Z',
        run_id: null,
      })),
    },
  }
}

describe('WeeklySummary', () => {
  it('warms one weekly read and shows counts before opening while preserving signed amounts', () => {
    const transaction = (
      id: string,
      date: string,
      type: string,
      description: string,
      amount: number
    ): TransactionResponse => ({
      id,
      date,
      type,
      description,
      amount,
      currency: 'HKD',
      amount_base: amount,
      reporting_currency: 'HKD',
      source_account: 'Cash',
      destination_account: '',
    })
    mocks.transactions = {
      '2026-10-21': [
        transaction('breakfast', '2026-10-21', 'expense', 'Breakfast', 38),
        {
          ...transaction('wages', '2026-10-21', 'income', 'Wages', 100),
          original_amount: 12.34,
          original_currency: 'USD',
        },
      ],
      '2026-10-20': [transaction('bus', '2026-10-20', 'expense', 'Bus', 12)],
    }
    mocks.listQuery.mockClear()
    mocks.query = { data: feed(), retry: vi.fn() }
    const view = render(<WeeklySummary />)
    expect(mocks.listQuery).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: /Daily insight 0/ })).toHaveTextContent('2')
    expect(screen.getByRole('button', { name: /Daily insight 1/ })).toHaveTextContent('1')
    const prepared = view.container.querySelector('[data-transaction-id=breakfast]')
    expect(prepared).toBeInTheDocument()
    fireEvent.click(screen.getAllByRole('button')[0])
    expect(view.container.querySelector('[data-transaction-id=breakfast]')).toBe(prepared)
    expect(mocks.listQuery).toHaveBeenCalledWith({
      startDate: '2026-10-15',
      endDate: '2026-10-21',
      allPages: true,
      limit: 500,
      enabled: true,
    })
    const first = screen.getByRole('list', { name: 'Transactions for 2026-10-21' })
    expect(within(first).getAllByRole('listitem')).toHaveLength(2)
    expect(within(first).getByText('Breakfast')).toBeInTheDocument()
    expect(within(first).getByText('Wages')).toBeInTheDocument()
    expect(within(first).getByLabelText('−38.00 HKD').parentElement).toHaveClass('text-foreground')
    expect(within(first).getByLabelText('+100.00 HKD').parentElement).toHaveClass('text-foreground')
    const original = within(first).getByLabelText('Original amount in USD')
    expect(original.closest('[data-transaction-meta]')).not.toBeNull()
    expect(within(original).getByLabelText('+12.34 USD')).toBeInTheDocument()
    expect(within(first).queryByText('Bus')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Daily insight 1/ }))
    const second = screen.getByRole('list', { name: 'Transactions for 2026-10-20' })
    expect(within(second).getByText('Bus')).toBeInTheDocument()
    view.unmount()
  })
  it('compares update instants across UTC and offset timestamps', () => {
    const data = feed()
    data.daily_transactions.items[0].generated_at = '2026-10-21T23:30:00+08:00'
    data.daily_transactions.items[1].generated_at = '2026-10-21T18:00:00Z'
    mocks.query = { data, retry: vi.fn() }
    const view = render(<WeeklySummary />)
    const expected = new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      timeZone: 'Asia/Hong_Kong',
    }).format(new Date('2026-10-21T18:00:00Z'))
    expect(screen.getByText(`Updated ${expected}`)).toBeInTheDocument()
    view.unmount()
  })
  it('keeps seven independent rows collapsed until the user opens them', () => {
    mocks.query = { data: feed(), retry: vi.fn() }
    const view = render(<WeeklySummary />)
    expect(screen.getByRole('heading', { name: 'Weekly summary' })).toBeInTheDocument()
    const rows = screen.getAllByRole('button')
    expect(rows).toHaveLength(7)
    expect(rows.every((row) => row.getAttribute('aria-expanded') === 'false')).toBe(true)
    fireEvent.click(rows[0])
    expect(rows[0]).toHaveAttribute('aria-expanded', 'true')
    expect(rows[1]).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(rows[1])
    expect(rows[0]).toHaveAttribute('aria-expanded', 'true')
    expect(rows[1]).toHaveAttribute('aria-expanded', 'true')
    fireEvent.click(rows[0])
    expect(rows[0]).toHaveAttribute('aria-expanded', 'false')
    view.unmount()
  })
  it('uses shimmer for pending titles and bodies without loading prose', () => {
    mocks.query = { data: feed(true), retry: vi.fn() }
    const view = render(<WeeklySummary />)
    expect(screen.queryByText(/Preparing/)).not.toBeInTheDocument()
    expect(screen.getAllByRole('button')).toHaveLength(7)
    expect(view.container.querySelectorAll('[data-skeleton="shimmer"]')).toHaveLength(21)
    fireEvent.click(screen.getAllByRole('button')[0])
    expect(screen.queryByText(/Preparing/)).not.toBeInTheDocument()
    view.unmount()
  })
})

function activity(index: number): TransactionResponse {
  return {
    id: `tx-${index}`,
    date: '2026-10-21',
    type: 'expense',
    description: `Activity ${index}`,
    amount: 38,
    currency: 'HKD',
    amount_base: 38,
    reporting_currency: 'HKD',
    source_account: 'Cash',
    destination_account: '',
  }
}

it('windows 500 transactions, retains mounted rows on reopen and reaches the last transaction', async () => {
  mocks.query = { data: feed(), retry: vi.fn() }
  mocks.transactions = { '2026-10-21': Array.from({ length: 500 }, (_, i) => activity(i)) }
  mocks.listQuery.mockClear()
  const view = render(
    <div data-overview-scroll style={{ overflowY: 'auto', height: 352 }}>
      <WeeklySummary />
    </div>
  )
  const viewport = view.container.querySelector<HTMLElement>('[data-overview-scroll]')!
  vi.spyOn(viewport, 'getBoundingClientRect').mockImplementation(() => ({
    top: 0,
    bottom: 352,
    left: 0,
    right: 1000,
    width: 1000,
    height: 352,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  }))
  const header = view.container.querySelector<HTMLButtonElement>(
    '[aria-controls="daily-summary-2026-10-21"]'
  )!
  fireEvent.click(header)
  expect(screen.getAllByRole('listitem')).toHaveLength(3)
  fireEvent.click(screen.getByRole('button', { name: 'Show 497 more' }))
  const list = screen.getByRole('list', { name: 'Transactions for 2026-10-21' })
  const first = list.querySelector('li')
  expect(list.querySelectorAll('li').length).toBeLessThanOrEqual(14)
  expect(first).toHaveAttribute('aria-setsize', '500')
  const reads = mocks.listQuery.mock.calls.length
  fireEvent.click(header)
  expect(document.getElementById('daily-summary-2026-10-21')).toHaveAttribute('aria-hidden', 'true')
  fireEvent.click(header)
  expect(list.querySelector('li')).toBe(first)
  expect(mocks.listQuery.mock.calls.length).toBe(reads)
  vi.spyOn(list, 'getBoundingClientRect').mockImplementation(() => ({
    top: -viewport.scrollTop,
    bottom: 500 * 44 - viewport.scrollTop,
    left: 0,
    right: 1000,
    width: 1000,
    height: 500 * 44,
    x: 0,
    y: -viewport.scrollTop,
    toJSON: () => ({}),
  }))
  expect(list.parentElement).not.toHaveStyle({ overflowY: 'auto' })
  fireEvent.scroll(viewport, { target: { scrollTop: 492 * 44 } })
  await waitFor(() => expect(within(list).getByText('Activity 499')).toBeInTheDocument())
  fireEvent.click(header)
  fireEvent.click(header)
  expect(viewport.scrollTop).toBe(492 * 44)
  expect(within(list).getByText('Activity 499')).toBeInTheDocument()
})

it('shows transaction rows without inline selection controls or a selection toolbar', () => {
  mocks.query = { data: feed(), retry: vi.fn() }
  mocks.transactions = { '2026-10-21': [activity(0), activity(1)] }
  render(<WeeklySummary />)
  fireEvent.click(screen.getByRole('button', { name: /Daily insight 0/ }))
  expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  expect(screen.queryByText(/selected/)).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('Activity 0'))
  expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  expect(screen.queryByText(/selected/)).not.toBeInTheDocument()
})

it('does not remeasure or rerender the retained list when toggling a populated day', () => {
  mocks.query = { data: feed(), retry: vi.fn() }
  mocks.transactions = {
    '2026-10-21': Array.from({ length: 20 }, (_, i) => ({
      ...activity(i),
      source_account_id: 'cash',
      category_name: 'Food',
      category_icon_key: 'vestry:food',
      tags: ['Daily Expenses'],
    })),
  }
  const view = render(<WeeklySummary />)
  const header = view.container.querySelector<HTMLButtonElement>(
    '[aria-controls="daily-summary-2026-10-21"]'
  )!
  fireEvent.click(header)
  const initialReads = mocks.listQuery.mock.calls.length
  const rects = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect')
  const measures = rects.mock.calls.length
  for (let i = 0; i < 10; i++) {
    fireEvent.click(header)
    fireEvent.click(header)
  }
  expect(rects.mock.calls.length).toBe(measures)
  expect(mocks.listQuery.mock.calls.length).toBe(initialReads)
})

it('clips the real list height with a fade instead of deleting the remaining rows', async () => {
  mocks.query = { data: feed(), retry: vi.fn() }
  mocks.transactions = { '2026-10-21': Array.from({ length: 5 }, (_, i) => activity(i)) }
  render(<WeeklySummary />)
  fireEvent.click(screen.getByRole('button', { name: /Daily insight 0/ }))
  const list = screen.getByRole('list', { name: 'Transactions for 2026-10-21' })
  expect(list.querySelectorAll('li')).toHaveLength(5)
  expect(list.closest('[data-height-reveal]')).toHaveStyle({ height: '132px' })
  expect(within(list).getAllByRole('listitem')).toHaveLength(3)
  fireEvent.click(screen.getByRole('button', { name: 'Show 2 more' }))
  await waitFor(() => expect(list.closest('[data-height-reveal]')).toHaveStyle({ height: 'auto' }))
  expect(within(list).getAllByRole('listitem')).toHaveLength(5)
  fireEvent.click(screen.getByRole('button', { name: 'See less' }))
  expect(list.querySelectorAll('li')).toHaveLength(5)
  await waitFor(() => expect(list.closest('[data-height-reveal]')).toHaveStyle({ height: '132px' }))
})

it('warms a newly loaded week while collapsed and uses the current category color', () => {
  saveIconAppearance({
    defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'monochrome' },
    overrides: {},
  })
  mocks.query = { data: feed(), retry: vi.fn() }
  mocks.pending = true
  mocks.transactions = {
    '2026-10-21': [
      {
        ...activity(0),
        category_id: 'food',
        category_name: 'Food',
        category_icon_key: 'vestry:food',
      },
    ],
  }
  mocks.categories = [
    { id: 'food', name: 'Food', full_path: 'Food', icon_key: null, color: '#112233' },
  ]
  const view = render(<WeeklySummary />)
  expect(screen.getAllByLabelText('Loading transaction count')).toHaveLength(7)
  mocks.pending = false
  view.rerender(<WeeklySummary />)
  const header = screen.getByRole('button', { name: /Daily insight 0/ })
  expect(header).toHaveAttribute('aria-expanded', 'false')
  expect(header).toHaveTextContent('1')
  const row = view.container.querySelector('[data-transaction-id]')!
  const mark = row.querySelector('[data-transaction-category-mark]')!
  expect(mark.querySelector('svg')).toHaveStyle({ color: '#112233' })
  fireEvent.click(header)
  expect(view.container.querySelector('[data-transaction-id]')).toBe(row)
  expect(screen.getByRole('list', { name: 'Transactions for 2026-10-21' })).toBeInTheDocument()
})

it('defaults only the profile-local current day open and preserves manual collapse on refresh', () => {
  mocks.today = '2026-10-21'
  mocks.query = { data: feed(), retry: vi.fn() }
  mocks.transactions = {}
  const view = render(<WeeklySummary />)
  const today = screen.getByRole('button', { name: /Daily insight 0/ })
  expect(today).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('button', { name: /Daily insight 1/ })).toHaveAttribute(
    'aria-expanded',
    'false'
  )
  fireEvent.click(today)
  view.rerender(<WeeklySummary />)
  expect(today).toHaveAttribute('aria-expanded', 'false')
})
