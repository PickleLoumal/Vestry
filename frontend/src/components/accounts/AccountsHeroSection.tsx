import { Card, CardContent } from '@/components/ui/Card'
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
    <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex h-[29px] items-center justify-between gap-3 px-1">
        <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">{label}</span>
        {meta ? (
          <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground/70">{meta}</span>
        ) : null}
      </div>
      <Card className="relative overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
        <CardContent className="flex h-[96px] items-center p-4">
          <p
            className={cn(
              'min-w-0 truncate text-4xl font-light leading-none tabular-nums tracking-tight text-foreground',
              tone === 'positive' && 'text-emerald-600',
              tone === 'negative' && 'text-red-600'
            )}
          >
            {value}
          </p>
        </CardContent>
      </Card>
    </Card>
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
