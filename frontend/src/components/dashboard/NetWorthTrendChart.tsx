import { AreaChart } from '@/components/charts/area-chart'
import { BaselineDeltaChrome, BaselineDeltaSeries } from '@/components/charts/baseline-delta'
import { ChartTooltip } from '@/components/charts/tooltip'
import { XAxis } from '@/components/charts/x-axis'
import { moneyDisplayString } from '@/components/common/MoneyParts'
import { Chart03Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { useMemo, useState } from 'react'

/**
 * Chart03 two-tone: Hugeicons only treats paths with `opacity` as secondary,
 * so mark the trend polyline — then primaryColor/secondaryColor stick.
 */
const EmptyTrendChartIcon = [
  Chart03Icon[0],
  [
    Chart03Icon[1][0],
    {
      ...Chart03Icon[1][1],
      opacity: 1,
    },
  ],
] as IconSvgElement

function EmptyTrendIllustration() {
  return (
    <HugeiconsIcon
      icon={EmptyTrendChartIcon}
      size={20}
      strokeWidth={1.6}
      primaryColor="var(--strong)"
      secondaryColor="var(--border-strong)"
      disableSecondaryOpacity
      aria-hidden
    />
  )
}

function TrendEmptyState({
  title,
  onAddTransaction,
}: {
  title: string
  onAddTransaction?: () => void
}) {
  return (
    <div
      className="flex h-full flex-col items-center justify-center gap-4 text-center"
      role="status"
      data-trend-empty
    >
      <EmptyTrendIllustration />
      <div className="flex max-w-sm flex-col gap-1.5">
        <p className="text-[13px] font-normal tracking-[-0.01em] text-muted-foreground">{title}</p>
        {onAddTransaction ? (
          <p className="text-[13px] tracking-[-0.01em] text-subtle">
            Add a transaction to start building this trend.
          </p>
        ) : null}
      </div>
      {onAddTransaction ? (
        <button
          type="button"
          onClick={onAddTransaction}
          className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-border bg-background px-2.5 text-[12px] font-medium tracking-[-0.01em] text-strong transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
        >
          <HugeiconsIcon
            icon={PlusSignIcon}
            size={14}
            strokeWidth={1.8}
            className="shrink-0 text-muted-foreground"
            aria-hidden
          />
          Add transaction
        </button>
      ) : null}
    </div>
  )
}

export type TrendPeriod = '1m' | '3m' | '6m' | '1y' | 'all'

/** Point spacing of the snapshot series feeding the chart. */
export type TrendGranularity = 'month' | 'day'

export interface TrendChartPoint {
  date: string
  value: number
}

export interface NetWorthTrendChartProps {
  data: TrendChartPoint[] | null | undefined
  period?: TrendPeriod
  onPeriodChange?: (period: TrendPeriod) => void
  showPeriodSelector?: boolean
  /** Currency used by y-axis and tooltip formatting. */
  baseCurrency?: string
  /** Backward-compatible alias used by older account surfaces. */
  reportingCurrency?: string
  variant?: 'default' | 'overview'
  /** Explicit baseline for the shell line; defaults to visible-range P75 when omitted. */
  baselineValue?: number | null
  baselineLabel?: string
  baselineTooltipLabel?: string
  /**
   * `"day"` when `data` carries daily points (ISO dates in `month`); the
   * series is used as-is and axis labels switch to day formatting.
   */
  granularity?: TrendGranularity
  /** Tooltip label for the plotted value (defaults to "Net worth"). */
  tooltipValueLabel?: string
  /** Fill color when the point sits above the baseline. */
  upColor?: string
  /** Fill color when the point sits below the baseline. */
  downColor?: string
  /** Optional true-empty recovery action, supplied by Overview. */
  onAddTransaction?: () => void
}

const PERIOD_LABELS: Record<TrendPeriod, string> = {
  '1m': '1 Month',
  '3m': '3 Months',
  '6m': '6 Months',
  '1y': '1 Year',
  all: 'All Time',
}

const PERIOD_MONTHS: Record<TrendPeriod, number> = {
  '1m': 1,
  '3m': 3,
  '6m': 6,
  '1y': 12,
  all: Number.POSITIVE_INFINITY,
}

export const NET_WORTH_UP_COLOR = '#059669'
export const NET_WORTH_DOWN_COLOR = '#e11d48'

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
  /** Net worth minus the visible-series baseline — keeps the shell's y-domain tight around the data. */
  delta: number
}

/**
 * Backend currently emits snapshot months as display labels (e.g. `Jan '26`).
 * We also accept ISO-like values to keep the chart resilient.
 */
// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: this normalizes all month formats emitted by current and older APIs.
export function parseTrendDate(rawMonth: string): Date | null {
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

export function compareTrendChartPoints(a: TrendChartPoint, b: TrendChartPoint): number {
  const aDate = parseTrendDate(a.date)
  const bDate = parseTrendDate(b.date)
  if (aDate && bDate) return aDate.getTime() - bDate.getTime()
  if (aDate) return -1
  if (bDate) return 1
  return a.date.localeCompare(b.date)
}

/** Chronologically sorted snapshots limited to the selected trend period. */
export function filterTrendPointsByPeriod(
  data: TrendChartPoint[] | null | undefined,
  period: TrendPeriod
): TrendChartPoint[] {
  if (!data || data.length === 0) return []
  const sorted = [...data].sort(compareTrendChartPoints)
  const months = PERIOD_MONTHS[period]
  if (months === Number.POSITIVE_INFINITY) return sorted
  return sorted.slice(-months)
}

export function percentile(values: number[], percentileValue: number): number {
  if (values.length === 0) return 0
  const sorted = [...values].sort((a, b) => a - b)
  const p = Math.min(1, Math.max(0, percentileValue))
  const rawIndex = (sorted.length - 1) * p
  const lowerIndex = Math.floor(rawIndex)
  const upperIndex = Math.ceil(rawIndex)
  const lower = sorted[lowerIndex] ?? 0
  const upper = sorted[upperIndex] ?? lower
  return lower + (upper - lower) * (rawIndex - lowerIndex)
}

function buildNetWorthChartData(
  snapshots: TrendChartPoint[],
  baselineValue: number
): NetWorthChartPoint[] {
  const sorted = [...snapshots].sort(compareTrendChartPoints)
  return sorted.map((row, index) => {
    const parsedDate = parseTrendDate(row.date) ?? new Date(Date.UTC(1970, index, 1))
    return {
      date: parsedDate,
      netWorth: row.value,
      delta: row.value - baselineValue,
    }
  })
}

function monthAxisLabel(date: Date): string {
  const month = date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })
  const yy = String(date.getUTCFullYear() % 100).padStart(2, '0')
  return `${month} '${yy}`
}

function dayAxisLabel(date: Date): string {
  const month = date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })
  return `${month} ${date.getUTCDate()}`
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
                ? 'bg-muted text-foreground'
                : 'text-muted-foreground hover:bg-surface-soft hover:text-strong'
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
  baselineValue: externalBaselineValue,
  baselineLabel: externalBaselineLabel,
  baselineTooltipLabel = 'Vs P75',
  granularity = 'month',
  tooltipValueLabel = 'Net worth',
  upColor = NET_WORTH_UP_COLOR,
  downColor = NET_WORTH_DOWN_COLOR,
  onAddTransaction,
}: NetWorthTrendChartProps) {
  const [internalPeriod, setInternalPeriod] = useState<TrendPeriod>('6m')

  const period = externalPeriod ?? internalPeriod
  const setPeriod = onPeriodChange ?? setInternalPeriod
  const baseCurrency = baseCurrencyProp ?? reportingCurrency ?? ''

  // Daily series arrive pre-windowed (e.g. current calendar month) — the
  // month-count slice only applies to monthly snapshots.
  const filteredData = useMemo(
    () =>
      granularity === 'day'
        ? [...(data ?? [])].sort(compareTrendChartPoints)
        : filterTrendPointsByPeriod(data, period),
    [data, period, granularity]
  )

  const fallbackBaselineValue = useMemo(
    () =>
      percentile(
        filteredData.map((row) => row.value),
        0.75
      ),
    [filteredData]
  )
  const hasExternalBaseline =
    typeof externalBaselineValue === 'number' && Number.isFinite(externalBaselineValue)
  const baselineValue = hasExternalBaseline ? externalBaselineValue : fallbackBaselineValue
  const chartData = useMemo(
    () => buildNetWorthChartData(filteredData, baselineValue),
    [filteredData, baselineValue]
  )
  const baselineLabel = chartData.length
    ? (externalBaselineLabel ??
      `P75 ${moneyDisplayString(baselineValue, baseCurrency, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 0,
      })}`)
    : undefined

  const chartRows = useMemo(
    () => (point: Record<string, unknown>) => {
      const netWorth = typeof point.netWorth === 'number' ? point.netWorth : null
      const delta = typeof point.delta === 'number' ? point.delta : 0
      const trendColor = delta >= 0 ? upColor : downColor
      const moneyOptions = { minimumFractionDigits: 0, maximumFractionDigits: 0 } as const
      return [
        {
          color: trendColor,
          label: tooltipValueLabel,
          value: netWorth != null ? moneyDisplayString(netWorth, baseCurrency, moneyOptions) : '—',
        },
        {
          color: 'var(--chart-foreground-muted, var(--muted-foreground))',
          label: baselineTooltipLabel,
          value: moneyDisplayString(delta, baseCurrency, moneyOptions, delta >= 0 ? '+' : '-'),
        },
      ]
    },
    [baseCurrency, baselineTooltipLabel, tooltipValueLabel, upColor, downColor]
  )
  const tooltipDotColor = useMemo(
    () => (point: Record<string, unknown>) =>
      typeof point.delta === 'number' && point.delta < 0 ? downColor : upColor,
    [upColor, downColor]
  )
  const hasTrendData = filteredData.some(
    (row) => Number.isFinite(row.value) && Math.abs(row.value) > 1e-9
  )

  if (!data || data.length === 0 || !hasTrendData) {
    return <TrendEmptyState title="No trend data" onAddTransaction={onAddTransaction} />
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {showPeriodSelector ? (
        <PeriodSelector dataLength={data.length} period={period} onChange={setPeriod} />
      ) : null}

      <div className="relative min-h-[220px] flex-1">
        {chartData.length === 0 ? (
          <TrendEmptyState
            title="No points in this range"
            onAddTransaction={onAddTransaction}
          />
        ) : (
          <AreaChart
            data={chartData}
            xDataKey="date"
            aspectRatio={undefined}
            className="h-full min-h-[220px] w-full"
            margin={{ top: 8, right: 0, bottom: 40, left: 0 }}
            dateFormatter={granularity === 'day' ? dayAxisLabel : monthAxisLabel}
          >
            <BaselineDeltaChrome
              baselineValue={baselineValue}
              baselineLabel={baselineLabel}
              showVerticalGrid
            />
            <BaselineDeltaSeries dataKey="delta" upColor={upColor} downColor={downColor} />
            <XAxis tickMode="nice" />
            <ChartTooltip rows={chartRows} dotColor={tooltipDotColor} />
          </AreaChart>
        )}
      </div>
    </div>
  )
}
