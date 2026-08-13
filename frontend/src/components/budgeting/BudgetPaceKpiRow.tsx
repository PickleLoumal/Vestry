import { MoneyParts } from '@/components/common/MoneyParts'
import { OverviewKpiCard } from '@/components/ui/OverviewKpiCard'
import { cn } from '@/lib/utils'
import type { BudgetPlanPace, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import {
  Alert02Icon,
  Analytics01Icon,
  Calendar03Icon,
  ChartAverageIcon,
} from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'
import type { ReactNode } from 'react'

const KPI_MONEY_OPTS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

function formatOneDecimalPercent(value: number): string {
  if (!Number.isFinite(value)) return '0.0%'
  return `${Math.abs(value).toFixed(1)}%`
}

function riskBandPillClass(band: NonNullable<BudgetPlanPace['historical_risk_band']>): string {
  if (band === 'critical' || band === 'high') {
    return 'bg-red-50 text-red-700'
  }
  return 'bg-zinc-100 text-zinc-600'
}

function getPaceRiskBandLabel(pace: BudgetPlanPace): string | null {
  if (!pace.historical_risk_band || pace.historical_risk_pct == null) return null
  const labels: Record<string, string> = {
    low: 'Low risk',
    watch: 'Watch risk',
    high: 'High risk',
    critical: 'Critical risk',
  }
  return labels[pace.historical_risk_band] ?? null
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
  const ratio = `${pace.headroom_ratio.toFixed(2)}×`
  return {
    amount: dailyBudgetAmount,
    ratioLabel: `${ratio} ${pace.headroom_ratio >= 1 ? 'headroom' : 'coverage'}`,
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
  const rangeLower = pace.historical_projected_p25_amount
  const rangeUpper = pace.historical_projected_p75_amount
  const hasRange = rangeLower != null && rangeUpper != null
  const dailyAvailable = getPaceDailyAvailableMeta(pace, plan.daily_budget_amount)
  const hasRisk = pace.historical_risk_pct != null
  const riskBandLabel = getPaceRiskBandLabel(pace)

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
          hint: 'by month end',
        }
      : null,
    hasRange
      ? {
          key: 'range',
          label: 'Likely range',
          icon: ChartAverageIcon,
          value: (
            <span className="inline-flex max-w-full flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
              <MoneyParts amount={rangeLower} currency={plan.currency} options={KPI_MONEY_OPTS} />
              <span className="text-zinc-400">–</span>
              <MoneyParts amount={rangeUpper} currency={plan.currency} options={KPI_MONEY_OPTS} />
            </span>
          ),
        }
      : null,
    dailyAvailable
      ? {
          key: 'daily',
          label: 'Daily available',
          icon: Calendar03Icon,
          value: (
            <span className="inline-flex max-w-full flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
              <MoneyParts
                amount={dailyAvailable.amount}
                currency={plan.currency}
                options={KPI_MONEY_OPTS}
              />
              <span className="text-[13px] font-normal text-zinc-400">/day</span>
            </span>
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
          hint:
            riskBandLabel && pace.historical_risk_band ? (
              <span
                className={cn(
                  'inline-flex rounded-md px-1.5 py-0.5 text-[11px] leading-none',
                  riskBandPillClass(pace.historical_risk_band)
                )}
              >
                {riskBandLabel}
              </span>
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
          <p className="vestry-type-money min-w-0 break-words text-foreground">{card.value}</p>
          <div className="flex min-h-5 min-w-0 items-end text-[11px] leading-snug text-zinc-500">
            {card.hint ?? <span aria-hidden>&nbsp;</span>}
          </div>
        </OverviewKpiCard>
      ))}
    </div>
  )
}
