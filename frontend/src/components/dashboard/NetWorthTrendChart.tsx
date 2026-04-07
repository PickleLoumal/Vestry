import { ledgerPeriodToUtcMs } from '@/lib/livelineTime'
import { formatCurrency } from '@/lib/utils'
import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { type CandlePoint, Liveline, type LivelinePoint } from 'liveline'
import { useMemo, useState } from 'react'

export type TrendPeriod = '3m' | '6m' | '1y' | 'all'

export interface NetWorthTrendChartProps {
  data: MonthlySnapshot[] | null | undefined
  period?: TrendPeriod
  onPeriodChange?: (period: TrendPeriod) => void
  showPeriodSelector?: boolean
}

const PERIOD_LABELS: Record<TrendPeriod, string> = {
  '3m': '3 Months',
  '6m': '6 Months',
  '1y': '1 Year',
  all: 'All Time',
}

const PERIOD_MONTHS: Record<TrendPeriod, number> = {
  '3m': 3,
  '6m': 6,
  '1y': 12,
  all: Number.POSITIVE_INFINITY,
}

function snapshotsToLinePoints(rows: MonthlySnapshot[]): LivelinePoint[] {
  const sorted = [...rows].sort((a, b) => a.month.localeCompare(b.month))
  return sorted.map((r) => ({
    time: ledgerPeriodToUtcMs(`${r.month}-01`),
    value: r.net_worth,
  }))
}

function snapshotsToCandles(rows: MonthlySnapshot[]): CandlePoint[] {
  const sorted = [...rows].sort((a, b) => a.month.localeCompare(b.month))
  const out: CandlePoint[] = []
  for (let i = 0; i < sorted.length; i++) {
    const close = sorted[i].net_worth
    const open = i === 0 ? close : sorted[i - 1].net_worth
    out.push({
      time: ledgerPeriodToUtcMs(`${sorted[i].month}-01`),
      open,
      high: Math.max(open, close),
      low: Math.min(open, close),
      close,
    })
  }
  return out
}

export function NetWorthTrendChart({
  data,
  period: externalPeriod,
  onPeriodChange,
  showPeriodSelector = true,
}: NetWorthTrendChartProps) {
  const [internalPeriod, setInternalPeriod] = useState<TrendPeriod>('6m')
  const [chartMode, setChartMode] = useState<'line' | 'candle'>('line')

  const period = externalPeriod ?? internalPeriod
  const setPeriod = onPeriodChange ?? setInternalPeriod

  const filteredData = useMemo(() => {
    if (!data || data.length === 0) return []
    const months = PERIOD_MONTHS[period]
    if (months === Number.POSITIVE_INFINITY) return data
    return data.slice(-months)
  }, [data, period])

  const linePoints = useMemo(() => snapshotsToLinePoints(filteredData), [filteredData])
  const candles = useMemo(() => snapshotsToCandles(filteredData), [filteredData])
  const lastValue = linePoints.length ? linePoints[linePoints.length - 1].value : 0

  if (!data || data.length === 0) {
    return (
      <div className="flex h-full items-center justify-center font-mono text-xs tracking-widest text-zinc-300 uppercase">
        No Trend Data
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      {showPeriodSelector && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap gap-6">
            {(Object.keys(PERIOD_LABELS) as TrendPeriod[]).map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setPeriod(p)}
                disabled={PERIOD_MONTHS[p] > data.length && p !== 'all'}
                className={`text-[10px] font-mono tracking-widest uppercase transition-colors ${
                  period === p
                    ? 'border-b border-zinc-900 text-zinc-900'
                    : 'text-zinc-400 hover:text-zinc-600 disabled:cursor-not-allowed disabled:opacity-30'
                }`}
              >
                {PERIOD_LABELS[p]}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="relative min-h-[220px] flex-1">
        {linePoints.length === 0 ? (
          <div className="flex h-full items-center justify-center text-sm text-zinc-400">
            No points in this range
          </div>
        ) : (
          <Liveline
            className="h-full min-h-[220px] w-full"
            theme="light"
            color="#18181b"
            mode={chartMode}
            onModeChange={setChartMode}
            data={linePoints}
            value={lastValue}
            candles={candles.length > 0 ? candles : undefined}
            grid
            scrub
            badge={false}
            momentum={false}
            fill
            emptyText="No trend data"
            formatValue={(v) => formatCurrency(v)}
            formatTime={(t) => {
              const d = new Date(t)
              return d.toLocaleDateString('en-HK', { month: 'short', year: 'numeric' })
            }}
          />
        )}
      </div>
    </div>
  )
}
