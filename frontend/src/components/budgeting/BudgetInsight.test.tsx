import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { BudgetInsight } from './BudgetInsight'

const mocks = vi.hoisted(() => ({
  fetch: vi.fn(),
  me: { authenticated: true, id: 'owner-a' },
  today: '2026-10-21',
}))
vi.mock('@/shared/api/fetcher', () => ({ customFetch: mocks.fetch }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: mocks.me }) }))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/hooks/useLocalDateKey', () => ({ useLocalDateKey: () => mocks.today }))

const plan = {
  ledger_id: 'ledger-a',
  month: '2026-10',
  timezone: 'Asia/Hong_Kong',
  currency: 'HKD',
  as_of_date: '2026-10-21',
  source_revision: 'revision-a',
} as BudgetPlanResponse

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <BudgetInsight plan={plan} />
    </QueryClientProvider>
  )
  return { client, ...view }
}

function response(item: Record<string, unknown>) {
  const feed = {
    automation_id: '11111111-1111-4111-8111-111111111111',
    automation_status: 'active',
    items: [
      {
        date: mocks.today,
        title: null,
        text: null,
        generated_at: null,
        run_id: null,
        status: 'ready',
        stale: false,
        ...item,
      },
    ],
  }
  return { timezone: 'Asia/Hong_Kong', budget: feed, daily_transactions: { ...feed, items: [] } }
}

beforeEach(() => {
  mocks.fetch.mockReset()
  mocks.me = { authenticated: true, id: 'owner-a' }
  mocks.today = '2026-10-21'
})

afterEach(() => vi.restoreAllMocks())

describe('BudgetInsight', () => {
  it('keeps the previous insight visible on failure and explicitly retries', async () => {
    mocks.fetch
      .mockResolvedValueOnce(
        response({
          status: 'failed',
          title: 'Room for bills',
          text: 'Keep room for upcoming bills.',
          stale: true,
          generated_at: '2026-10-20T12:00:00Z',
        })
      )
      .mockResolvedValueOnce({})
      .mockResolvedValueOnce(
        response({
          status: 'ready',
          title: 'Watch dining',
          text: 'Dining needs attention.',
          stale: false,
          generated_at: '2026-10-21T12:00:00Z',
        })
      )
    const { unmount } = setup()
    expect(await screen.findByText('Keep room for upcoming bills.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Room for bills' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Expand budget insight' })).not.toBeInTheDocument()
    expect(screen.getByText(/Previous insight/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('Dining needs attention.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Watch dining' })).toBeInTheDocument()
    expect(mocks.fetch.mock.calls[1][0]).toMatch(/automations\/.+\/run-now/)
    expect(screen.queryByText(/Previous insight/)).not.toBeInTheDocument()
    unmount()
  })

  it('expands overflowing text locally without another generation request', async () => {
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(210)
    mocks.fetch.mockResolvedValue(
      response({
        status: 'ready',
        title: 'Watch housing',
        text: 'Long insight about housing commitments and discretionary spending.',
        generated_at: '2026-10-21T12:00:00Z',
      })
    )
    const { unmount } = setup()
    const expand = await screen.findByRole('button', { name: 'Expand budget insight' })
    expect(expand).toHaveAttribute('aria-expanded', 'false')
    const icons = expand.querySelectorAll('[data-vestry-icon]')
    expect([...icons].map((icon) => icon.getAttribute('data-vestry-icon'))).toEqual([
      'ui_expand_diagonal',
      'ui_collapse_diagonal',
    ])
    expect(expand.querySelector('.t-icon-swap')).toHaveAttribute('data-state', 'a')
    expand.focus()
    fireEvent.click(expand)
    expect(screen.getByRole('button', { name: 'Collapse budget insight' })).toBe(expand)
    expect(expand).toHaveFocus()
    expect(expand.querySelector('.t-icon-swap')).toHaveAttribute('data-state', 'b')
    expect(screen.getByRole('button', { name: 'Collapse budget insight' })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
    fireEvent.click(screen.getByRole('button', { name: 'Collapse budget insight' }))
    expect(screen.getByRole('button', { name: 'Expand budget insight' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
    expect(mocks.fetch).toHaveBeenCalledTimes(1)
    unmount()
  })

  it('does not reuse another owner or another local day from the query cache', async () => {
    mocks.fetch.mockResolvedValue(response({ status: 'ready', text: 'Today’s insight.' }))
    const { rerender, client, unmount } = setup()
    await screen.findByText('Today’s insight.')
    mocks.me = { authenticated: true, id: 'owner-b' }
    rerender(
      <QueryClientProvider client={client}>
        <BudgetInsight plan={plan} />
      </QueryClientProvider>
    )
    await waitFor(() => expect(mocks.fetch).toHaveBeenCalledTimes(2))
    mocks.today = '2026-10-22'
    rerender(
      <QueryClientProvider client={client}>
        <BudgetInsight plan={{ ...plan, as_of_date: mocks.today }} />
      </QueryClientProvider>
    )
    await waitFor(() => expect(mocks.fetch).toHaveBeenCalledTimes(3))
    expect(mocks.fetch.mock.calls[0][1].method).toBe('GET')
    unmount()
  })
})
