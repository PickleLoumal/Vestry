import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const customFetch = vi.hoisted(() => vi.fn())

vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => null,
}))
vi.mock('@/shared/api', () => ({ customFetch }))
vi.mock('recharts', () => ({
  Bar: () => null,
  BarChart: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  CartesianGrid: () => null,
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}))

import { AiUsagePage, fillUsageDays, formatUsageCost } from './AiUsagePage'

const usageResponse = {
  range: '30d',
  start_date: '2026-06-19',
  totals: {
    requests: 1,
    input_tokens: 100,
    cached_input_tokens: 12,
    output_tokens: 20,
    reasoning_tokens: 3,
    total_tokens: 120,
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
    },
  ],
  recent: [
    {
      id: 'usage-1',
      created_at: '2026-07-18T08:00:00Z',
      scenario: 'chat',
      provider: 'glm',
      model: 'glm-5.2',
      input_tokens: 100,
      cached_input_tokens: 12,
      output_tokens: 20,
      reasoning_tokens: 3,
      total_tokens: 120,
      cost_usd_ticks: 2_088_000,
      cost_source: 'estimated',
      duration_ms: 400,
    },
  ],
}

describe('AiUsagePage', () => {
  beforeEach(() => {
    customFetch.mockReset()
    customFetch.mockResolvedValue(usageResponse)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('shows one request table with feature, model, tokens, and cost', async () => {
    render(<AiUsagePage />)

    expect(await screen.findByRole('heading', { name: 'AI usage' })).toBeInTheDocument()
    const table = screen.getByRole('table')
    const tableView = within(table)
    expect(tableView.getAllByRole('columnheader').map((header) => header.textContent)).toEqual([
      'Date',
      'Feature',
      'Model',
      'Tokens',
      'Cost',
    ])
    expect(tableView.getByText('glm-5.2')).toBeInTheDocument()
    expect(tableView.getByText('Chat')).toBeInTheDocument()
    expect(tableView.getByText('120')).toBeInTheDocument()
    expect(tableView.getByText('~$0.0002')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Requests by model' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Requests by feature' })).not.toBeInTheDocument()
    expect(screen.queryByText('Default off')).not.toBeInTheDocument()
    expect(screen.queryByText('User-selected xAI, Gemini, or GLM')).not.toBeInTheDocument()
    expect(customFetch).toHaveBeenCalledWith('/ai/usage?range=30d', {}, expect.any(AbortSignal))

    await userEvent.click(screen.getByRole('tab', { name: '7D' }))
    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith('/ai/usage?range=7d', {}, expect.any(AbortSignal))
    })
  })

  it('keeps zero-usage dates in the chart timeline', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-07-18T12:00:00Z'))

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
        },
        {
          date: '2026-07-18',
          requests: 1,
          input_tokens: 20,
          cached_input_tokens: 5,
          output_tokens: 3,
          reasoning_tokens: 1,
          total_tokens: 23,
        },
      ],
      '2026-07-16'
    )

    expect(points.map((point) => point.date)).toEqual(['2026-07-16', '2026-07-17', '2026-07-18'])
    expect(points[1]).toMatchObject({ requests: 0, input_tokens: 0, output_tokens: 0 })
  })

  it('distinguishes actual, estimated, free, and unavailable costs', () => {
    expect(formatUsageCost(37_756_000, 'actual')).toBe('$0.0038')
    expect(formatUsageCost(37_756_000, 'estimated')).toBe('~$0.0038')
    expect(formatUsageCost(0, 'estimated')).toBe('Free')
    expect(formatUsageCost(null, null)).toBe('—')
  })
})
