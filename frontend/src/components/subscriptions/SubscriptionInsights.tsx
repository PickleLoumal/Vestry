import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { useMemo } from 'react'
import { convertMoneyAmount } from './currency'
import { type MonthlyBurnPoint, useMonthlyBurnSeries } from './ledger'
import { FREQUENCY_LABEL, formatMoney, normalizeMonthlyAmount } from './utils'

interface SubscriptionInsightsProps {
  subscriptions: SubscriptionResponse[]
  /** Display currency for aggregates that mix currencies. Defaults to the ledger reporting currency. */
  baseCurrency?: string
  fxRates?: MarketQuote[]
}

/* ────────────────────────── shared chart shell ────────────────────────── */

function PanelShell({
  label,
  meta,
  children,
}: {
  label: string
  meta?: string
  children: React.ReactNode
}) {
  return (
    <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex h-[29px] w-full items-center justify-between px-1">
        <span className="text-xs font-normal text-muted-foreground">{label}</span>
        {meta && <span className="text-[11px] tabular-nums text-muted-foreground/70">{meta}</span>}
      </div>
      <Card className="overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
        <CardContent className="flex h-[280px] min-h-0 flex-col p-5">{children}</CardContent>
      </Card>
    </Card>
  )
}

/* ────────────────────────── 1. Cadence mix → clean donut ────────────────────────── */

interface CadenceSlice {
  frequency: string
  label: string
  amount: number
  pct: number
  count: number
  color: string
}

interface CadenceMixResult {
  activeCount: number
  missingCurrencies: string[]
  slices: CadenceSlice[]
}

const CADENCE_PALETTE: Record<string, string> = {
  monthly: '#18181b', // zinc-900
  quarterly: '#71717a', // zinc-500
  yearly: '#d4d4d8', // zinc-300
  weekly: '#3f3f46', // zinc-700
}

const CADENCE_FALLBACK = '#a1a1aa' // zinc-400

function buildCadenceMix(
  subs: SubscriptionResponse[],
  baseCurrency: string,
  fxRates: MarketQuote[] | undefined
): CadenceMixResult {
  const buckets = new Map<string, { amount: number; count: number }>()
  const missingCurrencies = new Set<string>()
  let activeCount = 0
  let total = 0

  for (const sub of subs) {
    if (!sub.active) continue
    activeCount += 1
    const m = convertMoneyAmount(normalizeMonthlyAmount(sub), sub.currency, baseCurrency, fxRates)
    if (m === null) {
      missingCurrencies.add(sub.currency)
      continue
    }
    total += m
    const b = buckets.get(sub.frequency) ?? { amount: 0, count: 0 }
    b.amount += m
    b.count += 1
    buckets.set(sub.frequency, b)
  }

  if (total === 0) {
    return {
      activeCount,
      missingCurrencies: Array.from(missingCurrencies).sort(),
      slices: [],
    }
  }

  return {
    activeCount,
    missingCurrencies: Array.from(missingCurrencies).sort(),
    slices: Array.from(buckets.entries())
      .map(([freq, b]) => ({
        frequency: freq,
        label: FREQUENCY_LABEL[freq] ?? freq,
        amount: b.amount,
        pct: b.amount / total,
        count: b.count,
        color: CADENCE_PALETTE[freq] ?? CADENCE_FALLBACK,
      }))
      .sort((a, b) => b.amount - a.amount),
  }
}

