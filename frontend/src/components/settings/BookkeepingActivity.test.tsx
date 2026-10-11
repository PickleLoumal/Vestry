import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { BookkeepingActivity } from './BookkeepingActivity'

const api = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api', () => ({ customFetch: api }))
vi.mock('@/components/transactions/api', () => ({ transactionKeys: { all: ['transactions'] } }))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))

function renderCalendar() {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <BookkeepingActivity />
    </QueryClientProvider>
  )
}

const data = {
  start_date: '2026-10-01',
  end_date: '2026-10-03',
  timezone: 'Asia/Hong_Kong',
  days: [
    { date: '2026-10-01', count: 0 },
    { date: '2026-10-02', count: 1 },
    { date: '2026-10-03', count: 15 },
  ],
}

describe('BookkeepingActivity', () => {
  beforeEach(() => {
    api.mockReset()
    vi.stubGlobal('CSS', { supports: () => true })
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  })
  afterEach(() => vi.unstubAllGlobals())
  it('renders source-derived cells with exact daily booking counts', async () => {
    api.mockResolvedValue(data)
    renderCalendar()
    await waitFor(() =>
      expect(screen.getByLabelText('1 transaction · Oct 2, 2026')).toBeInTheDocument()
    )
    expect(screen.getByLabelText('15 transactions · Oct 3, 2026')).toBeInTheDocument()
    expect(api).toHaveBeenCalledWith('/transactions/activity')
  })
  it('shows zero activity without inventing entries', async () => {
    api.mockResolvedValue({ ...data, days: data.days.map((day) => ({ ...day, count: 0 })) })
    renderCalendar()
    expect(await screen.findByLabelText('0 transactions · Oct 3, 2026')).toBeVisible()
  })
  it('opens the calendar tooltip with the current theme and exact count', async () => {
    api.mockResolvedValue(data)
    renderCalendar()
    const day = await screen.findByLabelText('15 transactions · Oct 3, 2026')
    await userEvent.hover(day)
    const tooltip = await screen.findByRole('tooltip')
    expect(tooltip).toHaveTextContent('15 transactions · Oct 3, 2026')
    await userEvent.unhover(day)
    await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument())
  })
  it('exposes exact counts to keyboard focus and closes on blur', async () => {
    api.mockResolvedValue(data)
    renderCalendar()
    const day = await screen.findByLabelText('15 transactions · Oct 3, 2026')
    day.focus()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('15 transactions · Oct 3, 2026')
    day.blur()
    await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument())
  })
  it('switches between weekly totals and cumulative counts without another API read', async () => {
    api.mockResolvedValue({
      ...data,
      start_date: '2026-09-27',
      end_date: '2026-10-05',
      days: [...data.days, { date: '2026-10-05', count: 4 }],
    })
    renderCalendar()
    await screen.findByLabelText('4 transactions · Oct 5, 2026')
    await userEvent.click(screen.getByRole('button', { name: 'Weekly' }))
    expect(screen.getByRole('button', { name: 'Weekly' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText('4 transactions · Week of Oct 4, 2026')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Cumulative' }))
    const column = screen.getByLabelText('20 transactions · Through week of Oct 4, 2026')
    await userEvent.hover(column)
    expect(await screen.findByRole('tooltip')).toHaveTextContent('20 transactions')
    expect(api).toHaveBeenCalledTimes(1)
  })
  it('keeps a failed read distinct from zero activity and retries', async () => {
    api.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(data)
    renderCalendar()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load bookkeeping activity'
    )
    expect(screen.queryByRole('img', { name: 'Bookkeeping activity' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() =>
      expect(screen.getByLabelText('15 transactions · Oct 3, 2026')).toBeVisible()
    )
  })
})
