import { MoneyParts } from '@/components/common/MoneyParts'
import { cn } from '@/lib/utils'
import type { BudgetPlanCategoryItem } from '@/shared/api/budgetPlan'
import { currencyMinorUnits } from '@/shared/currencyMoney'
import { budgetAllocationStatsGroups } from './budgetAllocationStats'

export function BudgetCategoryStatistics({
  category,
  currency,
  className,
}: {
  category: BudgetPlanCategoryItem
  currency: string
  className?: string
}) {
  const stats = category.allocation_stats
  if (!stats) return null

  const groups = budgetAllocationStatsGroups(
    {
      amount: category.allocated_amount,
      threeMonthAverage: stats.three_month_average_amount,
      allocationStats: {
        meanAmount: stats.mean_amount,
        standardDeviationAmount: stats.standard_deviation_amount,
        coefficientOfVariation: stats.coefficient_of_variation,
        p75Amount: stats.p75_amount,
        p90Amount: stats.p90_amount,
        p95Amount: stats.p95_amount,
        sampleMonthCount: stats.sample_month_count,
        activeMonths: stats.active_months,
        zeroMonths: stats.zero_months,
      },
    },
    (amount) => (
      <MoneyParts
        amount={amount}
        currency={currency}
        options={{ maximumFractionDigits: currencyMinorUnits(currency) }}
      />
    )
  )

  return (
    <section aria-label="Historical spending statistics" className={cn('mt-5', className)}>
      <h4 className="mb-3 text-sm font-normal text-foreground">Statistics</h4>
      <dl className="text-[13px] leading-5">
        {groups
          .flatMap((group) => group.rows)
          .map((entry) => (
            <div
              key={entry.label}
              className="grid grid-cols-[minmax(0,100px)_minmax(0,1fr)] items-baseline gap-3 py-1.5"
            >
              <dt className="text-muted-foreground">{entry.label}</dt>
              <dd className="min-w-0 text-right tabular-nums text-foreground">{entry.value}</dd>
            </div>
          ))}
      </dl>
    </section>
  )
}
