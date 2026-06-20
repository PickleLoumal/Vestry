import { Area, AreaChart } from '@/components/charts/area-chart'
import { chartCssVars } from '@/components/charts/chart-context'
import { Grid } from '@/components/charts/grid'
import { ChartTooltip } from '@/components/charts/tooltip'
import { XAxis } from '@/components/charts/x-axis'
import { formatCurrency } from '@/lib/utils'
import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { type CSSProperties, useMemo, useState } from 'react'

export type TrendPeriod = '3m' | '6m' | '1y' | 'all'

export interface NetWorthTrendChartProps {
  data: MonthlySnapshot[] | null | undefined
  period?: TrendPeriod
  onPeriodChange?: (period: TrendPeriod) => void
  showPeriodSelector?: boolean
  /** Currency used by y-axis and tooltip formatting. */
  baseCurrency?: string
  /** Backward-compatible alias used by older account surfaces. */
  reportingCurrency?: string
  variant?: 'default' | 'overview'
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

const NET_WORTH_CHART_STYLE = {
  '--chart-line-primary': 'oklch(0.72 0.15 152)',
} as CSSProperties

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

type NetWorthChartPoint = Record<string, unknown> & {
  date: Date
  netWorth: number
}

/**
 * Backend currently emits snapshot months as display labels (e.g. `Jan '26`).
 * We also accept ISO-like values to keep the chart resilient.
 */
// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: this normalizes all month formats emitted by current and older APIs.
export function parseSnapshotMonth(rawMonth: string): Date | null {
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

export function compareMonthlySnapshots(a: MonthlySnapshot, b: MonthlySnapshot): number {
  const aDate = parseSnapshotMonth(a.month)
  const bDate = parseSnapshotMonth(b.month)
  if (aDate && bDate) return aDate.getTime() - bDate.getTime()
  if (aDate) return -1
  if (bDate) return 1
  return a.month.localeCompare(b.month)
}

function buildNetWorthChartData(snapshots: MonthlySnapshot[]): NetWorthChartPoint[] {
  const sorted = [...snapshots].sort(compareMonthlySnapshots)
  return sorted.map((row, index) => {
    const parsedDate = parseSnapshotMonth(row.month) ?? new Date(Date.UTC(1970, index, 1))
    return {
      date: parsedDate,
      netWorth: row.net_worth,
    }
  })
}

function PeriodSelector({
  dataLength,
  period,
  onChange,
}: {
  dataLength: number
  period: TrendPeriod
  onChange: (period: TrendPeriod) => void
}) {
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-4">
      <div className="flex flex-wrap gap-2">
        {(Object.keys(PERIOD_LABELS) as TrendPeriod[]).map((p) => (
          <button
            key={p}
            type="button"
            onClick={() => onChange(p)}
            disabled={PERIOD_MONTHS[p] > dataLength && p !== 'all'}
            className={`h-7 rounded-md px-2 text-[11px] font-medium ${
              period === p
                ? 'bg-zinc-100 text-zinc-950'
                : 'text-zinc-500 hover:bg-zinc-50 hover:text-zinc-800'
            }`}
          >
            {PERIOD_LABELS[p]}
          </button>
        ))}
      </div>
    </div>
  )
}

export function NetWorthTrendChart({
  data,
  period: externalPeriod,
  onPeriodChange,
  showPeriodSelector = true,
  baseCurrency: baseCurrencyProp,
  reportingCurrency,
}: NetWorthTrendChartProps) {
  const [internalPeriod, setInternalPeriod] = useState<TrendPeriod>('6m')

  const period = externalPeriod ?? internalPeriod
  const setPeriod = onPeriodChange ?? setInternalPeriod
  const baseCurrency = baseCurrencyProp ?? reportingCurrency ?? 'HKD'

  const filteredData = useMemo(() => {
    if (!data || data.length === 0) return []
    const months = PERIOD_MONTHS[period]
    if (months === Number.POSITIVE_INFINITY) return data
    return data.slice(-months)
  }, [data, period])

  const chartData = useMemo(() => buildNetWorthChartData(filteredData), [filteredData])
  const chartRows = useMemo(
    () => (point: Record<string, unknown>) => [
      {
        color: chartCssVars.linePrimary,
        label: 'Net worth',
        value:
          typeof point.netWorth === 'number'
            ? formatCurrency(point.netWorth, baseCurrency, {
                minimumFractionDigits: 0,
                maximumFractionDigits: 0,
              })
            : '—',
      },
    ],
    [baseCurrency]
  )
  if (!data || data.length === 0) {
    return (
      <div className="flex h-full items-center justify-center text-xs font-medium tracking-wide text-zinc-300">
        No trend data
      </div>
    )
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {showPeriodSelector ? (
        <PeriodSelector dataLength={data.length} period={period} onChange={setPeriod} />
      ) : null}

      <div className="relative min-h-[220px] flex-1">
        {chartData.length === 0 ? (
          <div className="flex h-full items-center justify-center text-sm text-zinc-400">
            No points in this range
          </div>
        ) : (
          <AreaChart
            data={chartData}
            xDataKey="date"
            aspectRatio={undefined}
            className="h-full min-h-[220px] w-full"
            style={NET_WORTH_CHART_STYLE}
          >
            <Grid horizontal />
            <Area dataKey="netWorth" />
            <XAxis />
            <ChartTooltip rows={chartRows} />
          </AreaChart>
        )}
      </div>
    </div>
  )
}
