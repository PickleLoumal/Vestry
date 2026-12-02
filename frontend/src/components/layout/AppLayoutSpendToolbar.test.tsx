import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppLayoutSpendToolbar } from './AppLayoutSpendToolbar'

const mocks = vi.hoisted(() => ({
  buildExpenseKpiBlock: vi.fn(),
  useBudgetPlan: vi.fn(),
  useFinancialFlowSummary: vi.fn(),
  useTransactionSummary: vi.fn(),
  useReportingCurrency: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  OVERVIEW_CASH_FLOW_MONTHS: 12,
  useTransactionSummary: mocks.useTransactionSummary,
}))

vi.mock('@/shared/api/financialFlowSummary', () => ({
  useFinancialFlowSummary: mocks.useFinancialFlowSummary,
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: mocks.useReportingCurrency,
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@/shared/api/budgetPlan', () => ({
  useBudgetPlan: mocks.useBudgetPlan,
}))

vi.mock('@/pages/overview/OverviewKpiRow', async () => {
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
    mocks.useReportingCurrency.mockReturnValue({ currency: 'HKD' })
    mocks.buildExpenseKpiBlock.mockReturnValue({ currency: 'HKD' })
    mocks.useBudgetPlan.mockReturnValue({ data: { currency: 'HKD' } })
    mocks.useFinancialFlowSummary.mockReturnValue({
      data: {
        metrics: {
          expense_mtd_month: { current_mtd_expense: '2167.80' },
          income_mtd_month: { current_mtd_income: '0' },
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

  it.each([
    ['HKD', '90071992547409.91', '0', '90,071,992,547,409.91 HKD', '0.00 HKD'],
    ['JPY', '9007199254740993', '1', '9,007,199,254,740,993 JPY', '1 JPY'],
    ['KWD', '1.23', '1e-3', '1.230 KWD', '0.001 KWD'],
    ['HKD', 12.91, 2, '12.91 HKD', '2.00 HKD'],
  ] as const)(
    'renders reported income and expense in %s',
    (currency, income, expense, incomeLabel, expenseLabel) => {
      mocks.useReportingCurrency.mockReturnValue({ currency })
      mocks.useFinancialFlowSummary.mockReturnValue({
        data: {
          metrics: {
            income_mtd_month: { current_mtd_income: income },
            expense_mtd_month: { current_mtd_expense: expense },
          },
        },
      })
      render(<AppLayoutSpendToolbar />)
      expect(screen.getByLabelText(incomeLabel)).toBeVisible()
      expect(screen.getByLabelText(expenseLabel)).toBeVisible()
    }
  )

  it('uses the local day key for topbar summary and quant queries after midnight', () => {
    render(<AppLayoutSpendToolbar />)

    expect(mocks.useFinancialFlowSummary).toHaveBeenLastCalledWith(12, '2026-07-03')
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

    expect(mocks.useFinancialFlowSummary).toHaveBeenLastCalledWith(12, '2026-07-04')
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
