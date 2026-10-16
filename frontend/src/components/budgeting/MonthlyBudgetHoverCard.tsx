import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { Button } from '@/components/ui/Button'
import { Link } from 'react-router'
import { setMonthlyBudgetChatHref } from './MonthlyPaceCard'
import { LinearGoalHealthStatus } from '@/components/goals/LinearGoalHealthStatus'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { VestrySelectionMenuShell } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { PieChartIcon, WalletCardsIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { BudgetForecastProgressChart } from './BudgetForecastProgressChart'
import { totalBudgetProgress } from './totalBudgetProgress'

export type MonthlyBudgetHoverSummary = {
  spent: number
  budget: number
  dailyBudget: number
  currency: string
  paceMarker: number
  pace: BudgetPlanResponse['pace']
  elapsedDays: number
  plan?: BudgetPlanResponse
}

/** The segments share one monthly amount basis; daily averages are separate. */
export function budgetHoverComposition(line: MonthlyBudgetHoverSummary) {
  const projected = line.pace.projected_month_end_amount
  const spent = Math.max(0, line.spent)
  const remainingSpend = projected == null ? null : Math.max(0, projected - spent)
  const remainingBudget = Math.max(0, line.budget - spent - (remainingSpend ?? 0))
  const total = spent + (remainingSpend ?? 0) + remainingBudget
  return { spent, remainingSpend, remainingBudget, total }
}

export function MonthlyBudgetHoverCard({
  id,
  open,
  line,
}: {
  id: string
  open: boolean
  line?: MonthlyBudgetHoverSummary
}) {
  return (
    <VestrySelectionMenuShell
      id={id}
      className={cn(
        'electron-no-drag pointer-events-auto absolute top-full left-1/2 z-50 mt-2 h-[29.25rem] w-[24rem] max-w-[calc(100vw-2rem)] -translate-x-1/2 p-[15px] font-sans text-[12px]',
        open ? 'block' : 'hidden'
      )}
    >
      <section aria-label="Monthly budget details" className="h-full">
        {line ? (
          <MonthlyBudgetDetails line={line} />
        ) : (
          <div className="flex h-full items-center justify-center">
            <Button asChild size="lg">
              <Link to={setMonthlyBudgetChatHref()}>Set your budget</Link>
            </Button>
          </div>
        )}
      </section>
    </VestrySelectionMenuShell>
  )
}

function MonthlyBudgetDetails({ line }: { line: MonthlyBudgetHoverSummary }) {
  const projected = line.pace.projected_month_end_amount
  const remaining = line.budget - line.spent
  const atRisk = line.pace.status === 'deficit' || (projected != null && projected > line.budget)
  const health =
    remaining < 0 ? 'critical' : atRisk ? 'at_risk' : projected == null ? 'unknown' : 'healthy'
  const composition = budgetHoverComposition(line)
  const segments = [
    { label: 'Total spent', amount: composition.spent, color: 'bg-amber-ink' },
    {
      label: 'Projected spend',
      amount: composition.remainingSpend,
      color: 'bg-rose-ink',
    },
    {
      label: projected == null ? 'Budget left' : 'Projected left',
      amount: composition.remainingBudget,
      color: 'bg-green-ink',
    },
  ]
  const moneyOptions = currencyMoneyOptions(line.currency)
  const money = (amount: number) => (
    <MoneyParts amount={amount} currency={line.currency} options={moneyOptions} />
  )

  return (
    <>
      <div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="flex items-center gap-2 text-[13px] font-medium text-foreground">
              <HugeiconsIcon
                icon={WalletCardsIcon}
                size={17}
                strokeWidth={1.7}
                className="text-muted-foreground"
              />
              Budget
            </h3>
            <LinearGoalHealthStatus health={health} />
          </div>
          <div
            className={cn(
              'budget-progress-palette mt-5 grid grid-cols-2 gap-4',
              OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME
            )}
          >
            <div className="min-w-0">
              <p className="mb-2 flex items-center gap-1 text-[12px] font-medium text-muted-foreground">
                <span className="budget-progress-key" data-series="budget" aria-hidden="true" />
                Budget
              </p>
              <p
                className="vestry-type-money text-foreground"
                title={moneyDisplayString(line.budget, line.currency, moneyOptions)}
              >
                <MoneyParts amount={line.budget} currency={line.currency} options={moneyOptions} />
              </p>
            </div>
            <div className="min-w-0">
              <p className="mb-2 flex items-center gap-1 text-[12px] font-medium text-muted-foreground">
                <span className="budget-progress-key" data-series="projected" aria-hidden="true" />
                Projection
              </p>
              <p
                className="vestry-type-money text-foreground"
                title={
                  projected == null
                    ? undefined
                    : moneyDisplayString(projected, line.currency, moneyOptions)
                }
              >
                {projected == null ? (
                  '—'
                ) : (
                  <MoneyParts amount={projected} currency={line.currency} options={moneyOptions} />
                )}
              </p>
            </div>
          </div>
        </div>
      </div>
      {line.plan && (
        <BudgetForecastProgressChart
          plan={{ ...line.plan, currency: line.currency }}
          category={{
            category_id: 'total',
            category_name: 'Total budget',
            allocated_amount: line.budget,
            spent: line.spent,
          }}
          forecast={totalBudgetProgress(line.plan)}
          summary="Monthly spending and projection"
          dailyAverage={line.elapsedDays > 0 ? line.spent / line.elapsedDays : null}
          legendPosition="none"
          showTitle={false}
          showPercentiles={false}
        />
      )}
      <div className="mt-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="flex items-center gap-2 text-[13px] font-medium text-foreground">
            <HugeiconsIcon
              icon={PieChartIcon}
              size={16}
              strokeWidth={1.7}
              className="text-muted-foreground"
            />
            Overview
          </h4>
        </div>
        <p className="mt-3 text-muted-foreground">
          <span className="text-foreground">{money(line.spent)}</span> spent out of{' '}
          <span className="text-foreground">{money(line.budget)}</span> total
        </p>
        <div
          className="mt-4 flex h-1 gap-1.5 overflow-hidden rounded-full bg-muted/40"
          role="img"
          aria-label={segments
            .filter((segment) => segment.amount != null)
            .map(
              (segment) =>
                `${segment.label}: ${moneyDisplayString(segment.amount ?? 0, line.currency, moneyOptions)}`
            )
            .join('; ')}
        >
          {segments.map((segment) =>
            segment.amount != null && segment.amount > 0 ? (
              <span
                key={segment.label}
                className={cn('min-w-0 rounded-full', segment.color)}
                style={{ flex: `${segment.amount} 1 0%` }}
              />
            ) : null
          )}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-[11px] text-muted-foreground">
          {segments.map((segment) => (
            <span key={segment.label} className="inline-flex items-center gap-1.5">
              <span className={cn('size-2 shrink-0 rounded-full', segment.color)} />
              {segment.label}
              {segment.amount == null ? ' · unavailable' : ''}
            </span>
          ))}
        </div>
      </div>
    </>
  )
}