function CadenceMixPanel({
  subscriptions,
  baseCurrency,
  fxRates,
}: {
  subscriptions: SubscriptionResponse[]
  baseCurrency: string
  fxRates?: MarketQuote[]
}) {
  const { activeCount, missingCurrencies, slices } = useMemo(
    () => buildCadenceMix(subscriptions, baseCurrency, fxRates),
    [subscriptions, baseCurrency, fxRates]
  )
  const totalMonthly = slices.reduce((sum, s) => sum + s.amount, 0)
  const totalCount = slices.reduce((sum, s) => sum + s.count, 0)
  const meta =
    missingCurrencies.length > 0
      ? `${activeCount} active · ${missingCurrencies.join('/')} FX pending`
      : `${totalCount} active`

  if (slices.length === 0) {
    return (
      <PanelShell label="Cadence mix">
        <EmptyChart
          copy={
            activeCount > 0
              ? 'FX rates are still pending for active subscriptions.'
              : 'No active subscriptions to chart.'
          }
        />
      </PanelShell>
    )
  }

  return (
    <PanelShell label="Cadence mix" meta={meta}>
      <div className="flex flex-1 items-center gap-6">
        {/* Donut */}
        <div className="relative shrink-0">
          <DonutChart slices={slices} size={140} stroke={14} />
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
            <span className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground/70">
              per month
            </span>
            <span className="mt-0.5 text-lg font-light tabular-nums tracking-tight text-foreground">
              {formatMoney(totalMonthly, baseCurrency)}
            </span>
          </div>
        </div>

        {/* Legend */}
        <ul className="flex flex-1 flex-col gap-2.5">
          {slices.map((slice) => (
            <li key={slice.frequency} className="flex flex-col gap-1 text-[12px]">
              <div className="flex items-center justify-between gap-3">
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{ background: slice.color }}
                    aria-hidden
                  />
                  <span className="truncate text-foreground">{slice.label}</span>
                </span>
                <span className="shrink-0 tabular-nums text-muted-foreground/70">
                  {(slice.pct * 100).toFixed(0)}%
                </span>
              </div>
              <div className="flex items-baseline justify-between pl-4 text-[11px] tabular-nums text-muted-foreground">
                <span>
                  {slice.count} {slice.count === 1 ? 'item' : 'items'}
                </span>
                <span>{formatMoney(slice.amount, baseCurrency)}</span>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </PanelShell>
  )
}

function DonutChart({
  slices,
  size,
  stroke,
}: {
  slices: CadenceSlice[]
  size: number
  stroke: number
}) {
  const radius = (size - stroke) / 2
  const circumference = 2 * Math.PI * radius
  const cx = size / 2
  const cy = size / 2

  let offset = 0
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      role="img"
      aria-label="Cadence distribution"
    >
      {/* Track */}
      <circle cx={cx} cy={cy} r={radius} fill="none" stroke="#f4f4f5" strokeWidth={stroke} />
      {/* Slices */}
      <g transform={`rotate(-90 ${cx} ${cy})`}>
        {slices.map((slice) => {
          const length = slice.pct * circumference
          const dasharray = `${length} ${circumference - length}`
          const el = (
            <circle
              key={slice.frequency}
              cx={cx}
              cy={cy}
              r={radius}
              fill="none"
              stroke={slice.color}
              strokeWidth={stroke}
              strokeDasharray={dasharray}
              strokeDashoffset={-offset}
              strokeLinecap="butt"
            />
          )
          offset += length
          return el
        })}
      </g>
    </svg>
  )
}

/* ────────────────────────── 2. 6-month spend trend (SVG bar chart) ────────────────────────── */

function MonthlyTrendPanel({ baseCurrency }: { baseCurrency: string }) {
  const { series, isLoading } = useMonthlyBurnSeries(6)

  const max = useMemo(() => series.reduce((m, p) => Math.max(m, p.amount), 0), [series])
  const avg = useMemo(() => {
    const populated = series.filter((p) => p.amount > 0)
    if (populated.length === 0) return 0
    return populated.reduce((sum, p) => sum + p.amount, 0) / populated.length
  }, [series])
  const last = series[series.length - 1]
  const prev = series[series.length - 2]
  const delta = last && prev && prev.amount > 0 ? (last.amount - prev.amount) / prev.amount : 0

  const meta = !isLoading && avg > 0 ? `avg ${formatMoney(avg, baseCurrency)}` : undefined

  return (
    <PanelShell label="Monthly spend · last 6 months" meta={meta}>
      {isLoading ? (
        <div className="flex flex-1 items-end gap-3 pb-6">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <Skeleton key={i} className="h-24 flex-1 rounded-sm bg-zinc-100" />
          ))}
        </div>
      ) : max === 0 ? (
        <EmptyChart copy="No matched ledger charges in the last 6 months." />
      ) : (
        <TrendChart series={series} max={max} avg={avg} delta={delta} baseCurrency={baseCurrency} />
      )}
    </PanelShell>
  )
}

