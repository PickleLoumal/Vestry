import { useQuantDeepscan, useTransactionSummary } from '@/components/transactions/api'
import { cn } from '@/lib/utils'
import { ExpenseKpiToolbarPanel, buildExpenseKpiBlock } from '@/pages/quant/OverviewKpiRow'
import { getCurrentBudgetMonthValue, getLocalIsoDate } from '@/pages/quant/overviewBudgetPeriod'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import NumberFlow from '@number-flow/react'
import { useMemo } from 'react'

const MONEY_FORMAT = {
  style: 'currency',
  currencyDisplay: 'narrowSymbol',
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
} as const

function MonthFlowMetric({
  label,
  amount,
  currency,
}: {
  label: string
  amount: number | null | undefined
  currency: string
}) {
  return (
    <div className="flex min-w-0 shrink-0 items-center gap-2">
      <span className="shrink-0 text-[11px] leading-none text-muted-foreground">{label}</span>
      {amount != null && Number.isFinite(amount) ? (
        <NumberFlow
          value={amount}
          locales="en-US"
          format={{ ...MONEY_FORMAT, currency }}
          className="shrink-0 tabular-nums text-foreground"
        />
      ) : (
        <span className="shrink-0 text-[11px] text-muted-foreground">—</span>
      )}
    </div>
  )
}

export function AppLayoutSpendToolbar({ className }: { className?: string }) {
  const today = useMemo(() => getLocalIsoDate(), [])
  const month = useMemo(() => getCurrentBudgetMonthValue(), [])

  const quantQuery = useQuantDeepscan()
  const { data: report } = quantQuery
  const tagBudgetQuery = useBudgetComparisonBudgetsComparisonGet({
    period_type: 'month',
    period_value: month,
    scope_family: 'tag',
  })
  const { data: tagBudget } = tagBudgetQuery
  const todaySummaryQuery = useTransactionSummary({
    startDate: today,
    endDate: today,
  })
  const { data: todaySummary } = todaySummaryQuery

  const block = useMemo(
    () => buildExpenseKpiBlock(report ?? null, tagBudget ?? null),
    [report, tagBudget]
  )

  const todayCurrency =
    todaySummary?.currency ??
    tagBudget?.items.find((i) => i.scope_type === 'tag')?.currency ??
    block.currency
  const monthCurrency = report?.metrics?.net_worth?.base_currency ?? todayCurrency
  const monthIncome = report?.metrics?.income_mtd_month?.current_mtd_income
  const monthExpense = report?.metrics?.expense_mtd_month?.current_mtd_expense

  return (
    <div
      className={cn(
        'flex h-10 shrink-0 items-center gap-3 rounded-[10px] border border-zinc-200/50 bg-white/80 px-4 backdrop-blur-md',
        className
      )}
    >
      <ExpenseKpiToolbarPanel
        block={block}
        todaySpent={todaySummary?.expense}
        todayCurrency={todayCurrency}
      />
      <div className="h-4 w-px shrink-0 bg-zinc-200/70" aria-hidden />
      <div className="flex min-w-0 shrink-0 items-center gap-3 overflow-hidden font-sans text-[13px] font-normal tracking-[-0.01em]">
        <MonthFlowMetric label="Income" amount={monthIncome} currency={monthCurrency} />
        <MonthFlowMetric label="Expense" amount={monthExpense} currency={monthCurrency} />
      </div>
    </div>
  )
}
