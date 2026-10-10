import { MoneyParts } from '@/components/common/MoneyParts'
import { LinearGoalHealthStatus } from '@/components/goals/LinearGoalHealthStatus'
import { OverviewKpiCard, OverviewKpiValueRow } from '@/components/ui/OverviewKpiCard'
import { cn } from '@/lib/utils'
import type { BudgetPlanPace, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import {
  Alert02Icon,
  Analytics01Icon,
  Calendar03Icon,
  MoneyReceive01Icon,
  MoneySend01Icon,
} from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'
import type { ReactNode } from 'react'

const KPI_MONEY_OPTS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

function formatOneDecimalPercent(value: number): string {
  if (!Number.isFinite(value)) return '0.0%'
  return `${Math.abs(value).toFixed(1)}%`
}

function getPaceRiskHealth(
  band: NonNullable<BudgetPlanPace['historical_risk_band']>
): 'healthy' | 'at_risk' | 'critical' {
  if (band === 'low') return 'healthy'
  if (band === 'critical') return 'critical'
  return 'at_risk'
}

function getPaceDailyAvailableMeta(
  pace: BudgetPlanPace,
  dailyBudgetAmount: number
): { amount: number; ratioLabel: string | null } | null {
  if (pace.status === 'past' || pace.status === 'future' || pace.status === 'no_budget') {
    return null
  }
  if (pace.headroom_ratio == null) {
    return { amount: dailyBudgetAmount, ratioLabel: null }
  }
  return {
    amount: dailyBudgetAmount,
    ratioLabel: `${pace.headroom_ratio.toFixed(2)}×`,
  }
}

type PaceKpiCard = {
  key: string
  label: string
  icon: IconSvgElement
  value: ReactNode
  hint?: ReactNode
}

function buildPaceKpiCards(plan: BudgetPlanResponse): PaceKpiCard[] {
  const pace = plan.pace
  const projectedAmount =
    pace.projected_month_end_amount != null &&
    pace.status !== 'past' &&
    pace.status !== 'future' &&
    pace.status !== 'no_budget'
      ? pace.projected_month_end_amount
      : null
  const pacePosition =
    pace.status === 'reserve'
      ? {
          key: 'reserved',
          label: 'Reserved',
          icon: MoneyReceive01Icon,
          amount: pace.reserve_amount,
        }
      : pace.status === 'deficit'
        ? {
            key: 'deficit',
            label: 'Deficit',
            icon: MoneySend01Icon,
            amount: pace.deficit_amount,
          }
        : null
  const dailyAvailable = getPaceDailyAvailableMeta(pace, plan.daily_budget_amount)
  const hasRisk = pace.historical_risk_pct != null

  const cards: Array<PaceKpiCard | null> = [
    projectedAmount != null
      ? {
          key: 'projected',
          label: 'Projected',
          icon: Analytics01Icon,
          value: (
            <MoneyParts
              amount={projectedAmount}
              currency={plan.currency}
              options={KPI_MONEY_OPTS}
            />
          ),
        }
      : null,
    pacePosition
      ? {
          key: pacePosition.key,
          label: pacePosition.label,
          icon: pacePosition.icon,
          value: (
            <MoneyParts
              amount={pacePosition.amount}
              currency={plan.currency}
              options={KPI_MONEY_OPTS}
            />
          ),
        }
      : null,
    dailyAvailable
      ? {
          key: 'daily',
          label: 'Daily available',
          icon: Calendar03Icon,
          value: (
            <MoneyParts
              amount={dailyAvailable.amount}
              currency={plan.currency}
              options={KPI_MONEY_OPTS}
            />
          ),
          hint: dailyAvailable.ratioLabel,
        }
      : null,
    hasRisk
      ? {
          key: 'risk',
          label: 'Run-out risk',
          icon: Alert02Icon,
          value: formatOneDecimalPercent(pace.historical_risk_pct ?? 0),
          hint: pace.historical_risk_band ? (
            <LinearGoalHealthStatus health={getPaceRiskHealth(pace.historical_risk_band)} />
          ) : null,
        }
      : null,
  ]

  return cards.filter((card): card is PaceKpiCard => card != null)
}

export function BudgetPaceKpiRow({
  plan,
  className,
}: {
  plan: BudgetPlanResponse
  className?: string
}) {
  const cards = buildPaceKpiCards(plan)
  if (cards.length === 0) return null

  return (
    <div
      className={cn(
        'grid items-start gap-3',
        '[--vestry-type-money-line-height:24px] [--vestry-type-money-size:22px]',
        '[grid-template-columns:repeat(auto-fit,minmax(12.5rem,1fr))]',
        className
      )}
    >
      {cards.map((card) => (
        <OverviewKpiCard key={card.key} label={card.label} titleIcon={card.icon}>
          <OverviewKpiValueRow
            value={card.value}
            change={card.hint}
            changeClassName="text-muted-foreground"
          />
          <div className="min-h-4" aria-hidden />
        </OverviewKpiCard>
      ))}
    </div>
  )
}
