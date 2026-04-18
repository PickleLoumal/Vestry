import { Card, CardContent } from '@/components/ui/Card'
import { cn } from '@/lib/utils'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { useMemo } from 'react'
import {
  FREQUENCY_LABEL,
  type PayoffPoint,
  computePayoffSchedule,
  formatMoney,
  getFrequency,
  normalizeMonthlyAmount,
} from './utils'

interface InstallmentInsightsProps {
  installments: InstallmentResponse[]
  /** Display currency for aggregates that mix currencies. Defaults to HKD (ledger base). */
  baseCurrency?: string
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
    <Card className="border-zinc-200/50 bg-[#F3F4F3] px-1.5 pb-1.5 pt-0 text-left shadow-none">
      <div className="flex h-[29px] w-full items-center justify-between px-1">
        <span className="text-xs font-normal text-muted-foreground">{label}</span>
        {meta && <span className="text-[11px] tabular-nums text-muted-foreground/70">{meta}</span>}
      </div>
      <Card className="overflow-hidden border-zinc-200/80 bg-white shadow-sm">
        <CardContent className="flex h-[280px] min-h-0 flex-col p-5">{children}</CardContent>
      </Card>
    </Card>
  )
}

/* ────────────────────────── 1. Cadence mix → donut ────────────────────────── */

interface CadenceSlice {
  frequency: string
  label: string
  amount: number
  pct: number
  count: number
  color: string
}

const CADENCE_PALETTE: Record<string, string> = {
  monthly: '#18181b', // zinc-900
  yearly: '#71717a', // zinc-500
  weekly: '#3f3f46', // zinc-700
}

const CADENCE_FALLBACK = '#a1a1aa' // zinc-400

function buildCadenceMix(plans: InstallmentResponse[]): CadenceSlice[] {
  const buckets = new Map<string, { amount: number; count: number }>()
  let total = 0

  for (const plan of plans) {
    if ((plan.status ?? 'active') !== 'active') continue
    const m = normalizeMonthlyAmount(plan)
    total += m
    const freq = getFrequency(plan)
    const b = buckets.get(freq) ?? { amount: 0, count: 0 }
    b.amount += m
    b.count += 1
    buckets.set(freq, b)
  }

  if (total === 0) return []

  return Array.from(buckets.entries())
    .map(([freq, b]) => ({
      frequency: freq,
      label: FREQUENCY_LABEL[freq] ?? freq,
      amount: b.amount,
      pct: b.amount / total,
      count: b.count,
      color: CADENCE_PALETTE[freq] ?? CADENCE_FALLBACK,
    }))
    .sort((a, b) => b.amount - a.amount)
}

