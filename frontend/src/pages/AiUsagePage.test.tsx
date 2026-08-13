import { getAiUsageAiUsageGetResponse } from '@/shared/api/generated/zod'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const customFetch = vi.hoisted(() => vi.fn())

vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => null,
}))
vi.mock('@/shared/api', () => ({ customFetch }))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))
vi.mock('recharts', () => ({
  Bar: () => null,
  BarChart: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  CartesianGrid: () => null,
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}))

import {
  AiUsagePage,
  fillUsageDays,
  formatShadowCredits,
  formatUsageCost,
  formatUsageModelLabel,
  formatUsageTableValue,
  resolveUsageRecentTotal,
  usageShowingRange,
} from './AiUsagePage'

const usageResponse = {
  range: null,
  start_date: '2026-06-19',
  end_date: '2026-07-18',
  totals: {
    requests: 603,
    input_tokens: 100,
    cached_input_tokens: 12,
    output_tokens: 20,
    reasoning_tokens: 3,
    total_tokens: 120,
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

describe('AiUsagePage', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-07-18T12:00:00'))
    customFetch.mockReset()
    customFetch.mockImplementation(async (url: string) => {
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
        recent: inRange,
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

  it('validates backend-owned KPI comparisons through the generated API contract', () => {
    expect(getAiUsageAiUsageGetResponse.safeParse(usageResponse).success).toBe(true)
  })

  it('shows paginated requests with effort-aware model labels and period filtering', async () => {
    render(<AiUsagePage />)

    expect(await screen.findByRole('heading', { name: 'AI usage' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'AI usage date range' })).toBeInTheDocument()
    expect(screen.queryByText('Successful calls')).not.toBeInTheDocument()
    expect(screen.queryByText(/not deducted/i)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Requests up 12.5 percent')).toHaveTextContent('12.5%')
    expect(screen.getByLabelText('Total tokens down 8.0 percent')).toHaveTextContent('8.0%')
    expect(screen.getByLabelText('Shadow credits flat 0.0 percent')).toHaveTextContent('0.0%')
    expect(screen.queryByText(/prior period/i)).not.toBeInTheDocument()
    const table = screen.getByRole('table')
    const tableView = within(table)
    expect(tableView.getAllByRole('columnheader').map((header) => header.textContent)).toEqual([
      'Date',
      'Model',
      'Tokens',
      'Credits',
      'Cost',
    ])
    expect(tableView.queryByText('Feature')).not.toBeInTheDocument()
    expect(tableView.getByText('glm-5.2-max')).toBeInTheDocument()
    expect(tableView.getByText('glm-5.1')).toBeInTheDocument()
    expect(tableView.getAllByText('120').length).toBeGreaterThan(0)
    expect(tableView.getAllByText('0.084').length).toBeGreaterThan(0)
    expect(tableView.getAllByText('~$0.0002').length).toBeGreaterThan(0)
    // Default 30d includes both June + July fixture rows from the mock.
    expect(screen.getByText('Showing 1-2 of 2')).toBeInTheDocument()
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
      expect(screen.getByText('Showing 1-1 of 1')).toBeInTheDocument()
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
      expect(screen.getByText('Showing 1-1 of 1')).toBeInTheDocument()
    })
  })

  it('requests a new page size from the API', async () => {
    render(<AiUsagePage />)
    await screen.findByRole('heading', { name: 'AI usage' })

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

  it('distinguishes actual, estimated, free, and unavailable costs', () => {
    expect(formatUsageCost(37_756_000, 'actual')).toBe('$0.0038')
    expect(formatUsageCost(37_756_000, 'estimated')).toBe('~$0.0038')
    expect(formatUsageCost(0, 'estimated')).toBe('Free')
    expect(formatUsageCost(null, null)).toBe('—')
    expect(formatShadowCredits(83_520)).toBe('0.084')
    expect(formatShadowCredits(48)).toBe('<0.001')
    expect(formatShadowCredits(null)).toBe('—')
  })

  it('shows unavailable request charges as free in the usage table', () => {
    expect(formatUsageTableValue('—')).toBe('Free')
    expect(formatUsageTableValue('0.084')).toBe('0.084')
    expect(formatUsageTableValue('~$0.0002')).toBe('~$0.0002')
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

  it('resolves recent total from totals when recent_total is missing or zero', () => {
    expect(
      resolveUsageRecentTotal({
        recent_total: undefined as unknown as number,
        totals: usageResponse.totals,
        recent: usageResponse.recent,
      })
    ).toBe(603)
    expect(
      resolveUsageRecentTotal({
        recent_total: 0,
        totals: { ...usageResponse.totals, requests: 603 },
        recent: usageResponse.recent,
      })
    ).toBe(603)
    expect(usageShowingRange(1, 100, 0)).toEqual({ from: 0, to: 0 })
  })
})
