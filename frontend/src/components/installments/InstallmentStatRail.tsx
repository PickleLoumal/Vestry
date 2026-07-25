import { MoneyParts } from '@/components/common/MoneyParts'
import {
  type ConvertedMoneySummary,
  summarizeConvertedMoney,
} from '@/components/subscriptions/currency'
import { MetricCard } from '@/components/ui/MetricCard'
import type { InstallmentResponse, MarketQuote } from '@/shared/api/generated/model'
import type { ReactNode } from 'react'
import { currencyMinorUnits } from './installmentPolicy'
import { collectDueWithin, normalizeMonthlyAmount, outstandingAmount } from './utils'

interface InstallmentStatRailProps {
  installments: InstallmentResponse[]
  baseCurrency: string
  fxRates?: MarketQuote[]
}

interface KpiCardProps {
  label: string
  value: ReactNode
}

function KpiCard({ label, value }: KpiCardProps) {
  return (
    <MetricCard layout="compact-kpi" label={label}>
      <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
        {value}
      </p>
    </MetricCard>
  )
}

function SummaryMoney({
  summary,
  currency,
  fractionDigits,
}: {
  summary: ConvertedMoneySummary
  currency: string
  fractionDigits: number
}) {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return <>FX pending</>

  const isPartial = summary.convertedCount !== summary.totalCount
  return (
    <span className="inline-flex items-baseline gap-1">
      <MoneyParts
        amount={summary.amount}
        currency={currency}
        options={{
          minimumFractionDigits: fractionDigits,
          maximumFractionDigits: fractionDigits,
        }}
      />
      {isPartial ? <span aria-label="Partial FX conversion">+</span> : null}
    </span>
  )
}

export function InstallmentStatRail({
  installments,
  baseCurrency,
  fxRates,
}: InstallmentStatRailProps) {
  const active = installments.filter((p) => (p.status ?? 'active') === 'active')

  const monthlyEquivalent = summarizeConvertedMoney(
    active,
    baseCurrency,
    fxRates,
    normalizeMonthlyAmount,
    (installment) => installment.currency
  )
  const outstanding = summarizeConvertedMoney(
    active,
    baseCurrency,
    fxRates,
    outstandingAmount,
    (installment) => installment.currency
  )

  const dueIn7 = collectDueWithin(active, 7)
  const fractionDigits = currencyMinorUnits(baseCurrency)

  return (
    <section
      aria-label="Installment overview"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <KpiCard
        label="Monthly equivalent"
        value={
          <SummaryMoney
            summary={monthlyEquivalent}
            currency={baseCurrency}
            fractionDigits={fractionDigits}
          />
        }
      />
      <KpiCard
        label="Outstanding"
        value={
          <SummaryMoney
            summary={outstanding}
            currency={baseCurrency}
            fractionDigits={fractionDigits}
          />
        }
      />
      <KpiCard label="Active plans" value={String(active.length)} />
      <KpiCard label="Due in 7 days" value={String(dueIn7.length)} />
    </section>
  )
}
