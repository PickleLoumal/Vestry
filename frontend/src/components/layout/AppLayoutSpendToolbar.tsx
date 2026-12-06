import { MoneyParts } from '@/components/common/MoneyParts'
import {
  OVERVIEW_CASH_FLOW_MONTHS,
  useTransactionSummary,
} from '@/components/transactions/api'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import { ExpenseKpiToolbarPanel, buildExpenseKpiBlock } from '@/pages/overview/OverviewKpiRow'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { useFinancialFlowSummary } from '@/shared/api/financialFlowSummary'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import type { CashFlowItem } from '@/shared/api/generated/model/cashFlowItem'
import { memo, useMemo } from 'react'
import { APP_LAYOUT_SURFACE_CLASS } from './appLayoutSurface'

function MonthFlowMetric({
  label,
  amount,
  currency,
}: {
  label: string
  amount: CashFlowItem['income'] | null | undefined
  currency: string
}) {
  return (
    <div className="flex min-w-0 shrink-0 items-center gap-2">
      <span className="shrink-0 text-[11px] leading-none text-muted-foreground">{label}</span>
      {amount != null ? (
        <MoneyParts
          amount={amount}
          currency={currency}
          options={currencyMoneyOptions(currency)}
          className="shrink-0 text-foreground"
        />
      ) : (
        <span className="shrink-0 text-[11px] text-muted-foreground">—</span>
      )}
    </div>
  )
}

export const AppLayoutSpendToolbar = memo(function AppLayoutSpendToolbar({ className }: { className?: string }) {
  const { currency: reportingCurrency } = useReportingCurrency()
  const today = useLocalDateKey(useProfileTimezone())
  const month = today.slice(0, 7)

  const financialQuery = useFinancialFlowSummary(OVERVIEW_CASH_FLOW_MONTHS, today)
  const { data: report } = financialQuery
  const { data: budgetPlan } = useBudgetPlan(month, { asOfDate: today })
  const availableBudgetPlan = budgetPlan?.availability === 'available' ? budgetPlan : null
  const todaySummaryQuery = useTransactionSummary({
    startDate: today,
    endDate: today,
  })
  const { data: todaySummary } = todaySummaryQuery

  const block = useMemo(
    () =>
      reportingCurrency
        ? buildExpenseKpiBlock(report ?? null, availableBudgetPlan, reportingCurrency)
        : null,
    [availableBudgetPlan, report, reportingCurrency]
  )

  if (!block || !reportingCurrency) return null

  const monthIncome = report?.metrics?.income_mtd_month?.current_mtd_income
  const monthExpense = report?.metrics?.expense_mtd_month?.current_mtd_expense

  return (
    <div
      data-electron-toolbar-drag-surface
      className={cn(
        'electron-drag-region flex h-[34px] w-full min-w-0 items-center px-4',
        APP_LAYOUT_SURFACE_CLASS,
        className
      )}
    >
      <ExpenseKpiToolbarPanel
        block={block}
        todaySpent={todaySummary?.expense}
        todayCurrency={reportingCurrency}
      />
      <div className="ml-auto flex min-w-0 shrink-0 items-center gap-3 pl-3">
        <div className="h-4 w-px shrink-0 bg-surface-pressed/70" aria-hidden />
        <div className="flex min-w-0 shrink-0 items-center gap-3 overflow-hidden font-sans text-[13px] font-normal tracking-[-0.01em]">
          <MonthFlowMetric label="Income" amount={monthIncome} currency={reportingCurrency} />
          <MonthFlowMetric label="Expense" amount={monthExpense} currency={reportingCurrency} />
        </div>
      </div>
    </div>
  )
})
