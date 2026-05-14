import { cn, formatCurrency } from '@/lib/utils'

/**
 * Compact horizontal KPI tile rendered inline in the hero band.
 *
 * Layout mirrors the reference: tiny label on top, large tabular-nums value,
 * optional sub-progress strip showing progress toward an upper bound.
 */
function HeroKpiTile({
  label,
  value,
  currencyCode,
  progress,
  tone = 'neutral',
}: {
  label: string
  value: string
  currencyCode?: string
  progress?: { current: number; total: number; currentLabel: string; totalLabel: string }
  tone?: 'neutral' | 'positive' | 'negative'
}) {
  const valueTone =
    tone === 'positive'
      ? 'text-emerald-700'
      : tone === 'negative'
        ? 'text-rose-600'
        : 'text-zinc-900'

  const ratio =
    progress && progress.total > 0
      ? Math.min(1, Math.max(0, progress.current / progress.total))
      : 0
  const pct = `${(ratio * 100).toFixed(0)}%`

  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-400">
        {label}
      </span>
      <div className="flex items-baseline gap-1.5">
        <span
          className={cn(
            'truncate text-[32px] font-light leading-none tabular-nums tracking-tight sm:text-[36px]',
            valueTone
          )}
        >
          {value}
        </span>
        {currencyCode ? (
          <span className="text-xs font-medium uppercase text-zinc-400">{currencyCode}</span>
        ) : null}
      </div>
      {progress ? (
        <div className="mt-2 flex flex-col gap-1.5">
          <div
            className="relative h-1 w-full overflow-hidden rounded-full bg-zinc-100"
            role="progressbar"
            aria-valuenow={progress.current}
            aria-valuemax={progress.total}
            aria-valuemin={0}
            aria-label={`${label} progress`}
          >
            <div
              className={cn(
                'absolute inset-y-0 left-0 rounded-full',
                tone === 'negative' ? 'bg-rose-500/80' : 'bg-zinc-900'
              )}
              style={{ width: pct }}
            />
            <div
              className={cn(
                'absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-white',
                tone === 'negative' ? 'bg-rose-600' : 'bg-zinc-900'
              )}
              style={{ left: pct }}
              aria-hidden
            />
          </div>
          <div className="flex items-center justify-between text-[10px] tabular-nums text-zinc-400">
            <span>{progress.currentLabel}</span>
            <span>{progress.totalLabel}</span>
          </div>
        </div>
      ) : null}
    </div>
  )
}

export interface AccountsHeroSectionProps {
  /** Display name of the active ledger (rendered as a soft subtitle). */
  ledgerName: string
  reportingCurrency: string
  netTotal: number | null
  assetsTotal: number | null
  liabilitiesTotal: number | null
  /** True when at least one asset/liability account is denominated outside reporting currency. */
  mixedCurrency: boolean
  /** Number of asset/liability accounts that contribute to the totals shown above. */
  includedMoneyAccounts: number
}

/**
 * Top hero band: page title on the left, three inline KPI tiles on the right.
 *
 * The three tiles intentionally read as a sentence — Net position is the
 * headline, Assets/Liabilities tiles render their share of gross composition
 * as the progress strip, mirroring the "Daily spend / Daily revenue" pattern
 * from the reference layout.
 */
export function AccountsHeroSection({
  ledgerName,
  reportingCurrency,
  netTotal,
  assetsTotal,
  liabilitiesTotal,
  mixedCurrency,
  includedMoneyAccounts,
}: AccountsHeroSectionProps) {
  const hasNet = netTotal != null
  const netTone: 'positive' | 'negative' | 'neutral' = !hasNet
    ? 'neutral'
    : netTotal > 0
      ? 'positive'
      : netTotal < 0
        ? 'negative'
        : 'neutral'

  const gross = (assetsTotal ?? 0) + Math.abs(liabilitiesTotal ?? 0)
  const formatMoney = (value: number) =>
    formatCurrency(value, reportingCurrency, { minimumFractionDigits: 0, maximumFractionDigits: 0 })

  return (
    <section
      aria-label="Accounts hero"
      className="grid grid-cols-1 items-end gap-6 lg:grid-cols-12 lg:gap-8"
    >
      <div className="lg:col-span-4">
        <h1 className="text-[40px] font-light leading-[1.05] tracking-[-0.02em] text-zinc-900 sm:text-[44px]">
          Accounts
        </h1>
        <p className="mt-3 text-xs text-zinc-500">
          {ledgerName}
          <span className="text-zinc-300"> · </span>
          Reporting {reportingCurrency}
          <span className="text-zinc-300"> · </span>
          {includedMoneyAccounts} in totals
          {mixedCurrency ? (
            <>
              <span className="text-zinc-300"> · </span>
              <span className="font-medium text-zinc-700">Mixed currencies</span>
            </>
          ) : null}
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 sm:grid-cols-3 lg:col-span-8 lg:gap-8">
        <HeroKpiTile
          label="Net position"
          value={hasNet ? formatMoney(netTotal) : '—'}
          currencyCode={reportingCurrency}
          tone={netTone}
        />
        <HeroKpiTile
          label="Assets"
          value={assetsTotal != null ? formatMoney(assetsTotal) : '—'}
          currencyCode={reportingCurrency}
          progress={
            assetsTotal != null && gross > 0
              ? {
                  current: assetsTotal,
                  total: gross,
                  currentLabel: formatMoney(assetsTotal),
                  totalLabel: formatMoney(gross),
                }
              : undefined
          }
        />
        <HeroKpiTile
          label="Liabilities"
          value={liabilitiesTotal != null ? formatMoney(Math.abs(liabilitiesTotal)) : '—'}
          currencyCode={reportingCurrency}
          tone={liabilitiesTotal && liabilitiesTotal !== 0 ? 'negative' : 'neutral'}
          progress={
            liabilitiesTotal != null && gross > 0
              ? {
                  current: Math.abs(liabilitiesTotal),
                  total: gross,
                  currentLabel: formatMoney(Math.abs(liabilitiesTotal)),
                  totalLabel: formatMoney(gross),
                }
              : undefined
          }
        />
      </div>
    </section>
  )
}
