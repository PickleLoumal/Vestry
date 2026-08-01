import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { type ReactNode, cloneElement, isValidElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { BudgetUtilizationHistory } from './BudgetUtilizationHistory'

const fetchMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetchMocks.customFetch }))

vi.mock('@/hooks/useLocalDateKey', async () => {
  const actual =
    await vi.importActual<typeof import('@/hooks/useLocalDateKey')>('@/hooks/useLocalDateKey')
  return {
    ...actual,
    getLocalDateKey: () => '2026-08-15',
    getLocalMonthKey: () => '2026-08',
  }
})

vi.mock('recharts', () => ({
  Bar: ({
    data,
    shape,
  }: {
    data?: Array<{ month: string }>
    shape?: ReactNode
  }) => (
    <svg data-testid="bar-spent">
      <title>Monthly spending bars</title>
      {data?.map((row, index) =>
        isValidElement(shape)
          ? cloneElement(shape, {
              key: row.month,
              payload: row,
              x: index * 40,
              y: 10,
              width: 24,
              height: 80,
            })
          : null
      )}
    </svg>
  ),
  BarChart: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  CartesianGrid: () => null,
  ReferenceLine: ({ y, label }: { y?: number; label?: { value?: string } }) => (
    <div data-testid="avg-reference-line" data-y={y}>
      {label?.value}
    </div>
  ),
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}))

function availablePlan(
  month: string,
  utilizationPct: number,
  spent: number,
  total: number,
  sourceType: 'override' | 'assumed' = 'override'
) {
  return {
    month,
    source_type: sourceType,
    utilization_pct: utilizationPct,
    spent,
    total_amount: total,
    currency: 'HKD',
    source_revision: `revision-${month}`,
    period_state: month === '2026-08' ? ('current' as const) : ('complete' as const),
  }
}

describe('BudgetUtilizationHistory', () => {
  beforeEach(() => {
    fetchMocks.customFetch.mockReset()
    fetchMocks.customFetch.mockResolvedValue({
      start_month: '2026-02',
      end_month: '2026-08',
      assume_total: 20_000,
      points: [
        availablePlan('2026-02', 80, 16_000, 20_000),
        availablePlan('2026-03', 80, 16_000, 20_000),
        availablePlan('2026-04', 80, 16_000, 20_000),
        availablePlan('2026-05', 40, 8_000, 20_000, 'assumed'),
        availablePlan('2026-06', 80, 16_000, 20_000),
        availablePlan('2026-07', 110, 22_000, 20_000),
        availablePlan('2026-08', 150, 30_000, 20_000),
      ],
    })
  })

  it('uses one normalized history request and keyboard-selectable month bars', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const onSelectMonth = vi.fn()

    render(
      <QueryClientProvider client={queryClient}>
        <BudgetUtilizationHistory
          timezone="Asia/Hong_Kong"
          selectedMonth="2026-08"
          onSelectMonth={onSelectMonth}
        />
      </QueryClientProvider>
    )

    expect(screen.getByText('Budget history')).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Budget history date range' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '6M' })).toHaveAttribute('aria-pressed', 'true')
    expect(
      screen.getByRole('button', { name: 'Custom date range: Feb 01 - Aug 15' })
    ).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByTestId('avg-reference-line')).toBeInTheDocument()
    })

    expect(fetchMocks.customFetch).toHaveBeenCalledTimes(1)
    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/budgets/plan/history?start_month=2026-02-01&end_month=2026-08-01&as_of_date=2026-08-15&assume_total=20000',
      expect.objectContaining({ method: 'GET' })
    )
    expect(screen.getByRole('figure', { name: 'Monthly spending chart' })).toBeInTheDocument()
    const julyBar = screen.getByRole('button', { name: 'Select Jul 2026' })
    fireEvent.keyDown(julyBar, { key: 'Enter' })
    expect(onSelectMonth).toHaveBeenCalledWith('2026-07')

    const bars = screen.getAllByRole('button', { name: /Select .* 2026/ })
    expect(bars.some((bar) => bar.getAttribute('fill') === '#B45A66')).toBe(true)
    expect(bars.some((bar) => bar.getAttribute('fill') === '#2F7D45')).toBe(true)
  })
})
