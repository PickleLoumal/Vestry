import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { type ReactElement, cloneElement, useEffect } from 'react'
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
    useLocalDateKey: () => '2026-08-15',
  }
})

vi.mock('recharts', async () => {
  const actual = await vi.importActual<typeof import('recharts')>('recharts')
  return {
    ...actual,
    ResponsiveContainer: ({
      children,
      onResize,
    }: { children: ReactElement; onResize?: (width: number, height: number) => void }) => {
      useEffect(() => onResize?.(800, 208), [onResize])
      return cloneElement(children, { width: 800, height: 208 } as object)
    },
  }
})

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
    comparable_spent: month === '2026-07' ? 7_000 : spent / 2,
    comparable_as_of_date: `${month}-15`,
    total_amount: total,
    currency: 'HKD',
    source_revision: `revision-${month}`,
    period_state: month === '2026-08' ? ('current' as const) : ('complete' as const),
  }
}

describe('BudgetUtilizationHistory', () => {
  beforeEach(() => {
    fetchMocks.customFetch.mockReset()
    const history = {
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
    }
    fetchMocks.customFetch.mockImplementation((url: string) =>
      Promise.resolve(
        url.startsWith('/budgets/plan/history')
          ? history
          : {
              availability: 'available',
              month: '2026-08',
              currency: 'HKD',
              pace: { projected_month_end_amount: 40_000 },
            }
      )
    )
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

    expect(screen.getByText('Spending trend')).toBeInTheDocument()
    expect(
      screen.queryByRole('group', { name: 'Spending trend date range' })
    ).not.toBeInTheDocument()
    expect(screen.getByText('Feb 2026 – Jan 2027')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: 'Select Jul 2026' })).toHaveLength(2)
    })
    expect(
      fetchMocks.customFetch.mock.calls.filter(([url]) => url.startsWith('/budgets/plan/history'))
    ).toHaveLength(1)
    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/budgets/plan/history?start_month=2026-02-01&end_month=2026-08-01&as_of_date=2026-08-15&assume_total=20000',
      expect.objectContaining({ method: 'GET' })
    )
    expect(
      screen.getByRole('figure', {
        name: 'Monthly spending: previous 6 months, current month and next 5 months',
      })
    ).toBeInTheDocument()
    const julyBars = screen.getAllByRole('button', { name: 'Select Jul 2026' })
    expect(julyBars).toHaveLength(2)
    const julyBar = julyBars[0]
    fireEvent.keyDown(julyBar, { key: 'Enter' })
    expect(onSelectMonth).toHaveBeenCalledWith('2026-07')

    const julyShape = julyBar.querySelector('path')
    expect(julyShape).toHaveAttribute('fill', 'var(--pace-activity-total)')
    const comparableShape = julyBars[1].querySelector('path')
    expect(comparableShape?.getAttribute('fill')).toMatch(/^url\(#daily-pace-comparison-/)
    expect(comparableShape).toHaveAttribute('x', julyShape?.getAttribute('x'))
    const fullHeight = Number(julyShape?.getAttribute('height'))
    const comparableHeight = Number(comparableShape?.getAttribute('height'))
    expect(comparableHeight / fullHeight).toBeCloseTo(7_000 / 22_000, 3)
    expect(Number(comparableShape?.getAttribute('y')) + comparableHeight).toBeCloseTo(
      Number(julyShape?.getAttribute('y')) + fullHeight,
      3
    )
    const figure = screen.getByRole('figure')
    const averageLine = figure.querySelector('.recharts-reference-line-line')
    expect(
      Math.abs(Number(averageLine?.getAttribute('x2')) - Number(averageLine?.getAttribute('x1')))
    ).toBe(800)
    const averageLabel = [...figure.querySelectorAll('text')].find(
      (node) => node.textContent === 'Average'
    )
    expect(Number(averageLabel?.getAttribute('y'))).toBeLessThan(
      Number(averageLine?.getAttribute('y1'))
    )
    const januaryShape = screen
      .getByRole('button', { name: 'Select Jan 2027' })
      .querySelector('path')
    expect(
      Number(januaryShape?.getAttribute('x')) + Number(januaryShape?.getAttribute('width'))
    ).toBeLessThan(700)
    const currentBars = screen.getAllByRole('button', { name: 'Select Aug 2026' })
    expect(
      currentBars.some((bar) =>
        bar.querySelector('path')?.getAttribute('fill')?.startsWith('url(#daily-pace-today-')
      )
    ).toBe(true)
    const januaryBar = screen.getByRole('button', { name: 'Select Jan 2027' })
    expect(januaryBar.querySelector('path')).toHaveAttribute('fill-opacity', '0.12')
    fireEvent.click(januaryBar)
    expect(onSelectMonth).toHaveBeenLastCalledWith('2027-01')
  })
})
