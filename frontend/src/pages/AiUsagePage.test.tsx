import { AiCurrencyProvider } from '@/components/settings/AiCost'
import { GetAiUsageAiUsageGetResponse } from '@/shared/api/generated/zod'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render as renderView, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

function render(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderView(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <AiCurrencyProvider value={{ currency: 'HKD', rate: 7.8 }}>{children}</AiCurrencyProvider>
      </QueryClientProvider>
    ),
  })
}

const customFetch = vi.hoisted(() => vi.fn())
const chartData = vi.hoisted(() => vi.fn())

vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => null,
}))
vi.mock('@/components/settings/useAiReportingCurrency', () => ({
  useAiReportingCurrency: () => ({ currency: 'HKD', rate: 7.8 }),
}))
vi.mock('@/shared/api', () => ({ customFetch }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'test-user' } }) }))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))
vi.mock('recharts', () => ({
  Bar: () => null,
  BarChart: ({ children, data }: { children: ReactNode; data: unknown }) => {
    chartData(data)
    return <div>{children}</div>
  },
  CartesianGrid: () => null,
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}))

import {
  AiUsagePage,
  UsageTooltip,
  fillUsageDays,
  formatUsageModelLabel,
  resolveUsageRecentTotal,
  usageShowingRange,
} from './AiUsagePage'

const usageResponse = {
  monthly_token_limit: 1_000_000,
  range: null,
  start_date: '2026-06-19',
  end_date: '2026-07-18',
  timezone: 'Asia/Hong_Kong',
  available_months: ['2026-07', '2026-06'],
  models: [],
  totals: {
    requests: 603,
    actual_cost_usd_ticks: 1000000000,
    estimated_cost_usd_ticks: 10000000000,
    estimated_cost_requests: 1,
    missing_cost_requests: 2,
    input_tokens: 100,
    cached_input_tokens: 12,
    output_tokens: 20,
    reasoning_tokens: 3,
    total_tokens: 120,
    cost_usd_ticks: 2_088_000,
    costed_requests: 603,
    shadow_credit_microcredits: 83_520,
    shadow_cost_usd_ticks: 2_088_000,
    glm_credit_microcredits: 83_520,
    voyage_credit_microcredits: 0,
    deepseek_credit_microcredits: 0,
  },
  comparison: {
    start_date: '2026-05-20',
    end_date: '2026-06-18',
    requests: { percent: 12.5, direction: 'up' as const },
    total_tokens: { percent: 8.0, direction: 'down' as const },
    shadow_credit_microcredits: { percent: 0.0, direction: 'flat' as const },
    shadow_cost_usd_ticks: { percent: null, direction: null },
  },
  daily: [
    {
      date: '2026-07-18',
      requests: 1,
      input_tokens: 100,
      cached_input_tokens: 12,
      output_tokens: 20,
      reasoning_tokens: 3,
      total_tokens: 120,
      cost_usd_ticks: 2_088_000,
      costed_requests: 1,
      shadow_credit_microcredits: 83_520,
      shadow_cost_usd_ticks: 2_088_000,
      glm_credit_microcredits: 83_520,
      voyage_credit_microcredits: 0,
      deepseek_credit_microcredits: 0,
    },
  ],
  recent: [
    {
      id: '529199a6-73d0-49d4-9eb9-bd021a01331e',
      created_at: '2026-07-18T08:00:00Z',
      scenario: 'chat',
      provider: 'glm',
      provider_request_id: 'glm-provider-request-1',
      model: 'glm-5.2',
      model_label: 'glm-5.2-max',
      reasoning_effort: 'max',
      input_tokens: 100,
      cached_input_tokens: 12,
      output_tokens: 20,
      reasoning_tokens: 3,
      total_tokens: 120,
      cost_usd_ticks: 2_088_000,
      cost_source: 'estimated',
      duration_ms: 400,
      run_id: 'run-1',
      session_id: 'session-1',
      credit_receipt_id: 'c3131664-dab2-4464-bd55-627778115a47',
      credit_microcredits: 83_520,
      usage_kind: 'inference',
      input_type: null,
      credit_pricing_version: 'vestry-credit-usd-0.0025-v1',
      provider_pricing_version: 'zai-on-demand-2026-07-18',
      billing_scope: 'user',
    },
  ],
  recent_total: 603,
  page: 1,
  page_size: 100,
}

