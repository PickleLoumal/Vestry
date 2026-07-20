import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import type { ReactNode } from 'react'
import { currencyMinorUnits } from './installmentPolicy'
import { collectDueWithin, normalizeMonthlyAmount, outstandingAmount } from './utils'

interface InstallmentStatRailProps {
  installments: InstallmentResponse[]
  baseCurrency: string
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

export function InstallmentStatRail({ installments, baseCurrency }: InstallmentStatRailProps) {
  const active = installments.filter((p) => (p.status ?? 'active') === 'active')

  const monthlyEquivalent = active.reduce((sum, p) => sum + normalizeMonthlyAmount(p), 0)
  const outstanding = active.reduce((sum, p) => sum + outstandingAmount(p), 0)

  const dueIn7 = collectDueWithin(active, 7)
  const fractionDigits = currencyMinorUnits(baseCurrency)
  const moneyOptions = {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }

  return (
    <section
      aria-label="Installment overview"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <KpiCard
        label="Monthly equivalent"
        value={
          <MoneyParts amount={monthlyEquivalent} currency={baseCurrency} options={moneyOptions} />
        }
      />
      <KpiCard
        label="Outstanding"
        value={<MoneyParts amount={outstanding} currency={baseCurrency} options={moneyOptions} />}
      />
      <KpiCard label="Active plans" value={String(active.length)} />
      <KpiCard label="Due in 7 days" value={String(dueIn7.length)} />
    </section>
  )
}
