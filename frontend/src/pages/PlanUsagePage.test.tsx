import {
  projectMonthlyUsage,
  shiftUsageMonth,
  usageMonthBounds,
} from '@/components/settings/planUsagePresentation'
import UsageNotificationDetails from '@/features/notifications/UsageNotificationDetails'
import type { Notification } from '@/shared/api/generated/model'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const customFetch = vi.hoisted(() => vi.fn())
const auth = vi.hoisted(() => ({ userId: 'owner' as string | null }))
const toastError = vi.hoisted(() => vi.fn())
vi.mock('sonner', () => ({ toast: { error: toastError } }))
vi.mock('@/components/settings/useAiReportingCurrency', () => ({
  useAiReportingCurrency: () => ({ currency: 'HKD', rate: 7.8 }),
}))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: auth.userId ? { id: auth.userId } : null }),
}))
vi.mock('@/shared/api', () => ({ customFetch }))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('recharts', () => ({
  Bar: ({ children }: { children: ReactNode }) => <>{children}</>,
  Cell: () => null,
  BarChart: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  ReferenceLine: () => null,
  Tooltip: () => null,
}))

import { PlanUsagePage } from './PlanUsagePage'

const totals = {
  requests: 1200,
  input_tokens: 1_500_000_000,
  cached_input_tokens: 0,
  output_tokens: 100_000_000,
  reasoning_tokens: 0,
  total_tokens: 1_600_000_000,
  cost_usd_ticks: 1_249_800_000_000,
  costed_requests: 1200,
  actual_cost_usd_ticks: 0,
  estimated_cost_usd_ticks: 1_249_800_000_000,
  missing_cost_requests: 0,
  shadow_credit_microcredits: 0,
  shadow_cost_usd_ticks: 0,
  glm_credit_microcredits: 0,
  voyage_credit_microcredits: 0,
  deepseek_credit_microcredits: 0,
}
const response = {
  monthly_token_limit: 2_000_000_000,
  timezone: 'Asia/Hong_Kong',
  available_months: ['2026-10', '2026-09'],
  start_date: '2026-10-01',
  end_date: '2026-10-11',
  totals,
  daily: [{ ...totals, date: '2026-10-11' }],
  models: [
    {
      ...totals,
      provider: 'deepseek',
      model: 'deepseek-v4',
      model_label: 'deepseek-v4-high',
      reasoning_effort: 'high',
    },
  ],
  recent: [],
  recent_total: 1200,
  page: 1,
  page_size: 25,
}

function showPage(content: ReactNode = <PlanUsagePage />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  )
  return render(content, { wrapper })
}

