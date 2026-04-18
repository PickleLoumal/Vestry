import '@/lib/chartjsLineRegister'
import { formatCurrency } from '@/lib/utils'
import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { useMemo, useState } from 'react'
import { Line } from 'react-chartjs-2'

export type TrendPeriod = '3m' | '6m' | '1y' | 'all'

export interface NetWorthTrendChartProps {
  data: MonthlySnapshot[] | null | undefined
  period?: TrendPeriod
  onPeriodChange?: (period: TrendPeriod) => void
  showPeriodSelector?: boolean
  /** Currency used by y-axis and tooltip formatting. */
  baseCurrency?: string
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

const MONTH_ABBR_TO_INDEX: Record<string, number> = {
  jan: 0,
  feb: 1,
  mar: 2,
  apr: 3,
  may: 4,
  jun: 5,
  jul: 6,
  aug: 7,
  sep: 8,
  oct: 9,
  nov: 10,
  dec: 11,
}

/**
 * Backend currently emits snapshot months as display labels (e.g. `Jan '26`).
 * We also accept ISO-like values to keep the chart resilient.
 */
function parseSnapshotMonth(rawMonth: string): Date | null {
  const value = rawMonth.trim()
  if (!value) return null

  const ym = /^(\d{4})-(\d{2})$/.exec(value)
  if (ym) {
    const year = Number(ym[1])
    const month = Number(ym[2])
    if (month >= 1 && month <= 12) return new Date(Date.UTC(year, month - 1, 1))
  }

  const ymd = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (ymd) {
    const year = Number(ymd[1])
    const month = Number(ymd[2])
    const day = Number(ymd[3])
    if (month >= 1 && month <= 12 && day >= 1 && day <= 31) {
      return new Date(Date.UTC(year, month - 1, day))
    }
  }

  const normalized = value.replace(/\s+/g, ' ')
  const monYear = /^([A-Za-z]{3})\s+'?(\d{2}|\d{4})$/.exec(normalized)
  if (monYear) {
    const monthIndex = MONTH_ABBR_TO_INDEX[monYear[1].toLowerCase()]
    if (monthIndex != null) {
      const yearRaw = monYear[2]
      const year = yearRaw.length === 2 ? 2000 + Number(yearRaw) : Number(yearRaw)
      return new Date(Date.UTC(year, monthIndex, 1))
    }
  }

  const fallback = new Date(value)
  if (!Number.isNaN(fallback.getTime())) {
    return new Date(Date.UTC(fallback.getUTCFullYear(), fallback.getUTCMonth(), 1))
  }
  return null
}

function formatSnapshotMonth(rawMonth: string): string {
  const parsed = parseSnapshotMonth(rawMonth)
  if (!parsed) return rawMonth
  return parsed.toLocaleDateString('en-HK', { month: 'short', year: 'numeric', timeZone: 'UTC' })
}

export function NetWorthTrendChart({
  data,
  period: externalPeriod,
  onPeriodChange,
  showPeriodSelector = true,
  baseCurrency = 'HKD',
}: NetWorthTrendChartProps) {
  const [internalPeriod, setInternalPeriod] = useState<TrendPeriod>('6m')

  const period = externalPeriod ?? internalPeriod
  const setPeriod = onPeriodChange ?? setInternalPeriod

  const filteredData = useMemo(() => {
    if (!data || data.length === 0) return []
    const months = PERIOD_MONTHS[period]
    if (months === Number.POSITIVE_INFINITY) return data
    return data.slice(-months)
  }, [data, period])

  const chartPayload = useMemo(() => {
    const sorted = [...filteredData].sort((a, b) => {
      const aDate = parseSnapshotMonth(a.month)
      const bDate = parseSnapshotMonth(b.month)
      if (aDate && bDate) return aDate.getTime() - bDate.getTime()
      if (aDate) return -1
      if (bDate) return 1
      return a.month.localeCompare(b.month)
    })

    const labels = sorted.map((r) => formatSnapshotMonth(r.month))
    const values = sorted.map((r) => r.net_worth)
    return { labels, values }
  }, [filteredData])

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
        {chartPayload.labels.length === 0 ? (
          <div className="flex h-full items-center justify-center text-sm text-zinc-400">
            No points in this range
          </div>
        ) : (
          <div className="h-full min-h-[220px] w-full">
            <Line
              data={{
                labels: chartPayload.labels,
                datasets: [
                  {
                    label: 'Net worth',
                    data: chartPayload.values,
                    borderColor: '#18181b',
                    backgroundColor: 'rgba(24, 24, 27, 0.08)',
                    borderWidth: 2,
                    pointRadius: 2,
                    pointHoverRadius: 4,
                    fill: true,
                    tension: 0,
                  },
                ],
              }}
              options={{
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                  legend: { display: false },
                  tooltip: {
                    displayColors: false,
                    callbacks: {
                      label: (ctx) => formatCurrency(Number(ctx.raw), baseCurrency),
                    },
                  },
                },
                scales: {
                  x: {
                    border: { display: false },
                    grid: { display: false },
                    ticks: {
                      color: '#a1a1aa',
                      font: { size: 10, family: '"Inter Variable", ui-sans-serif, system-ui' },
                      autoSkip: true,
                      maxTicksLimit: 7,
                      maxRotation: 0,
                    },
                  },
                  y: {
                    border: { display: false },
                    grid: { color: 'rgba(24, 24, 27, 0.06)' },
                    ticks: {
                      color: '#a1a1aa',
                      font: { size: 10, family: 'ui-monospace, "SF Mono", monospace' },
                      callback: (value) => formatCurrency(Number(value), baseCurrency),
                    },
                  },
                },
              }}
            />
          </div>
        )}
      </div>
    </div>
  )
}