function TrendChart({
  series,
  max,
  avg,
  delta,
  baseCurrency,
}: {
  series: MonthlyBurnPoint[]
  max: number
  avg: number
  delta: number
  baseCurrency: string
}) {
  const last = series[series.length - 1]
  const deltaPct = (delta * 100).toFixed(0)
  const deltaPositive = delta > 0
  const deltaIsZero = !Number.isFinite(delta) || Math.abs(delta) < 0.005
  const avgPct = max > 0 ? Math.min(100, Math.max(0, (avg / max) * 100)) : 0

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Headline */}
      <div className="flex items-baseline justify-between gap-3">
        <div className="flex items-baseline gap-2">
          <span className="text-2xl font-light tabular-nums tracking-tight text-foreground">
            {last ? formatMoney(last.amount, baseCurrency) : '—'}
          </span>
          <span className="text-[11px] uppercase tracking-[0.14em] text-muted-foreground/70">
            {last?.label}
          </span>
        </div>
        {!deltaIsZero && Number.isFinite(delta) && (
          <span
            className={cn(
              'rounded-sm px-1.5 py-0.5 text-[10px] font-medium tabular-nums',
              deltaPositive ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'
            )}
          >
            {deltaPositive ? '+' : ''}
            {deltaPct}% MoM
          </span>
        )}
      </div>

      {/* Fixed plot region to avoid overflow/cropping bugs */}
      <div className="mt-3 flex-1 min-h-0">
        <div className="relative h-full min-h-[150px]">
          {/* Plot area */}
          <div className="absolute inset-x-0 bottom-6 top-0 overflow-hidden">
            {avg > 0 && (
              <div
                className="pointer-events-none absolute inset-x-0 border-t border-dashed border-zinc-300"
                style={{ bottom: `${avgPct}%` }}
                aria-hidden
              />
            )}

            <div className="absolute inset-0 flex items-end gap-2">
              {series.map((point) => {
                const isLatest = point === last
                const rawPct = max > 0 ? (point.amount / max) * 100 : 0
                const barPct = point.amount > 0 ? Math.max(rawPct, 3) : 1.2

                return (
                  <div
                    key={point.month}
                    className="group relative flex h-full flex-1 items-end justify-center"
                  >
                    <div
                      className={cn(
                        'w-full max-w-[26px] rounded-t-[2px] transition-colors',
                        point.amount === 0
                          ? 'bg-zinc-100/90'
                          : isLatest
                            ? 'bg-zinc-900'
                            : 'bg-zinc-300 group-hover:bg-zinc-400'
                      )}
                      style={{ height: `${barPct}%` }}
                      title={`${point.label}: ${formatMoney(point.amount, baseCurrency)} · ${point.count} ${point.count === 1 ? 'charge' : 'charges'}`}
                    />
                  </div>
                )
              })}
            </div>
          </div>

          {/* X labels */}
          <div className="absolute inset-x-0 bottom-0 flex gap-2">
            {series.map((point) => {
              const isLatest = point === last
              return (
                <span
                  key={`${point.month}-label`}
                  className={cn(
                    'flex-1 text-center text-[9px] tabular-nums',
                    isLatest ? 'font-medium text-foreground' : 'text-muted-foreground/70'
                  )}
                >
                  {point.label}
                </span>
              )
            })}
          </div>
        </div>
      </div>
    </div>
  )
}

/* ────────────────────────── shared empty state ────────────────────────── */

function EmptyChart({ copy }: { copy: string }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center">
      <div className="h-px w-12 bg-zinc-200" aria-hidden />
      <p className="max-w-[220px] text-[11px] text-muted-foreground/70">{copy}</p>
    </div>
  )
}

/* ────────────────────────── public composition ────────────────────────── */

export function SubscriptionInsights({
  subscriptions,
  baseCurrency = 'HKD',
  fxRates,
}: SubscriptionInsightsProps) {
  return (
    <section aria-label="Subscription insights" className="grid items-start gap-4 lg:grid-cols-2">
      <CadenceMixPanel
        subscriptions={subscriptions}
        baseCurrency={baseCurrency}
        fxRates={fxRates}
      />
      <MonthlyTrendPanel baseCurrency={baseCurrency} />
    </section>
  )
}
