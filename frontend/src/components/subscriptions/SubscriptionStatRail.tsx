import { MoneyParts } from '@/components/common/MoneyParts'
import { OVERVIEW_KPI_GRID_CLASS_NAME, OverviewKpiCard } from '@/components/ui/OverviewKpiCard'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { Calendar03Icon, RepeatIcon, TaskDone01Icon } from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'
import type { ReactNode } from 'react'
import { type ConvertedMoneySummary, summarizeConvertedSubscriptionPeriod } from './currency'
import { collectUpcomingBills } from './utils'

interface SubscriptionStatRailProps {
  subscriptions: SubscriptionResponse[]
  baseCurrency: string
  fxRates?: MarketQuote[]
}

function Kpi({ label, icon, value }: { label: string; icon: IconSvgElement; value: ReactNode }) {
  return (
    <OverviewKpiCard label={label} titleIcon={icon}>
      <div className="vestry-type-money min-w-0 truncate text-zinc-900">{value}</div>
      <div className="min-h-4" aria-hidden />
    </OverviewKpiCard>
  )
}

function SummaryMoney({ summary, currency }: { summary: ConvertedMoneySummary; currency: string }) {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return <>FX pending</>

  const isPartial = summary.convertedCount !== summary.totalCount
  return (
    <span className="inline-flex items-baseline gap-1">
      <MoneyParts
        amount={summary.amount}
        currency={currency}
        options={{ minimumFractionDigits: 0, maximumFractionDigits: 0 }}
      />
      {isPartial ? <span aria-label="Partial FX conversion">+</span> : null}
    </span>
  )
}

export function SubscriptionStatRail({
  subscriptions,
  baseCurrency,
  fxRates,
}: SubscriptionStatRailProps) {
  const active = subscriptions.filter((sub) => sub.active)

  const monthlyBurn = summarizeConvertedSubscriptionPeriod(active, baseCurrency, fxRates, 'monthly')
  const yearlyCommitment = summarizeConvertedSubscriptionPeriod(
    active,
    baseCurrency,
    fxRates,
    'yearly'
  )
  const upcoming7d = collectUpcomingBills(active, 7)

  return (
    <section aria-label="Subscription overview" className={OVERVIEW_KPI_GRID_CLASS_NAME}>
      <Kpi
        label="Monthly burn"
        icon={RepeatIcon}
        value={<SummaryMoney summary={monthlyBurn} currency={baseCurrency} />}
      />
      <Kpi
        label="Annualized"
        icon={Calendar03Icon}
        value={<SummaryMoney summary={yearlyCommitment} currency={baseCurrency} />}
      />
      <Kpi label="Active" icon={TaskDone01Icon} value={String(active.length)} />
      <Kpi label="Due in 7 days" icon={Calendar03Icon} value={String(upcoming7d.length)} />
    </section>
  )
}
