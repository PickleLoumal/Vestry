import { MetricCard } from '@/components/ui/MetricCard'
import { cn, formatCurrency } from '@/lib/utils'

function getNetTone(netTotal: number | null): 'positive' | 'negative' | 'neutral' {
  if (netTotal == null || netTotal === 0) return 'neutral'
  return netTotal > 0 ? 'positive' : 'negative'
}

function SummaryCard({
  label,
  meta,
  value,
  tone = 'neutral',
}: {
  label: string
  meta?: string
  value: string
  tone?: 'neutral' | 'positive' | 'negative'
}) {
  return (
    <MetricCard label={label} meta={meta} contentClassName="flex h-[96px] items-center p-4">
      <p
        className={cn(
          'min-w-0 truncate text-4xl font-light leading-none tabular-nums tracking-tight text-foreground',
          tone === 'positive' && 'text-emerald-600',
          tone === 'negative' && 'text-red-600'
        )}
      >
        {value}
      </p>
    </MetricCard>
  )
}

export interface AccountsHeroSectionProps {
  reportingCurrency: string
  netTotal: number | null
  assetsTotal: number | null
  liabilitiesTotal: number | null
  includedMoneyAccounts: number
}

export function AccountsHeroSection({
  reportingCurrency,
  netTotal,
  assetsTotal,
  liabilitiesTotal,
  includedMoneyAccounts,
}: AccountsHeroSectionProps) {
  const netTone = getNetTone(netTotal)
  const formatMoney = (value: number) =>
    formatCurrency(value, reportingCurrency, { minimumFractionDigits: 0, maximumFractionDigits: 0 })
  const netValue = netTotal == null ? '—' : formatMoney(netTotal)
  const assetValue = assetsTotal == null ? '—' : formatMoney(assetsTotal)
  const liabilityMagnitude = liabilitiesTotal == null ? null : Math.abs(liabilitiesTotal)
  const liabilityValue = liabilityMagnitude == null ? '—' : formatMoney(liabilityMagnitude)

  return (
    <section
      aria-label="Accounts summary"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-3"
    >
      <SummaryCard
        label="Net position"
        meta={`${includedMoneyAccounts} in totals`}
        value={netValue}
        tone={netTone}
      />

      <SummaryCard label="Assets" value={assetValue} />

      <SummaryCard
        label="Liabilities"
        value={liabilityValue}
        tone={liabilityMagnitude && liabilityMagnitude > 0 ? 'negative' : 'neutral'}
      />
    </section>
  )
}
