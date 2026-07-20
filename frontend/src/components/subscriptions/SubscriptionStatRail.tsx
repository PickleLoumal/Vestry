import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import type { ReactNode } from 'react'
import { type ConvertedMoneySummary, summarizeConvertedSubscriptionPeriod } from './currency'
import { collectUpcomingBills } from './utils'

interface SubscriptionStatRailProps {
  subscriptions: SubscriptionResponse[]
  baseCurrency: string
  fxRates?: MarketQuote[]
}

function Kpi({ label, value }: { label: string; value: ReactNode }) {
  return (
    <MetricCard layout="compact-kpi" label={label}>
      <div className="truncate text-[28px] font-light leading-none tracking-tight tabular-nums text-zinc-900">
        {value}
      </div>
    </MetricCard>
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

/** Flat statement-style KPI band: 11px labels, light tabular figures, no cards. */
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
    <section
      aria-label="Subscription overview"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <Kpi
        label="Monthly burn"
        value={<SummaryMoney summary={monthlyBurn} currency={baseCurrency} />}
      />
      <Kpi
        label="Annualized"
        value={<SummaryMoney summary={yearlyCommitment} currency={baseCurrency} />}
      />
      <Kpi label="Active" value={String(active.length)} />
      <Kpi label="Due in 7 days" value={String(upcoming7d.length)} />
    </section>
  )
}
