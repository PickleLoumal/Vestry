import { MetricCard } from '@/components/ui/MetricCard'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { collectDueWithin, formatMoney, normalizeMonthlyAmount, outstandingAmount } from './utils'

interface InstallmentStatRailProps {
  installments: InstallmentResponse[]
  baseCurrency?: string
}

interface KpiCardProps {
  label: string
  value: string
}

function KpiCard({ label, value }: KpiCardProps) {
  return (
    <MetricCard layout="kpi" label={label}>
      <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
        {value}
      </p>
    </MetricCard>
  )
}

export function InstallmentStatRail({
  installments,
  baseCurrency = 'HKD',
}: InstallmentStatRailProps) {
  const active = installments.filter((p) => (p.status ?? 'active') === 'active')

  const monthlyEquivalent = active.reduce((sum, p) => sum + normalizeMonthlyAmount(p), 0)
  const outstanding = active.reduce((sum, p) => sum + outstandingAmount(p), 0)

  const dueIn7 = collectDueWithin(active, 7)

  return (
    <section
      aria-label="Installment overview"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <KpiCard label="Monthly equivalent" value={formatMoney(monthlyEquivalent, baseCurrency)} />
      <KpiCard label="Outstanding" value={formatMoney(outstanding, baseCurrency)} />
      <KpiCard label="Active plans" value={String(active.length)} />
      <KpiCard label="Due in 7 days" value={String(dueIn7.length)} />
    </section>
  )
}