describe('PlanUsagePage', () => {
  beforeEach(() => {
    window.localStorage.clear()
    auth.userId = 'owner'
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-10-11T12:00:00Z'))
    customFetch.mockReset().mockResolvedValue(response)
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('loads the current local month and combines real usage with the highest plan', async () => {
    showPage()
    expect(await screen.findByText('deepseek-v4-high')).toBeInTheDocument()
    expect(customFetch).toHaveBeenCalledWith(
      '/ai/usage?start_date=2026-10-01&end_date=2026-10-11&page_size=25',
      {},
      expect.any(AbortSignal)
    )
    expect(screen.getByRole('heading', { name: 'Max' })).toBeInTheDocument()
    expect(screen.getByText('of 2B included tokens')).toBeInTheDocument()
    expect(screen.getByText('400M left · resets in 21 days')).toBeInTheDocument()
    expect(
      screen.getByText(
        "At this pace, you'll run out around Oct 13, 19 days before your tokens reset."
      )
    ).toBeInTheDocument()
    expect(screen.getByText('Oct 1 – Nov 1. Projections use your last 7 days.')).toBeInTheDocument()
    expect(screen.getByText('974')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View requests' })).toHaveAttribute(
      'href',
      '/settings/ai-usage?start_date=2026-10-01&end_date=2026-10-11'
    )
    expect(screen.getByRole('button', { name: 'Next month' })).toBeDisabled()
  })

  it('toggles on-demand usage locally without changing real usage', async () => {
    showPage()
    await screen.findByText('deepseek-v4-high')
    await userEvent.click(screen.getByRole('button', { name: 'Enable on-demand usage' }))
    expect(screen.getByRole('switch', { name: 'On-Demand Usage' })).toBeChecked()
    expect(screen.getByRole('button', { name: 'On-demand usage enabled' })).toBeDisabled()
    expect(screen.queryByText(/At this pace, you'll run out/)).not.toBeInTheDocument()
    expect(screen.getByText('of 2B included tokens')).toBeInTheDocument()
    expect(screen.getByText('400M left · resets in 21 days')).toBeInTheDocument()
    expect(screen.getByText('974')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('switch', { name: 'On-Demand Usage' }))
    expect(screen.getByRole('button', { name: 'Enable on-demand usage' })).toBeEnabled()
    expect(customFetch).toHaveBeenCalledTimes(1)
  })

  it('restores enabled and disabled on-demand usage after the page is reopened', async () => {
    const first = showPage()
    await screen.findByText('deepseek-v4-high')
    await userEvent.click(screen.getByRole('button', { name: 'Enable on-demand usage' }))
    first.unmount()

    const reopened = showPage()
    await screen.findByText('deepseek-v4-high')
    expect(screen.getByRole('switch', { name: 'On-Demand Usage' })).toBeChecked()
    expect(screen.getByRole('button', { name: 'On-demand usage enabled' })).toBeDisabled()
    expect(screen.queryByText(/At this pace, you'll run out/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('switch', { name: 'On-Demand Usage' }))
    reopened.unmount()

    showPage()
    await screen.findByText('deepseek-v4-high')
    expect(screen.getByRole('switch', { name: 'On-Demand Usage' })).not.toBeChecked()
    expect(screen.getByRole('button', { name: 'Enable on-demand usage' })).toBeEnabled()
  })

  it('keeps on-demand preferences isolated when the active account changes', async () => {
    const page = showPage()
    await screen.findByText('deepseek-v4-high')
    await userEvent.click(screen.getByRole('button', { name: 'Enable on-demand usage' }))
    auth.userId = 'other-owner'
    page.rerender(<PlanUsagePage />)
    expect(screen.getByRole('switch', { name: 'On-Demand Usage' })).not.toBeChecked()
    auth.userId = 'owner'
    page.rerender(<PlanUsagePage />)
    expect(screen.getByRole('switch', { name: 'On-Demand Usage' })).toBeChecked()
  })

  it('reports failed persistence and leaves on-demand usage disabled', async () => {
    showPage()
    await screen.findByText('deepseek-v4-high')
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage blocked')
    })
    await userEvent.click(screen.getByRole('button', { name: 'Enable on-demand usage' }))
    expect(screen.getByRole('switch', { name: 'On-Demand Usage' })).not.toBeChecked()
    expect(screen.getByRole('button', { name: 'Enable on-demand usage' })).toBeEnabled()
    expect(toastError).toHaveBeenCalledWith('Could not save plan preferences', {
      description: 'Allow local storage and try again.',
    })
  })

  it('opens the existing plan dialog from the usage actions', async () => {
    showPage()
    await screen.findByText('deepseek-v4-high')
    await userEvent.click(screen.getByRole('button', { name: 'See plans' }))
    expect(screen.getByRole('dialog', { name: 'All plans' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Starter' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Pro' })).toBeInTheDocument()
    expect(screen.getAllByRole('dialog')).toHaveLength(1)
  })

  it('edits, cancels and clears the preview spend limit without changing billing', async () => {
    const first = showPage()
    await screen.findByText('deepseek-v4-high')
    await userEvent.click(screen.getByRole('button', { name: 'Edit spend limit' }))
    await userEvent.type(screen.getByRole('spinbutton', { name: 'Monthly limit' }), '50')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(screen.getByText('50')).toBeInTheDocument()
    first.unmount()
    showPage()
    await screen.findByText('deepseek-v4-high')
    expect(screen.getByText('50')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Edit spend limit' }))
    await userEvent.clear(screen.getByRole('spinbutton', { name: 'Monthly limit' }))
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByText('50')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Edit spend limit' }))
    expect(screen.getByRole('spinbutton', { name: 'Monthly limit' })).toHaveValue(50)
    await userEvent.clear(screen.getByRole('spinbutton', { name: 'Monthly limit' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(screen.getByText('No Limit')).toBeInTheDocument()
    expect(customFetch).toHaveBeenCalledTimes(2)
  })

  it('uses a complete prior calendar month and forwards that range to request details', async () => {
    showPage()
    await screen.findByText('deepseek-v4-high')
    await userEvent.click(screen.getByRole('button', { name: 'Previous month' }))
    await waitFor(() =>
      expect(customFetch).toHaveBeenCalledWith(
        '/ai/usage?start_date=2026-09-01&end_date=2026-09-30&page_size=25',
        {},
        expect.any(AbortSignal)
      )
    )
    expect(screen.getByRole('link', { name: 'View requests' })).toHaveAttribute(
      'href',
      '/settings/ai-usage?start_date=2026-09-01&end_date=2026-09-30'
    )
    expect(screen.getByRole('button', { name: 'Next month' })).toBeEnabled()
  })

  it('returns directly to the current local month and restores its request range', async () => {
    showPage()
    await screen.findByText('deepseek-v4-high')
    expect(screen.getByRole('button', { name: 'Back to current month' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Previous month' }))
    await screen.findByText('September 2026')
    await userEvent.click(screen.getByRole('button', { name: 'Back to current month' }))
    await screen.findByText('October 2026')
    expect(screen.getByRole('button', { name: 'Back to current month' })).toBeDisabled()
    expect(screen.getByRole('link', { name: 'View requests' })).toHaveAttribute(
      'href',
      '/settings/ai-usage?start_date=2026-10-01&end_date=2026-10-11'
    )
  })

  it('shows the hovered model and remaining allowance in the composition strip', async () => {
    customFetch.mockResolvedValue({
      ...response,
      models: [
        { ...response.models[0], total_tokens: 1_200_000_000 },
        { ...response.models[0], model_label: 'deepseek-v4-low', total_tokens: 400_000_000 },
      ],
    })
    showPage()
    await screen.findByText('deepseek-v4-high')
    const segment = screen.getByRole('img', { name: 'deepseek-v4-high' })
    await userEvent.hover(segment)
    expect(await screen.findByRole('tooltip')).toHaveTextContent('deepseek-v4-high')
    expect(await screen.findByRole('tooltip')).toHaveTextContent('1.2B tokens · 75% of usage')
    await userEvent.unhover(segment)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    const otherSegment = screen.getByRole('img', { name: 'deepseek-v4-low' })
    await userEvent.hover(otherSegment)
    expect(await screen.findByRole('tooltip')).toHaveTextContent('deepseek-v4-low')
    expect(await screen.findByRole('tooltip')).toHaveTextContent('400M tokens · 25% of usage')
    await userEvent.unhover(otherSegment)
    await userEvent.hover(screen.getByRole('img', { name: 'Remaining tokens' }))
    expect(await screen.findByRole('tooltip')).toHaveTextContent(
      '400M tokens · 20% of included tokens'
    )
  })

  it('keeps the current card mounted while another month loads', async () => {
    let complete!: (value: typeof response) => void
    customFetch.mockResolvedValueOnce(response).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          complete = resolve
        })
    )
    showPage()
    await screen.findByText('deepseek-v4-high')
    const chart = screen.getByRole('img', { name: /^Daily token usage/ })
    await userEvent.click(screen.getByRole('button', { name: 'Previous month' }))
    expect(screen.queryByRole('status', { name: 'Loading usage' })).not.toBeInTheDocument()
    expect(screen.getByText('October 2026')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /^Daily token usage/ })).toBe(chart)
    complete(response)
    await screen.findByText('September 2026')
    expect(screen.getByRole('img', { name: /^Daily token usage/ })).toBe(chart)
  })

  it('skips empty historical months and stops at the first month with usage', async () => {
    customFetch.mockResolvedValue({ ...response, available_months: ['2026-10', '2026-08'] })
    showPage()
    await screen.findByText('deepseek-v4-high')
    await userEvent.click(screen.getByRole('button', { name: 'Previous month' }))
    await screen.findByText('August 2026')
    expect(customFetch).toHaveBeenLastCalledWith(
      '/ai/usage?start_date=2026-08-01&end_date=2026-08-31&page_size=25',
      {},
      expect.any(AbortSignal)
    )
    expect(screen.getByRole('button', { name: 'Previous month' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Next month' }))
    await screen.findByText('October 2026')
  })

  it('shows a failure as an error and retries instead of reporting zero usage', async () => {
    customFetch.mockRejectedValueOnce(new Error('offline'))
    showPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load usage.')
    expect(screen.queryByText('No usage this month.')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('deepseek-v4-high')).toBeInTheDocument()
  })

  it('shows a true empty month without inventing a model breakdown or cost', async () => {
    customFetch.mockResolvedValue({
      ...response,
      totals: {
        ...totals,
        requests: 0,
        total_tokens: 0,
        cost_usd_ticks: 0,
        costed_requests: 0,
        actual_cost_usd_ticks: 0,
        estimated_cost_usd_ticks: 0,
      },
      daily: [],
      models: [],
    })
    showPage()
    expect(await screen.findByText('No usage this month.')).toBeInTheDocument()
    expect(screen.getByTitle(/Cost 0(?:.00)? HKD/)).toBeInTheDocument()
  })

  it('resolves leap-year/month boundaries and forecasts only from the last seven calendar days', () => {
    expect(usageMonthBounds('2024-02', '2026-10-11').last).toBe('2024-02-29')
    expect(shiftUsageMonth('2026-01', -1)).toBe('2025-12')
    const forecast = projectMonthlyUsage(
      [
        { ...totals, date: '2026-10-01', total_tokens: 700 },
        { ...totals, date: '2026-10-11', total_tokens: 70 },
      ],
      '2026-10-01',
      '2026-10-11',
      '2026-10-31',
      900
    )
    expect(forecast.dailyAverage).toBe(10)
    expect(forecast.windowDays).toBe(7)
    expect(forecast.projected).toBe(970)
    expect(forecast.limitDate).toBe('2026-10-24')
    const earlyCycle = projectMonthlyUsage(
      [{ ...totals, date: '2026-10-02', total_tokens: 70 }],
      '2026-10-01',
      '2026-10-02',
      '2026-10-31',
      900
    )
    expect(earlyCycle.windowDays).toBe(2)
    expect(earlyCycle.dailyAverage).toBe(35)
  })

  it('renders the shared usage card and its actions inside an allowance notification', async () => {
    const item: Notification = {
      id: 42,
      event_key: 'usage:2026-10:2000000000:80',
      category: 'usage',
      title: 'AI allowance running low',
      body: 'Old plain-text usage snapshot',
      severity: 'warning',
      href: '/settings/plan-usage',
      occurred_at: '2026-10-10T12:00:00Z',
      read_at: null,
    }
    showPage(<UsageNotificationDetails item={item} />)
    expect(await screen.findByText('deepseek-v4-high')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: item.title })).toBeInTheDocument()
    expect(screen.getByText('of 2B included tokens')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Daily usage' })).toBeInTheDocument()
    expect(screen.queryByText(item.body)).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View requests' })).toHaveAttribute(
      'href',
      '/settings/ai-usage?start_date=2026-10-01&end_date=2026-10-11'
    )
    await userEvent.click(screen.getByRole('button', { name: 'Enable on-demand usage' }))
    expect(screen.getByRole('button', { name: 'On-demand usage enabled' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'See plans' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('All plans')
  })

  it.each([
    ['usage:2026-08:2000000000:80', '2026-10-01T00:00:00Z', '2026-08-01', '2026-08-31'],
    ['legacy-usage', '2026-09-30T18:00:00Z', '2026-10-01', '2026-10-11'],
  ])(
    'loads the notification cycle from its identity or local occurrence date',
    async (eventKey, occurredAt, start, end) => {
      showPage(
        <UsageNotificationDetails
          item={{
            id: 43,
            event_key: eventKey,
            category: 'usage',
            title: 'AI allowance running low',
            body: '',
            severity: 'warning',
            href: '/settings/plan-usage',
            occurred_at: occurredAt,
            read_at: null,
          }}
        />
      )
      await screen.findByText('deepseek-v4-high')
      expect(customFetch).toHaveBeenCalledWith(
        `/ai/usage?start_date=${start}&end_date=${end}&page_size=25`,
        {},
        expect.any(AbortSignal)
      )
      if (start === '2026-08-01') {
        expect(screen.queryByText(/resets in/)).not.toBeInTheDocument()
        expect(screen.queryByText(/Today, .* tokens so far/)).not.toBeInTheDocument()
      }
    }
  )
})
