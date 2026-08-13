import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppLayoutSpendToolbar } from './AppLayoutSpendToolbar'

const mocks = vi.hoisted(() => ({
  buildExpenseKpiBlock: vi.fn(),
  useBudgetPlan: vi.fn(),
  useQuantDeepscan: vi.fn(),
  useTransactionSummary: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  QUANT_OVERVIEW_CASH_FLOW_MONTHS: 60,
  useQuantDeepscan: mocks.useQuantDeepscan,
  useTransactionSummary: mocks.useTransactionSummary,
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@/shared/api/budgetPlan', () => ({
  useBudgetPlan: mocks.useBudgetPlan,
}))

vi.mock('@/pages/quant/OverviewKpiRow', async () => {
  const React = await import('react')
  return {
    buildExpenseKpiBlock: mocks.buildExpenseKpiBlock,
    ExpenseKpiToolbarPanel: (props: { todaySpent?: number; todayCurrency?: string }) =>
      React.createElement('div', {
        'data-testid': 'expense-kpi-toolbar-panel',
        'data-today-spent': String(props.todaySpent ?? ''),
        'data-today-currency': props.todayCurrency,
      }),
  }
})

describe('AppLayoutSpendToolbar', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 6, 3, 23, 59, 50))
    mocks.buildExpenseKpiBlock.mockReturnValue({ currency: 'HKD' })
    mocks.useBudgetPlan.mockReturnValue({ data: { currency: 'HKD' } })
    mocks.useQuantDeepscan.mockReturnValue({
      data: {
        metrics: {
          expense_mtd_month: { current_mtd_expense: 2167.8 },
          income_mtd_month: { current_mtd_income: 0 },
          net_worth: { reporting_currency: 'HKD' },
        },
      },
    })
    mocks.useTransactionSummary.mockReturnValue({ data: { expense: 0 } })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.clearAllMocks()
  })

  it('uses the local day key for topbar summary and quant queries after midnight', () => {
    render(<AppLayoutSpendToolbar />)

    expect(mocks.useQuantDeepscan).toHaveBeenLastCalledWith({
      cashFlowMonths: 60,
      overviewAnchorDate: '2026-07-03',
      overviewRangeStart: '2026-07-01',
    })
    expect(mocks.useTransactionSummary).toHaveBeenLastCalledWith({
      startDate: '2026-07-03',
      endDate: '2026-07-03',
    })
    expect(mocks.useBudgetPlan).toHaveBeenLastCalledWith('2026-07', {
      asOfDate: '2026-07-03',
    })

    act(() => {
      vi.advanceTimersByTime(11_000)
    })

    expect(mocks.useQuantDeepscan).toHaveBeenLastCalledWith({
      cashFlowMonths: 60,
      overviewAnchorDate: '2026-07-04',
      overviewRangeStart: '2026-07-01',
    })
    expect(mocks.useTransactionSummary).toHaveBeenLastCalledWith({
      startDate: '2026-07-04',
      endDate: '2026-07-04',
    })
    expect(mocks.useBudgetPlan).toHaveBeenLastCalledWith('2026-07', {
      asOfDate: '2026-07-04',
    })
  })

  it('rolls the budget plan month with the local date key', () => {
    vi.setSystemTime(new Date(2026, 6, 31, 23, 59, 50))

    render(<AppLayoutSpendToolbar />)

    expect(mocks.useBudgetPlan).toHaveBeenLastCalledWith('2026-07', {
      asOfDate: '2026-07-31',
    })

    act(() => {
      vi.advanceTimersByTime(11_000)
    })

    expect(mocks.useBudgetPlan).toHaveBeenLastCalledWith('2026-08', {
      asOfDate: '2026-08-01',
    })
  })

  it('keeps display-only toolbar content inside the Electron drag region', () => {
    render(<AppLayoutSpendToolbar />)

    const toolbar = screen.getByTestId('expense-kpi-toolbar-panel').parentElement
    expect(toolbar).toHaveAttribute('data-electron-toolbar-drag-surface')
    expect(toolbar).toHaveClass('electron-drag-region')
    expect(toolbar).not.toHaveClass('electron-no-drag')
    expect(toolbar).not.toHaveAttribute('data-electron-no-drag')
  })
})