function groupRequest(row: (typeof usageResponse.recent)[number]) {
  return {
    id: row.id,
    created_at: row.created_at,
    first_created_at: row.created_at,
    scenario: row.scenario,
    provider: row.provider,
    model: row.model,
    model_label: row.model_label,
    reasoning_effort: row.reasoning_effort,
    run_id: row.run_id,
    session_id: row.session_id,
    input_tokens: row.input_tokens,
    cached_input_tokens: row.cached_input_tokens,
    output_tokens: row.output_tokens,
    reasoning_tokens: row.reasoning_tokens,
    total_tokens: row.total_tokens,
    cost_usd_ticks: row.cost_usd_ticks,
    missing_cost_requests: 0,
    request_count: 1,
    requests: [row],
  }
}

describe('UsageTooltip cost', () => {
  it('shows the daily cost once alongside token counts without summing repeated series payloads', () => {
    const day = {
      ...usageResponse.daily[0],
      requests: 2,
      actual_cost_usd_ticks: 5_000_000_000,
      estimated_cost_usd_ticks: 10_000_000_000,
      missing_cost_requests: 1,
    }
    render(
      <UsageTooltip
        active
        label="2026-10-05"
        payload={[
          { dataKey: 'input_tokens', name: 'Input', value: 249683041, payload: day },
          { dataKey: 'output_tokens', name: 'Output', value: 20, payload: day },
        ]}
      />
    )
    expect(screen.getByText('Cost')).toBeVisible()
    expect(screen.getByTitle('Cost 11.70 HKD · Partial total: 1 unpriced')).toHaveTextContent(
      /^11.70 HKD$/
    )
    expect(screen.getByText('249.7M')).toBeVisible()
    expect(screen.getByText('20')).toBeVisible()
  })

  it('keeps incomplete pricing unavailable and zero-usage dates at zero cost', () => {
    const { rerender } = render(
      <UsageTooltip
        active
        label="2026-10-05"
        payload={[
          {
            dataKey: 'input_tokens',
            payload: {
              ...usageResponse.daily[0],
              requests: 2,
              costed_requests: 1,
              cost_usd_ticks: 0,
            },
          },
        ]}
      />
    )
    expect(screen.getByText('—')).toBeVisible()
    rerender(
      <UsageTooltip
        active
        label="2026-10-06"
        payload={[
          {
            dataKey: 'input_tokens',
            payload: {
              ...usageResponse.daily[0],
              requests: 0,
              costed_requests: 0,
              cost_usd_ticks: 0,
              actual_cost_usd_ticks: 0,
              estimated_cost_usd_ticks: 0,
            },
          },
        ]}
      />
    )
    expect(screen.getByText('HKD')).toBeVisible()
  })
})

