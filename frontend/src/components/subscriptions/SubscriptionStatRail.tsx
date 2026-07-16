import { MetricCard } from '@/components/ui/MetricCard'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { type ConvertedMoneySummary, summarizeConvertedSubscriptionPeriod } from './currency'
import { collectUpcomingBills, formatMoney } from './utils'

interface SubscriptionStatRailProps {
  subscriptions: SubscriptionResponse[]
  baseCurrency?: string
  fxRates?: MarketQuote[]
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <MetricCard layout="kpi" label={label}>
      <div className="truncate text-[28px] font-light leading-none tracking-tight tabular-nums text-zinc-900">
        {value}
      </div>
    </MetricCard>
  )
}

function formatSummaryAmount(summary: ConvertedMoneySummary, currency: string): string {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return 'FX pending'
  const suffix = summary.convertedCount === summary.totalCount ? '' : '+'
  return `${formatMoney(summary.amount, currency)}${suffix}`
}

/** Flat statement-style KPI band: 11px labels, light tabular figures, no cards. */
export function SubscriptionStatRail({
  subscriptions,
  baseCurrency = 'HKD',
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
      <Kpi label="Monthly burn" value={formatSummaryAmount(monthlyBurn, baseCurrency)} />
      <Kpi label="Annualized" value={formatSummaryAmount(yearlyCommitment, baseCurrency)} />
      <Kpi label="Active" value={String(active.length)} />
      <Kpi label="Due in 7 days" value={String(upcoming7d.length)} />
    </section>
  )
}
