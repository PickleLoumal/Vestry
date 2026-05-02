import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import type { BudgetComparisonItem } from '@/shared/api/generated/model'
import { BUSINESS_TAG_FALLBACK, longBusinessTagLabel } from '@/shared/businessTags'
import { Link } from 'react-router-dom'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'

/** Thin pills per row (more × finer). */
const SEGMENTS_PER_ROW = 72

function segmentGreenClass(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return ''
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return 'bg-[#5a9a88]'
  if (t < 0.7) return 'bg-[#6dad95]'
  return 'bg-[#77bba6]'
}

function tagRowSlots(items: BudgetComparisonItem[]) {
  const tagRows = items.filter((i) => i.scope_type === 'tag')
  const byLongLabel = new Map<string, BudgetComparisonItem>()
  for (const row of tagRows) {
    const raw = (row.scope_value ?? row.category_name)?.trim()
    if (!raw) continue
    byLongLabel.set(longBusinessTagLabel(raw), row)
  }
  return BUSINESS_TAG_FALLBACK.map((label) => ({
    label,
    row: byLongLabel.get(label) ?? null,
  }))
}

function TagRowBar({ label, row }: { label: string; row: BudgetComparisonItem | null }) {
  const budget = row?.amount ?? 0
  const spent = row?.spent ?? 0
  const currency = row?.currency ?? 'HKD'
  const filled =
    budget > 0 ? Math.min(SEGMENTS_PER_ROW, Math.round((spent / budget) * SEGMENTS_PER_ROW)) : 0
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex flex-col gap-0.5">
        <span className="text-xs font-medium text-foreground">{label}</span>
        {row && budget > 0 ? (
          <span className="text-[11px] tabular-nums text-muted-foreground">
            {formatCurrency(spent, currency)} / {formatCurrency(budget, currency)}
          </span>
        ) : (
          <span className="text-[11px] text-muted-foreground">未设置</span>
        )}
      </div>
      <div
        className="flex gap-px"
        role="img"
        aria-label={
          row && budget > 0
            ? `${label}: ${((spent / budget) * 100).toFixed(0)} percent of budget`
            : `${label}: no budget`
        }
      >
        {Array.from({ length: SEGMENTS_PER_ROW }, (_, i) => (
          <span
            key={`${label}-seg-${i}`}
            className={cn(
              'h-2 min-w-0 flex-1 rounded-[1px]',
              budget > 0 && i < filled ? segmentGreenClass(i, filled) : 'bg-zinc-100'
            )}
          />
        ))}
      </div>
    </div>
  )
}

export function MonthlyBudgetUsageCard() {
  const month = getCurrentBudgetMonthValue()
  const { data, isLoading, isError } = useBudgetComparisonBudgetsComparisonGet({
    period_type: 'month',
    period_value: month,
    scope_family: 'tag',
  })

  const items = data?.items ?? []
  const budget = data?.total_budget ?? 0
  const spent = data?.total_spent ?? 0
  const currency = items.find((i) => i.scope_type === 'tag')?.currency ?? 'HKD'
  const rows = tagRowSlots(items)

  return (
    <Card>
      <CardHeader>
        <CardTitle>Monthly Budget Usage</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {isLoading ? (
          <Skeleton className="h-28 w-full rounded-md" />
        ) : isError ? (
          <p className="text-sm text-muted-foreground">Could not load budget comparison.</p>
        ) : budget <= 0 && spent <= 0 ? (
          <div className="flex flex-col gap-3 rounded-xl border border-dashed p-4">
            <p className="text-sm text-muted-foreground [text-wrap:pretty]">
              No tag budgets for this month. Add tag targets under Budgeting to see usage here.
            </p>
            <Button variant="outline" size="sm" className="h-10" asChild>
              <Link to="/budgeting">Open budgeting</Link>
            </Button>
          </div>
        ) : budget <= 0 && spent > 0 ? (
          <div className="flex flex-col gap-2">
            <p className="text-sm font-medium tabular-nums">
              {formatCurrency(spent, currency)}{' '}
              <span className="font-normal text-muted-foreground">spent</span>
            </p>
            <p className="text-xs text-muted-foreground [text-wrap:pretty]">
              Spending is showing, but there is no tag budget total for this month to compare
              against.
            </p>
            <Button variant="outline" size="sm" className="h-10" asChild>
              <Link to="/budgeting">Set a budget</Link>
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
            <div className="flex flex-col gap-5">
              {rows.map(({ label, row }) => (
                <TagRowBar key={label} label={label} row={row} />
              ))}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}