describe('AiUsagePage', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-07-18T12:00:00'))
    customFetch.mockReset()
    chartData.mockClear()
    customFetch.mockImplementation(async (url: string) => {
      if (url.startsWith('/ai/usage/activity?')) return { days: [] }
      const params = new URL(url, 'http://localhost').searchParams
      const start = params.get('start_date')
      const end = params.get('end_date')
      const page = Number(params.get('page') ?? 1)
      const pageSize = Number(params.get('page_size') ?? 100)
      const juneRow = {
        ...usageResponse.recent[0],
        id: 'usage-june',
        // Inside default 30d (from 2026-06-19) and inside last_month (June).
        created_at: '2026-06-20T08:00:00Z',
        scenario: 'session_title',
        model_label: 'glm-5.1',
        reasoning_effort: null,
      }
      const julyRow = usageResponse.recent[0]
      const inRange = [juneRow, julyRow].filter((row) => {
        const day = row.created_at.slice(0, 10)
        return (!start || day >= start) && (!end || day <= end)
      })
      return {
        ...usageResponse,
        start_date: start,
        end_date: end,
        recent: inRange.map(groupRequest),
        recent_total: inRange.length,
        totals: { ...usageResponse.totals, requests: inRange.length },
        page: Number.isFinite(page) ? page : 1,
        page_size: ([25, 50, 100, 200] as const).includes(pageSize as 25 | 50 | 100 | 200)
          ? pageSize
          : 100,
      }
    })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('keeps known costs visible for 3M, 6M and YTD and caches revisited periods', async () => {
    render(
      <MemoryRouter>
        <AiUsagePage />
      </MemoryRouter>
    )
    await screen.findByRole('table')
    for (const name of ['3M', '6M', 'YTD']) {
      await userEvent.click(screen.getByRole('button', { name }))
      await waitFor(() =>
        expect(screen.getByTitle(/Partial total: 2 unpriced/)).toHaveTextContent('8.58 HKD')
      )
    }
    const count = customFetch.mock.calls.length
    await userEvent.click(screen.getByRole('button', { name: '3M' }))
    expect(screen.getByTitle(/Partial total: 2 unpriced/)).toHaveTextContent('8.58 HKD')
    expect(customFetch).toHaveBeenCalledTimes(count)
  })

  it('keeps the chart data stable while the next period is in flight', async () => {
    render(
      <MemoryRouter>
        <AiUsagePage />
      </MemoryRouter>
    )
    await screen.findByRole('table')
    const previousData = chartData.mock.lastCall?.[0]
    let resolveRange!: (value: typeof usageResponse) => void
    customFetch.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveRange = resolve
        })
    )
    const before = customFetch.mock.calls.length
    await userEvent.click(screen.getByRole('button', { name: '3M' }))
    expect(customFetch).toHaveBeenCalledTimes(before + 1)
    expect(chartData.mock.lastCall?.[0]).toBe(previousData)
    resolveRange({ ...usageResponse, start_date: '2026-04-18' })
    await waitFor(() => expect(chartData.mock.lastCall?.[0]).not.toBe(previousData))
  })

  it('validates backend-owned KPI comparisons through the generated API contract', () => {
    const result = GetAiUsageAiUsageGetResponse.safeParse({
      ...usageResponse,
      recent: usageResponse.recent.map(groupRequest),
    })
    expect(result.success ? [] : result.error.issues).toEqual([])
  })

  it('shows paginated requests with effort-aware model labels and period filtering', async () => {
    render(
      <MemoryRouter>
        <AiUsagePage />
      </MemoryRouter>
    )

    expect(await screen.findByRole('heading', { name: 'Analytics' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Analytics date range' })).toBeInTheDocument()
    expect(screen.queryByText('Successful calls')).not.toBeInTheDocument()
    expect(screen.queryByText(/not deducted/i)).not.toBeInTheDocument()
    await screen.findByRole('table')
    expect(screen.getByLabelText('Requests up 12.5 percent')).toHaveTextContent('12.5%')
    expect(screen.getByLabelText('Total tokens down 8.0 percent')).toHaveTextContent('8.0%')
    expect(screen.getByText('Provider cost')).toBeInTheDocument()
    expect(screen.queryByText('Shadow credits')).not.toBeInTheDocument()
    expect(screen.queryByText(/prior period/i)).not.toBeInTheDocument()
    const table = screen.getByRole('table')
    const tableView = within(table)
    expect(tableView.getAllByRole('columnheader').map((header) => header.textContent)).toEqual([
      'Date',
      'Model',
      'Tokens',
      'Cost',
    ])
    expect(tableView.queryByText('Feature')).not.toBeInTheDocument()
    expect(tableView.getByText('glm-5.2-max')).toBeInTheDocument()
    expect(tableView.getByText('glm-5.1')).toBeInTheDocument()
    expect(tableView.getAllByText('120').length).toBeGreaterThan(0)
    expect(tableView.getAllByText('HKD').length).toBeGreaterThan(0)
    // Default 30d includes both June + July fixture rows from the mock.
    expect(screen.getByText('Showing 1-2 of 2 groups')).toBeInTheDocument()
    expect(screen.getByText('Page 1 of 1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Next page' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Rows per page: 100' })).toHaveTextContent(
      'Rows: 100'
    )
    expect(customFetch).toHaveBeenCalledWith(
      '/ai/usage?start_date=2026-06-19&end_date=2026-07-18&page=1&page_size=100',
      {},
      expect.any(AbortSignal)
    )

    await userEvent.click(screen.getByRole('button', { name: 'MTD' }))
    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith(
        '/ai/usage?start_date=2026-07-01&end_date=2026-07-18&page=1&page_size=100',
        {},
        expect.any(AbortSignal)
      )
    })
    // Period picker filters the request table the same way as KPIs/chart.
    await waitFor(() => {
      expect(screen.queryByText('glm-5.1')).not.toBeInTheDocument()
      expect(within(screen.getByRole('table')).getByText('glm-5.2-max')).toBeInTheDocument()
      expect(screen.getByText('Showing 1-1 of 1 groups')).toBeInTheDocument()
    })

    await userEvent.click(screen.getByRole('button', { name: 'Last month' }))
    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith(
        '/ai/usage?start_date=2026-06-01&end_date=2026-06-30&page=1&page_size=100',
        {},
        expect.any(AbortSignal)
      )
    })
    await waitFor(() => {
      expect(screen.getByText('glm-5.1')).toBeInTheDocument()
      expect(screen.queryByText('glm-5.2-max')).not.toBeInTheDocument()
      expect(screen.getByText('Showing 1-1 of 1 groups')).toBeInTheDocument()
    })
  })

  it('expands grouped requests without treating the raw request total as page count', async () => {
    const first = usageResponse.recent[0]
    const second = { ...first, id: 'second-request', total_tokens: 240 }
    const group = {
      ...groupRequest(first),
      request_count: 2,
      total_tokens: 360,
      missing_cost_requests: 1,
      requests: [first, { ...second, cost_usd_ticks: null }],
    }
    customFetch.mockImplementation(async (url: string) =>
      url.startsWith('/ai/usage/activity?')
        ? { days: [] }
        : { ...usageResponse, recent: [group], recent_total: 1 }
    )
    render(
      <MemoryRouter>
        <AiUsagePage />
      </MemoryRouter>
    )
    const toggle = await screen.findByRole('button', { name: 'Expand 2 requests for glm-5.2-max' })
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(2)
    expect(screen.getByText('360')).toBeVisible()
    expect(screen.getByTitle('Partial total: 1 unpriced')).toBeVisible()
    expect(screen.getByText('Showing 1-1 of 1 groups')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Next page' })).toBeDisabled()
    await userEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(4)
    expect(screen.getByText('240')).toBeVisible()
    await userEvent.click(toggle)
    await waitFor(() =>
      expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(2)
    )
  })

  it('requests a new page size from the API', async () => {
    render(
      <MemoryRouter>
        <AiUsagePage />
      </MemoryRouter>
    )
    await screen.findByRole('heading', { name: 'Analytics' })

    await userEvent.click(screen.getByRole('button', { name: 'Rows per page: 100' }))
    await userEvent.click(await screen.findByRole('button', { name: '50' }))

    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith(
        '/ai/usage?start_date=2026-06-19&end_date=2026-07-18&page=1&page_size=50',
        {},
        expect.any(AbortSignal)
      )
    })
  })

  it('opens the exact calendar range linked from Plan & usage', async () => {
    render(
      <MemoryRouter
        initialEntries={['/settings/ai-usage?start_date=2026-06-01&end_date=2026-06-30']}
      >
        <AiUsagePage />
      </MemoryRouter>
    )
    await waitFor(() =>
      expect(customFetch).toHaveBeenCalledWith(
        '/ai/usage?start_date=2026-06-01&end_date=2026-06-30&page=1&page_size=100',
        {},
        expect.any(AbortSignal)
      )
    )
    expect(await screen.findByText('glm-5.1')).toBeInTheDocument()
    expect(screen.queryByText('glm-5.2-max')).not.toBeInTheDocument()
  })

  it('keeps zero-usage dates in the chart timeline', () => {
    const points = fillUsageDays(
      [
        {
          date: '2026-07-16',
          requests: 1,
          input_tokens: 10,
          cached_input_tokens: 0,
          output_tokens: 2,
          reasoning_tokens: 0,
          total_tokens: 12,
          shadow_credit_microcredits: 0,
          shadow_cost_usd_ticks: 0,
          glm_credit_microcredits: 0,
          voyage_credit_microcredits: 0,
          deepseek_credit_microcredits: 0,
        },
        {
          date: '2026-07-18',
          requests: 1,
          input_tokens: 20,
          cached_input_tokens: 5,
          output_tokens: 3,
          reasoning_tokens: 1,
          total_tokens: 23,
          shadow_credit_microcredits: 0,
          shadow_cost_usd_ticks: 0,
          glm_credit_microcredits: 0,
          voyage_credit_microcredits: 0,
          deepseek_credit_microcredits: 0,
        },
      ],
      '2026-07-16',
      '2026-07-18'
    )

    expect(points.map((point) => point.date)).toEqual(['2026-07-16', '2026-07-17', '2026-07-18'])
    expect(points[1]).toMatchObject({ requests: 0, input_tokens: 0, output_tokens: 0 })
  })

  it('formats model labels with effort suffixes', () => {
    expect(
      formatUsageModelLabel({
        model: 'glm-5.2',
        model_label: 'glm-5.2-none',
        reasoning_effort: 'none',
      })
    ).toBe('glm-5.2-none')
    expect(
      formatUsageModelLabel({
        model: 'glm-5.2',
        model_label: '',
        reasoning_effort: 'max',
      })
    ).toBe('glm-5.2-max')
    expect(usageShowingRange(1, 100, 603)).toEqual({ from: 1, to: 100 })
    expect(usageShowingRange(7, 100, 603)).toEqual({ from: 601, to: 603 })
  })

  it('uses group count rather than raw request totals for pagination', () => {
    expect(
      resolveUsageRecentTotal({
        recent_total: undefined as unknown as number,
        recent: usageResponse.recent.map(groupRequest),
      })
    ).toBe(1)
    expect(
      resolveUsageRecentTotal({
        recent_total: 0,
        recent: usageResponse.recent.map(groupRequest),
      })
    ).toBe(0)
    expect(usageShowingRange(1, 100, 0)).toEqual({ from: 0, to: 0 })
  })
})
