import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn, formatCurrency } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { Link } from 'react-router-dom'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'

const SEGMENTS_PER_ROW = 72

function segmentClass(filledIndex: number, filledCount: number, over: boolean): string {
  if (filledCount <= 0) return ''
  if (over) return 'bg-red-500'
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return 'bg-[#5a9a88]'
  if (t < 0.7) return 'bg-[#6dad95]'
  return 'bg-[#77bba6]'
}

function BudgetBar({
  label,
  spent,
  budget,
  currency,
}: {
  label: string
  spent: number
  budget: number
  currency: string
}) {
  const over = budget <= 0 ? spent > 0 : spent > budget
  const denominator = budget > 0 ? budget : spent
  const filled =
    denominator > 0
      ? Math.min(
          SEGMENTS_PER_ROW,
          Math.max(1, Math.round((spent / denominator) * SEGMENTS_PER_ROW))
        )
      : 0
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex flex-col gap-0.5">
        <span className="text-xs font-medium text-foreground">{label}</span>
        <span className="text-[11px] tabular-nums text-muted-foreground">
          {formatCurrency(spent, currency)} / {formatCurrency(budget, currency)}
        </span>
      </div>
      <div className="flex gap-px" role="img" aria-label={`${label} budget usage`}>
        {Array.from({ length: SEGMENTS_PER_ROW }, (_, i) => (
          <span
            key={`${label}-seg-${i}`}
            className={cn(
              'h-2 min-w-0 flex-1 rounded-[1px]',
              i < filled ? segmentClass(i, filled, over) : 'bg-zinc-100'
            )}
          />
        ))}
      </div>
    </div>
  )
}

export function MonthlyBudgetUsageCard() {
  const timezone = useProfileTimezone()
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const month = getCurrentBudgetMonthValue(timezone)
  const { data, isLoading, isError } = useBudgetPlan(month)
  const plan = data?.availability === 'available' ? data : null

  const currency = reportingCurrency ?? ''
  const budget = plan?.total_amount ?? 0
  const spent = plan?.spent ?? 0
  const rows = (plan?.categories ?? [])
    .filter((category) => category.allocated_amount > 0 || category.spent > 0)
    .slice(0, 4)

  return (
    <Card>
      <CardHeader>
        <CardTitle>Monthly Budget Usage</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {isLoading || reportingCurrencyLoading || !reportingCurrency ? (
          <Skeleton className="h-28 w-full rounded-md" />
        ) : isError ? (
          <p className="text-sm text-muted-foreground">Could not load budget plan.</p>
        ) : budget <= 0 && spent <= 0 ? (
          <div className="flex flex-col gap-3 rounded-xl border border-dashed p-4">
            <p className="text-sm text-muted-foreground [text-wrap:pretty]">
              No global monthly budget is set yet.
            </p>
            <Button variant="outline" size="sm" className="h-10" asChild>
              <Link to="/settings/budgeting">Open budgeting</Link>
            </Button>
          </div>
        ) : (
          <>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-base font-medium tabular-nums text-foreground">
                {formatCurrency(spent, currency)} used
              </span>
              <span className="text-sm tabular-nums text-muted-foreground">
                from {formatCurrency(budget, currency)} limit
              </span>
            </div>
            <BudgetBar label="Global" spent={spent} budget={budget} currency={currency} />
            {rows.length > 0 ? (
              <div className="flex flex-col gap-5">
                {rows.map((row) => (
                  <BudgetBar
                    key={row.category_id}
                    label={row.category_name}
                    spent={row.spent}
                    budget={row.allocated_amount}
                    currency={currency}
                  />
                ))}
              </div>
            ) : null}
            <Button variant="outline" size="sm" className="h-10" asChild>
              <Link to="/settings/budgeting">Edit budget</Link>
            </Button>
          </>
        )}
      </CardContent>
    </Card>
  )
}
