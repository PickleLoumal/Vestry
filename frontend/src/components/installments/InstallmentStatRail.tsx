import { MoneyParts } from '@/components/common/MoneyParts'
import {
  type ConvertedMoneySummary,
  summarizeConvertedMoney,
} from '@/components/subscriptions/currency'
import { OVERVIEW_KPI_GRID_CLASS_NAME, OverviewKpiCard } from '@/components/ui/OverviewKpiCard'
import type { InstallmentResponse, MarketQuote } from '@/shared/api/generated/model'
import { Calendar03Icon, InvoiceIcon, RepeatIcon, TaskDone01Icon } from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'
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
  icon: IconSvgElement
  value: ReactNode
}

function KpiCard({ label, icon, value }: KpiCardProps) {
  return (
    <OverviewKpiCard label={label} titleIcon={icon}>
      <p className="vestry-type-money min-w-0 truncate text-foreground">{value}</p>
      <div className="min-h-4" aria-hidden />
    </OverviewKpiCard>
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
    <section aria-label="Installment overview" className={OVERVIEW_KPI_GRID_CLASS_NAME}>
      <KpiCard
        label="Monthly equivalent"
        icon={RepeatIcon}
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
        icon={InvoiceIcon}
        value={
          <SummaryMoney
            summary={outstanding}
            currency={baseCurrency}
            fractionDigits={fractionDigits}
          />
        }
      />
      <KpiCard label="Active plans" icon={TaskDone01Icon} value={String(active.length)} />
      <KpiCard label="Due in 7 days" icon={Calendar03Icon} value={String(dueIn7.length)} />
    </section>
  )
}
