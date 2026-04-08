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

export function NetWorthTrendChart({
  data,
  period: externalPeriod,
  onPeriodChange,
  showPeriodSelector = true,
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
    const sorted = [...filteredData].sort((a, b) => a.month.localeCompare(b.month))
    const labels = sorted.map((r) => {
      const d = new Date(`${r.month}-01T00:00:00Z`)
      return d.toLocaleDateString('en-HK', { month: 'short', year: 'numeric' })
    })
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
                      label: (ctx) => formatCurrency(Number(ctx.raw)),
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
                      maxRotation: 0,
                    },
                  },
                  y: {
                    border: { display: false },
                    grid: { color: 'rgba(24, 24, 27, 0.06)' },
                    ticks: {
                      color: '#a1a1aa',
                      font: { size: 10, family: 'ui-monospace, "SF Mono", monospace' },
                      callback: (value) => formatCurrency(Number(value)),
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
