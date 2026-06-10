import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import {
  type ConvertedMoneySummary,
  summarizeConvertedMoney,
  summarizeConvertedSubscriptionPeriod,
} from './currency'
import { collectUpcomingBills, formatMoney } from './utils'

interface SubscriptionStatRailProps {
  subscriptions: SubscriptionResponse[]
  baseCurrency?: string
  fxRates?: MarketQuote[]
}

function Kpi({ label, value, meta }: { label: string; value: string; meta: string }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] font-medium text-zinc-400">{label}</div>
      <div className="mt-2 truncate text-2xl font-light leading-none tracking-tight tabular-nums text-zinc-900">
        {value}
      </div>
      <div className="mt-2 truncate text-[11px] leading-snug text-zinc-400">{meta}</div>
    </div>
  )
}

function formatSummaryAmount(summary: ConvertedMoneySummary, currency: string): string {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return 'FX pending'
  const suffix = summary.convertedCount === summary.totalCount ? '' : '+'
  return `${formatMoney(summary.amount, currency)}${suffix}`
}

function appendFxPending(meta: string, summary: ConvertedMoneySummary): string {
  if (summary.missingCurrencies.length === 0) return meta
  return `${meta} · ${summary.missingCurrencies.join('/')} FX pending`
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
  const upcoming7dTotal = summarizeConvertedMoney(
    upcoming7d,
    baseCurrency,
    fxRates,
    (bill) => bill.subscription.amount,
    (bill) => bill.subscription.currency
  )

  const inactiveCount = subscriptions.length - active.length
  const activeMeta =
    inactiveCount > 0
      ? `${active.length} of ${subscriptions.length} · ${inactiveCount} paused`
      : `${active.length} active · all live`

  const dueMeta =
    upcoming7d.length === 0
      ? 'Calm week ahead · no bills'
      : `${formatSummaryAmount(upcoming7dTotal, baseCurrency)} clearing`

  return (
    <section
      aria-label="Subscription overview"
      className="grid grid-cols-2 gap-x-10 gap-y-8 lg:grid-cols-4"
    >
      <Kpi
        label="Monthly burn"
        value={formatSummaryAmount(monthlyBurn, baseCurrency)}
        meta={appendFxPending('Normalized across all cadences', monthlyBurn)}
      />
      <Kpi
        label="Annualized"
        value={formatSummaryAmount(yearlyCommitment, baseCurrency)}
        meta={appendFxPending('12-month forward commitment', yearlyCommitment)}
      />
      <Kpi label="Active" value={String(active.length)} meta={activeMeta} />
      <Kpi label="Due in 7 days" value={String(upcoming7d.length)} meta={dueMeta} />
    </section>
  )
}
