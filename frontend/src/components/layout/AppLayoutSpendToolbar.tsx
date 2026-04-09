import { useQuantDeepscan, useTransactionSummary } from '@/components/transactions/api'
import { cn } from '@/lib/utils'
import { ExpenseKpiToolbarPanel, buildExpenseKpiBlock } from '@/pages/quant/OverviewKpiRow'
import { getCurrentBudgetMonthValue, getLocalIsoDate } from '@/pages/quant/overviewBudgetPeriod'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import { useMemo } from 'react'

export function AppLayoutSpendToolbar({ className }: { className?: string }) {
  const today = useMemo(() => getLocalIsoDate(), [])
  const month = useMemo(() => getCurrentBudgetMonthValue(), [])

  const { data: report } = useQuantDeepscan()
  const { data: tagBudget } = useBudgetComparisonBudgetsComparisonGet({
    period_type: 'month',
    period_value: month,
    scope_family: 'tag',
  })
  const { data: todaySummary } = useTransactionSummary({
    startDate: today,
    endDate: today,
  })

  const block = useMemo(
    () => buildExpenseKpiBlock(report ?? null, tagBudget ?? null),
    [report, tagBudget]
  )

  const todayCurrency =
    todaySummary?.currency ??
    tagBudget?.items.find((i) => i.scope_type === 'tag')?.currency ??
    block.currency

  return (
    <div
      className={cn(
        'flex h-10 shrink-0 items-center rounded-[10px] border border-zinc-200/50 bg-white/80 px-4 backdrop-blur-md',
        className
      )}
    >
      <ExpenseKpiToolbarPanel
        block={block}
        todaySpent={todaySummary?.expense}
        todayCurrency={todayCurrency}
      />
    </div>
  )
}