function CadenceMixPanel({
  installments,
  baseCurrency,
}: {
  installments: InstallmentResponse[]
  baseCurrency: string
}) {
  const slices = useMemo(() => buildCadenceMix(installments), [installments])
  const totalMonthly = slices.reduce((sum, s) => sum + s.amount, 0)
  const totalCount = slices.reduce((sum, s) => sum + s.count, 0)

  if (slices.length === 0) {
    return (
      <PanelShell label="Cadence mix">
        <EmptyChart copy="No active plans to chart." />
      </PanelShell>
    )
  }

  return (
    <PanelShell label="Cadence mix" meta={`${totalCount} active`}>
      <div className="flex flex-1 items-center gap-6">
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
                  {slice.count} {slice.count === 1 ? 'plan' : 'plans'}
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
      <circle cx={cx} cy={cy} r={radius} fill="none" stroke="#f4f4f5" strokeWidth={stroke} />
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

/* ────────────────────────── 2. Payoff schedule → bar chart ────────────────────────── */

function PayoffSchedulePanel({
  installments,
  baseCurrency,
}: {
  installments: InstallmentResponse[]
  baseCurrency: string
}) {
  const series = useMemo(() => computePayoffSchedule(installments, 12), [installments])
  const max = useMemo(() => series.reduce((m, p) => Math.max(m, p.amount), 0), [series])
  const total = useMemo(() => series.reduce((sum, p) => sum + p.amount, 0), [series])
  const meta = total > 0 ? `next 12 mo · ${formatMoney(total, baseCurrency)}` : undefined

  return (
    <PanelShell label="Payoff schedule" meta={meta}>
      {max === 0 ? (
        <EmptyChart copy="No active plans projecting cash flow." />
      ) : (
        <PayoffChart series={series} max={max} baseCurrency={baseCurrency} />
      )}
    </PanelShell>
  )
}

function PayoffChart({
  series,
  max,
  baseCurrency,
}: {
  series: PayoffPoint[]
  max: number
  baseCurrency: string
}) {
  // Highlight the next month with a non-zero charge as the "imminent" month
  const firstNonZeroIdx = series.findIndex((p) => p.amount > 0)
  const peak = useMemo(
    () => series.reduce((p, c) => (c.amount > p.amount ? c : p), series[0]),
    [series]
  )
  const peakAmount = peak?.amount ?? 0

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Headline: peak month emphasis */}
      <div className="flex items-baseline justify-between gap-3">
        <div className="flex items-baseline gap-2">
          <span className="text-2xl font-light tabular-nums tracking-tight text-foreground">
            {formatMoney(peakAmount, baseCurrency)}
          </span>
          <span className="text-[11px] uppercase tracking-[0.14em] text-muted-foreground/70">
            peak {peak?.label ?? ''}
          </span>
        </div>
      </div>

      {/* Plot region */}
      <div className="mt-3 min-h-0 flex-1">
        <div className="relative h-full min-h-[150px]">
          <div className="absolute inset-x-0 bottom-6 top-0 overflow-hidden">
            <div className="absolute inset-0 flex items-end gap-1.5">
              {series.map((point, idx) => {
                const isImminent = idx === firstNonZeroIdx
                const rawPct = max > 0 ? (point.amount / max) * 100 : 0
                const barPct = point.amount > 0 ? Math.max(rawPct, 4) : 1.2

                return (
                  <div
                    key={point.month}
                    className="group relative flex h-full flex-1 items-end justify-center"
                  >
                    <div
                      className={cn(
                        'w-full max-w-[20px] rounded-t-[2px] transition-colors',
                        point.amount === 0
                          ? 'bg-zinc-100/90'
                          : isImminent
                            ? 'bg-zinc-900'
                            : 'bg-zinc-300 group-hover:bg-zinc-400'
                      )}
                      style={{ height: `${barPct}%` }}
                      title={
                        point.amount > 0
                          ? `${point.label}: ${formatMoney(point.amount, baseCurrency)} · ${point.count} ${point.count === 1 ? 'charge' : 'charges'}`
                          : `${point.label}: nothing scheduled`
                      }
                    />
                  </div>
                )
              })}
            </div>
          </div>

          {/* X labels — show every other month to avoid crowding */}
          <div className="absolute inset-x-0 bottom-0 flex gap-1.5">
            {series.map((point, idx) => {
              const isImminent = idx === firstNonZeroIdx
              const showLabel = idx % 2 === 0 || idx === series.length - 1 || isImminent
              return (
                <span
                  key={`${point.month}-label`}
                  className={cn(
                    'flex-1 text-center text-[9px] tabular-nums',
                    isImminent ? 'font-medium text-foreground' : 'text-muted-foreground/70'
                  )}
                >
                  {showLabel ? point.label : ''}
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

export function InstallmentInsights({
  installments,
  baseCurrency = 'HKD',
}: InstallmentInsightsProps) {
  return (
    <section aria-label="Installment insights" className="grid items-start gap-4 lg:grid-cols-2">
      <CadenceMixPanel installments={installments} baseCurrency={baseCurrency} />
      <PayoffSchedulePanel installments={installments} baseCurrency={baseCurrency} />
    </section>
  )
}
