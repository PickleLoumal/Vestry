import {
  MonthlyPaceCompactCard,
  MonthlyPaceCompactEmptyCard,
} from '@/components/budgeting/MonthlyPaceCard'
import { MetricCard } from '@/components/ui/MetricCard'
import { Skeleton } from '@/components/ui/skeleton'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'

export function OverviewBudgetPaceCard({
  date = new Date(),
  className,
}: {
  date?: Date
  className?: string
}) {
  const timezone = useProfileTimezone()
  const month = getCurrentBudgetMonthValue(timezone, date)
  const { data: plan, isLoading } = useBudgetPlan(month)

  if (isLoading && !plan) {
    return (
      <MetricCard
        as="section"
        label="Monthly pace"
        labelClassName="vestry-type-small"
        className={cn('quant-overview-monthly-pace w-full', className)}
        headerClassName="px-4"
        contentClassName="px-4 pb-4 pt-2"
      >
        <Skeleton className="h-8 w-24 rounded-md bg-zinc-100" />
        <Skeleton className="mt-3 h-3 w-full rounded-sm bg-zinc-100" />
        <div className="mt-3 flex items-center justify-between gap-3">
          <Skeleton className="h-3 w-32 rounded-sm bg-zinc-100" />
          <Skeleton className="h-3 w-24 rounded-sm bg-zinc-100" />
        </div>
      </MetricCard>
    )
  }

  if (!plan || plan.availability !== 'available') {
    return <MonthlyPaceCompactEmptyCard className={cn('quant-overview-monthly-pace', className)} />
  }

  return (
    <MonthlyPaceCompactCard
      plan={plan}
      showForecastMeta={false}
      className={cn('quant-overview-monthly-pace', className)}
    />
  )
}
