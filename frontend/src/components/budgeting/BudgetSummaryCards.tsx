import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { cn, formatCurrency } from '@/lib/utils'

type BudgetSummaryCardsProps = {
  budget: number
  spent: number
  remaining: number
  utilizationPct: number
  currency: string
  periodLabel: string
  /** Explains how the headline Budget amount is derived (month vs template rollup). */
  budgetFooter?: string
}

function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`
}

export function BudgetSummaryCards({
  budget,
  spent,
  remaining,
  utilizationPct,
  currency,
  periodLabel,
  budgetFooter = 'Saved monthly targets',
}: BudgetSummaryCardsProps) {
  const cards = [
    {
      title: 'Budget',
      value: formatCurrency(budget, currency, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }),
      footer: budgetFooter,
      className: 'text-foreground',
    },
    {
      title: 'Spent',
      value: formatCurrency(spent, currency, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }),
      footer: 'Budget-tracked spending',
      className: 'text-foreground',
    },
    {
      title: 'Remaining',
      value: formatCurrency(remaining, currency, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }),
      footer: remaining < 0 ? 'Over budget' : 'Available to allocate',
      className: remaining < 0 ? 'text-red-ink' : 'text-emerald-ink',
    },
    {
      title: 'Utilization',
      value: formatPercent(utilizationPct),
      footer: utilizationPct >= 100 ? 'Budget fully used' : 'Current run rate',
      className: utilizationPct >= 100 ? 'text-red-ink' : 'text-foreground',
    },
  ] as const

  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      {cards.map((card) => (
        <Card key={card.title} className="border-border/70 shadow-none">
          <CardHeader className="gap-2 pb-3">
            <CardDescription>{periodLabel}</CardDescription>
            <CardTitle className="text-sm font-medium tracking-tight text-strong">
              {card.title}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <div className={cn('text-2xl font-light tracking-tight tabular-nums', card.className)}>
              {card.value}
            </div>
          </CardContent>
          <CardFooter className="pt-0 text-xs text-muted-foreground">{card.footer}</CardFooter>
        </Card>
      ))}
    </div>
  )
}
