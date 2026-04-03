import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { Chart, registerables } from 'chart.js'
import { useEffect, useMemo, useRef, useState } from 'react'
import { formatCurrency } from '../../lib/utils'

Chart.register(...registerables)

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
  const chartRef = useRef<HTMLCanvasElement>(null)
  const chartInstance = useRef<Chart | null>(null)
  const [internalPeriod, setInternalPeriod] = useState<TrendPeriod>('6m')

  // Use external period if provided, otherwise use internal state
  const period = externalPeriod ?? internalPeriod
  const setPeriod = onPeriodChange ?? setInternalPeriod

  // Filter data based on selected period
  const filteredData = useMemo(() => {
    if (!data || data.length === 0) return []
    const months = PERIOD_MONTHS[period]
    if (months === Number.POSITIVE_INFINITY) return data
    return data.slice(-months)
  }, [data, period])

  // Calculate summary stats
  const stats = useMemo(() => {
    if (filteredData.length < 2) return null
    const first = filteredData[0].net_worth
    const last = filteredData[filteredData.length - 1].net_worth
    const change = last - first
    const percentChange = first !== 0 ? ((last - first) / Math.abs(first)) * 100 : 0
    return { change, percentChange, isPositive: change >= 0 }
  }, [filteredData])

  useEffect(() => {
    if (!chartRef.current || filteredData.length === 0) return

    const ctx = chartRef.current.getContext('2d')
    if (!ctx) return

    if (chartInstance.current) {
      chartInstance.current.destroy()
    }

    // Calculate min/max for better Y-axis scaling
    const values = filteredData.map((d) => d.net_worth)
    const minVal = Math.min(...values)
    const maxVal = Math.max(...values)
    const padding = (maxVal - minVal) * 0.1 || maxVal * 0.1

    chartInstance.current = new Chart(ctx, {
      type: 'line',
      data: {
        labels: filteredData.map((d) => d.month),
        datasets: [
          {
            label: 'Net Worth',
            data: values,
            borderColor: '#18181b', // zinc-900
            backgroundColor: 'rgba(24, 24, 27, 0.03)',
            borderWidth: 1.5,
            fill: true,
            pointRadius: filteredData.length > 12 ? 0 : 3,
            pointBackgroundColor: '#FFFFFF',
            pointBorderColor: '#18181b',
            pointBorderWidth: 1.5,
            pointHoverRadius: 5,
            pointHoverBackgroundColor: '#18181b',
            pointHoverBorderColor: '#FFFFFF',
            tension: 0.3,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            mode: 'index',
            intersect: false,
            backgroundColor: 'rgba(24, 24, 27, 0.95)',
            titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            padding: 12,
            cornerRadius: 2,
            displayColors: false,
            callbacks: {
              label: (context) => {
                const value = context.raw as number
                return `Net Worth: ${formatCurrency(value)}`
              },
              afterLabel: (context) => {
                const idx = context.dataIndex
                if (idx === 0) return ''
                const prev = filteredData[idx - 1].net_worth
                const curr = context.raw as number
                const change = curr - prev
                const pct = prev !== 0 ? ((curr - prev) / Math.abs(prev)) * 100 : 0
                const sign = change >= 0 ? '+' : ''
                return `MoM: ${sign}${formatCurrency(change)} (${sign}${pct.toFixed(1)}%)`
              },
            },
          },
        },
        scales: {
          y: {
            min: minVal - padding,
            max: maxVal + padding,
            grid: { color: 'rgba(24, 24, 27, 0.03)' },
            ticks: {
              color: '#a1a1aa',
              font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
              callback: (value) => {
                const num = Number(value)
                if (Math.abs(num) >= 1000000) {
                  return (num / 1000000).toFixed(1) + 'M'
                }
                return (num / 1000).toFixed(0) + 'k'
              },
            },
            border: { display: false },
          },
          x: {
            grid: { display: false },
            ticks: {
              color: '#a1a1aa',
              font: { family: '"Inter Variable", ui-sans-serif, system-ui, sans-serif', size: 10 },
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: filteredData.length > 12 ? 12 : filteredData.length,
            },
            border: { display: false },
          },
        },
        interaction: {
          mode: 'nearest',
          axis: 'x',
          intersect: false,
        },
      },
    })

    return () => {
      if (chartInstance.current) {
        chartInstance.current.destroy()
      }
    }
  }, [filteredData])

  if (!data || data.length === 0) {
    return (
      <div className="h-full flex items-center justify-center text-zinc-300 font-mono text-xs uppercase tracking-widest">
        No Trend Data
      </div>
    )
  }

  return (
    <div className="h-full flex flex-col">
      {/* Period Selector */}
      {showPeriodSelector && (
        <div className="flex justify-between items-center mb-8">
          <div className="flex gap-6">
            {(Object.keys(PERIOD_LABELS) as TrendPeriod[]).map((p) => (
              <button
                key={p}
                onClick={() => setPeriod(p)}
                disabled={PERIOD_MONTHS[p] > data.length && p !== 'all'}
                className={`text-[10px] font-mono uppercase tracking-widest transition-colors ${
                  period === p
                    ? 'text-zinc-900 border-b border-zinc-900'
                    : 'text-zinc-400 hover:text-zinc-600 disabled:opacity-30 disabled:cursor-not-allowed'
                }`}
              >
                {PERIOD_LABELS[p]}
              </button>
            ))}
          </div>

          {/* Summary Stats */}
          {stats && (
            <div className="flex items-center gap-6 text-sm font-mono">
              <span className="text-zinc-400">Change:</span>
              <span className={stats.isPositive ? 'text-emerald-600' : 'text-rose-600'}>
                {stats.isPositive ? '+' : ''}
                {formatCurrency(stats.change)}
              </span>
              <span className={stats.isPositive ? 'text-emerald-600' : 'text-rose-600'}>
                ({stats.isPositive ? '+' : ''}
                {stats.percentChange.toFixed(1)}%)
              </span>
            </div>
          )}
        </div>
      )}

      {/* Chart */}
      <div className="flex-1 relative min-h-0">
        <canvas ref={chartRef}></canvas>
      </div>
    </div>
  )
}
