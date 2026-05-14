import { Card, CardContent } from '@/components/ui/Card'
import { cn, formatCurrency } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { useId, useMemo } from 'react'

/* ────────────────────────── ring chart primitive ────────────────────────── */

function Ring({ pct, tone = 'neutral' }: { pct: number; tone?: 'neutral' | 'asset' | 'liability' }) {
  const safePct = Math.min(100, Math.max(0, pct))
  const radius = 22
  const circumference = 2 * Math.PI * radius
  const dashOffset = circumference * (1 - safePct / 100)
  const stroke =
    tone === 'asset' ? '#10b981' : tone === 'liability' ? '#f43f5e' : '#27272a'

  return (
    <div className="relative inline-flex shrink-0 items-center justify-center">
      <svg width={56} height={56} viewBox="0 0 56 56" aria-hidden>
        <circle cx={28} cy={28} r={radius} fill="none" stroke="#e4e4e7" strokeWidth={4} />
        <circle
          cx={28}
          cy={28}
          r={radius}
          fill="none"
          stroke={stroke}
          strokeWidth={4}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          transform="rotate(-90 28 28)"
        />
      </svg>
      <span className="absolute text-[10px] font-medium tabular-nums text-zinc-700">
        {safePct.toFixed(0)}%
      </span>
    </div>
  )
}

/* ────────────────────────── reusable shell ────────────────────────── */

function StatTileShell({
  label,
  meta,
  children,
}: {
  label: string
  meta?: string
  children: React.ReactNode
}) {
  return (
    <Card className="h-full border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
      <div className="flex h-full flex-col">
        <div className="flex h-[29px] w-full items-center justify-between px-1">
          <span className="text-xs font-normal text-muted-foreground">{label}</span>
          {meta ? (
            <span className="text-[11px] tabular-nums text-muted-foreground/70">{meta}</span>
          ) : null}
        </div>
        <Card className="h-full border-zinc-200/80 bg-white shadow-sm">
          <CardContent className="flex h-[112px] flex-col justify-between p-4 sm:h-[116px]">
            {children}
          </CardContent>
        </Card>
      </div>
    </Card>
  )
}

/* ────────────────────────── currency mix bar chart ────────────────────────── */

function CurrencyMixBars({
  buckets,
  reportingCurrency,
}: {
  buckets: Array<{ code: string; weight: number }>
  reportingCurrency: string
}) {
  const max = Math.max(0, ...buckets.map((b) => b.weight))
  const titleId = useId()
  if (buckets.length === 0 || max <= 0) {
    return (
      <p className="text-xs text-zinc-400">No money accounts to mix.</p>
    )
  }
  return (
    <div className="flex h-full items-end justify-between gap-2" aria-labelledby={titleId}>
      <span id={titleId} className="sr-only">
        Currency mix across asset and liability accounts.
      </span>
      {buckets.slice(0, 6).map((bucket) => {
        const heightPct = (bucket.weight / max) * 100
        const isReporting = bucket.code === reportingCurrency
        return (
          <div
            key={bucket.code}
            className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1.5"
          >
            <div
              className={cn(
                'w-full max-w-[18px] rounded-sm',
                isReporting ? 'bg-zinc-900' : 'bg-zinc-300'
              )}
              style={{ height: `${Math.max(4, heightPct)}%` }}
            />
            <span
              className={cn(
                'text-[9px] font-medium tabular-nums tracking-wide uppercase',
                isReporting ? 'text-zinc-700' : 'text-zinc-400'
              )}
            >
              {bucket.code}
            </span>
          </div>
        )
      })}
    </div>
  )
}

/* ────────────────────────── main rail ────────────────────────── */

export interface AccountsLeftRailProps {
  accounts: AccountResponse[]
  reportingCurrency: string
  /** Total assets (already converted to reporting currency by Quant). */
  assetsTotal: number | null
  /** Total liabilities — same convention as assetsTotal (positive magnitude). */
  liabilitiesTotal: number | null
}

/**
 * Left rail with three vertically stacked stat tiles, mirroring the
 * three-card spine in the reference layout. Each tile pairs a single
 * dominant figure with a quiet visual (ring or sparkline-style bars).
 */
export function AccountsLeftRail({
  accounts,
  reportingCurrency,
  assetsTotal,
  liabilitiesTotal,
}: AccountsLeftRailProps) {
  const moneyAccounts = useMemo(
    () => accounts.filter((a) => a.type === 'asset' || a.type === 'liability'),
    [accounts]
  )

  const assetCount = useMemo(() => accounts.filter((a) => a.type === 'asset').length, [accounts])
  const liabCount = useMemo(
    () => accounts.filter((a) => a.type === 'liability').length,
    [accounts]
  )
  const moneyAccountTotal = moneyAccounts.length || 1

  /** Currency-weighted mix: gross balance per currency across asset+liability accounts. */
  const currencyBuckets = useMemo(() => {
    const map = new Map<string, number>()
    for (const acc of moneyAccounts) {
      const w = Math.abs(acc.current_balance)
      map.set(acc.currency_code, (map.get(acc.currency_code) ?? 0) + w)
    }
    return Array.from(map.entries())
      .map(([code, weight]) => ({ code, weight }))
      .sort((a, b) => b.weight - a.weight)
  }, [moneyAccounts])

  const formatMoney = (value: number) =>
    formatCurrency(value, reportingCurrency, { minimumFractionDigits: 0, maximumFractionDigits: 0 })

  const grossBase = (assetsTotal ?? 0) + Math.abs(liabilitiesTotal ?? 0)
  const assetSharePct =
    assetsTotal != null && grossBase > 0 ? (assetsTotal / grossBase) * 100 : 0
  const liabilitySharePct =
    liabilitiesTotal != null && grossBase > 0
      ? (Math.abs(liabilitiesTotal) / grossBase) * 100
      : 0

  return (
    <div className="flex h-full flex-col gap-4">
      {/* Tile 1 — Asset accounts */}
      <StatTileShell label="Asset accounts" meta={`${assetCount} of ${moneyAccountTotal}`}>
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 flex-col">
            <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-zinc-900">
              {assetsTotal != null ? formatMoney(assetsTotal) : '—'}
            </p>
            <p className="mt-1.5 text-[11px] text-zinc-500">{reportingCurrency} converted</p>
          </div>
          <Ring pct={assetSharePct} tone="asset" />
        </div>
      </StatTileShell>

      {/* Tile 2 — Liability accounts */}
      <StatTileShell label="Liability accounts" meta={`${liabCount} of ${moneyAccountTotal}`}>
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 flex-col">
            <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-zinc-900">
              {liabilitiesTotal != null ? formatMoney(Math.abs(liabilitiesTotal)) : '—'}
            </p>
            <p className="mt-1.5 text-[11px] text-zinc-500">Outstanding balances</p>
          </div>
          <Ring pct={liabilitySharePct} tone="liability" />
        </div>
      </StatTileShell>

      {/* Tile 3 — Currency mix */}
      <StatTileShell
        label="Currency mix"
        meta={`${currencyBuckets.length} ${currencyBuckets.length === 1 ? 'currency' : 'currencies'}`}
      >
        <CurrencyMixBars buckets={currencyBuckets} reportingCurrency={reportingCurrency} />
      </StatTileShell>
    </div>
  )
}
