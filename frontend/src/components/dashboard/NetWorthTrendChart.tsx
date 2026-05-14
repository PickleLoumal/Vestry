import '@/lib/chartjsLineRegister'
import { formatCurrency } from '@/lib/utils'
import type { MonthlySnapshot } from '@/shared/api/generated/model'
import type { Chart, TooltipModel } from 'chart.js'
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

function formatCompactAxisValue(value: number): string {
  const abs = Math.abs(value)
  if (abs >= 1000) {
    const compact = value / 1000
    return `${Number.isInteger(compact) ? compact.toFixed(0) : compact.toFixed(1)}k`
  }
  return Number.isInteger(value) ? value.toFixed(0) : value.toFixed(1)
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

function formatSnapshotMonth(rawMonth: string): string {
  const parsed = parseSnapshotMonth(rawMonth)
  if (!parsed) return rawMonth
  return parsed.toLocaleDateString('en-HK', { month: 'short', year: 'numeric', timeZone: 'UTC' })
}

function formatSnapshotTooltipDate(rawMonth: string): string {
  const parsed = parseSnapshotMonth(rawMonth)
  if (!parsed) return rawMonth
  return parsed.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  })
}

export function compareMonthlySnapshots(a: MonthlySnapshot, b: MonthlySnapshot): number {
  const aDate = parseSnapshotMonth(a.month)
  const bDate = parseSnapshotMonth(b.month)
  if (aDate && bDate) return aDate.getTime() - bDate.getTime()
  if (aDate) return -1
  if (bDate) return 1
  return a.month.localeCompare(b.month)
}

function formatSignedCompactMoney(value: number, currency: string): string {
  const normalized = Math.abs(value)
  const formatted = formatCurrency(normalized, currency, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })
  return `${value >= 0 ? '+' : '-'}${formatted}`
}

function getOverviewTooltip(chart: Chart): HTMLDivElement {
  const parent = chart.canvas.parentNode
  if (!(parent instanceof HTMLElement)) {
    throw new Error('Chart canvas parent is not an HTMLElement')
  }
  parent.style.position = 'relative'

  const existing = parent.querySelector<HTMLDivElement>('[data-net-worth-tooltip="overview"]')
  if (existing) return existing

  const tooltip = document.createElement('div')
  tooltip.dataset.netWorthTooltip = 'overview'
  tooltip.style.position = 'absolute'
  tooltip.style.pointerEvents = 'none'
  tooltip.style.zIndex = '20'
  tooltip.style.minWidth = '190px'
  tooltip.style.border = '1px solid rgba(228,228,231,0.9)'
  tooltip.style.borderRadius = '14px'
  tooltip.style.background = 'rgba(255,255,255,0.98)'
  tooltip.style.boxShadow = '0 12px 30px rgba(15,23,42,0.09), 0 1px 2px rgba(15,23,42,0.06)'
  tooltip.style.padding = '10px 12px'
  tooltip.style.opacity = '0'
  tooltip.style.transform = 'translate(-50%, calc(-100% - 14px))'
  tooltip.style.transition = 'opacity 120ms ease, transform 120ms ease'
  parent.appendChild(tooltip)
  return tooltip
}

function renderOverviewTooltip({
  chart,
  tooltip,
  baseCurrency,
  tooltipDates,
  deltas,
}: {
  chart: Chart
  tooltip: TooltipModel<'line'>
  baseCurrency: string
  tooltipDates: string[]
  deltas: Array<{ amount: number; pct: number } | null>
}) {
  const tooltipEl = getOverviewTooltip(chart)
  if (tooltip.opacity === 0) {
    tooltipEl.style.opacity = '0'
    return
  }

  const point = tooltip.dataPoints?.[0]
  if (!point) return

  const value = Number(point.raw)
  const index = point.dataIndex
  const delta = deltas[index]
  const isPositive = (delta?.amount ?? 0) >= 0
  const tone = isPositive ? '#10b981' : '#e11d48'
  const deltaText = delta
    ? `${formatSignedCompactMoney(delta.amount, baseCurrency)} (${isPositive ? '+' : '-'}${Math.abs(delta.pct).toFixed(1)}%)`
    : ''

  tooltipEl.replaceChildren()

  const dateLine = document.createElement('div')
  dateLine.textContent = tooltipDates[index] ?? point.label
  dateLine.style.cssText =
    'font-size:12px;line-height:1.25;color:#71717a;font-weight:500;margin-bottom:7px;'

  const valueLine = document.createElement('div')
  valueLine.style.cssText = 'display:flex;align-items:center;gap:7px;white-space:nowrap;'

  const statusDot = document.createElement('span')
  statusDot.style.cssText = `width:13px;height:13px;border:3px solid ${tone};border-radius:9999px;box-sizing:border-box;display:inline-flex;flex:0 0 auto;`

  const valueText = document.createElement('span')
  valueText.textContent = formatCurrency(value, baseCurrency, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })
  valueText.style.cssText =
    'font-size:20px;line-height:1;font-weight:600;letter-spacing:-0.01em;color:#18181b;font-variant-numeric:tabular-nums;'

  valueLine.append(statusDot, valueText)
  if (deltaText) {
    const deltaNode = document.createElement('span')
    deltaNode.textContent = deltaText
    deltaNode.style.cssText = `font-size:18px;line-height:1;font-weight:600;letter-spacing:-0.01em;color:${tone};font-variant-numeric:tabular-nums;`
    valueLine.append(deltaNode)
  }

  tooltipEl.append(dateLine, valueLine)

  tooltipEl.style.opacity = '1'
  const halfWidth = tooltipEl.offsetWidth / 2
  const clampedX = Math.min(Math.max(tooltip.caretX, halfWidth + 8), chart.width - halfWidth - 8)
  tooltipEl.style.left = `${clampedX}px`
  tooltipEl.style.top = `${tooltip.caretY}px`
}

export function NetWorthTrendChart({
  data,
  period: externalPeriod,
  onPeriodChange,
  showPeriodSelector = true,
  baseCurrency: baseCurrencyProp,
  reportingCurrency,
  variant = 'default',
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

  const chartPayload = useMemo(() => {
    const sorted = [...filteredData].sort(compareMonthlySnapshots)

    const labels = sorted.map((r) => formatSnapshotMonth(r.month))
    const tooltipDates = sorted.map((r) => formatSnapshotTooltipDate(r.month))
    const values = sorted.map((r) => r.net_worth)
    const deltas = sorted.map((row, index) => {
      const prev = sorted[index - 1]?.net_worth
      if (prev == null || !Number.isFinite(prev) || Math.abs(prev) < 1e-9) return null
      const amount = row.net_worth - prev
      return { amount, pct: (amount / Math.abs(prev)) * 100 }
    })
    return { labels, values, tooltipDates, deltas }
  }, [filteredData])

  const overviewVariant = variant === 'overview'
  const stroke = overviewVariant ? '#EAB308' : '#18181b'
  const fillTop = overviewVariant ? 'rgba(234, 179, 8, 0.1)' : 'rgba(24, 24, 27, 0.08)'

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
                    borderColor: stroke,
                    borderCapStyle: 'round',
                    borderJoinStyle: 'round',
                    backgroundColor: (ctx) => {
                      const { chart } = ctx
                      const { chartArea } = chart
                      if (!chartArea) return 'transparent'
                      const g = chart.ctx.createLinearGradient(
                        0,
                        chartArea.top,
                        0,
                        chartArea.bottom
                      )
                      g.addColorStop(0, fillTop)
                      g.addColorStop(1, 'rgba(0,0,0,0)')
                      return g
                    },
                    borderWidth: overviewVariant ? 2.25 : 2,
                    pointRadius: overviewVariant ? 0 : 2,
                    pointHoverRadius: overviewVariant ? 3 : 4,
                    pointHoverBorderWidth: overviewVariant ? 1.5 : 2,
                    pointHoverBackgroundColor: '#fff',
                    pointHoverBorderColor: stroke,
                    fill: true,
                    tension: overviewVariant ? 0.4 : 0,
                  },
                ],
              }}
              options={{
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                layout: overviewVariant
                  ? {
                      padding: {
                        top: 14,
                        right: 22,
                        bottom: 8,
                        left: 10,
                      },
                    }
                  : undefined,
                plugins: {
                  legend: { display: false },
                  tooltip: {
                    enabled: !overviewVariant,
                    external: overviewVariant
                      ? ({ chart, tooltip }) =>
                          renderOverviewTooltip({
                            chart,
                            tooltip,
                            baseCurrency,
                            tooltipDates: chartPayload.tooltipDates,
                            deltas: chartPayload.deltas,
                          })
                      : undefined,
                    displayColors: false,
                    backgroundColor: overviewVariant ? 'rgba(255,255,255,0.96)' : undefined,
                    titleColor: overviewVariant ? '#71717a' : undefined,
                    bodyColor: overviewVariant ? '#18181b' : undefined,
                    borderColor: overviewVariant ? 'rgba(228,228,231,0.7)' : undefined,
                    borderWidth: overviewVariant ? 1 : undefined,
                    cornerRadius: overviewVariant ? 12 : undefined,
                    padding: overviewVariant ? 10 : undefined,
                    caretSize: overviewVariant ? 0 : undefined,
                    titleFont: overviewVariant
                      ? {
                          size: 11,
                          weight: 'normal',
                          family: '"Inter Variable", ui-sans-serif, system-ui',
                        }
                      : undefined,
                    bodyFont: overviewVariant
                      ? {
                          size: 18,
                          weight: 300,
                          family: '"Inter Variable", ui-sans-serif, system-ui',
                        }
                      : undefined,
                    callbacks: {
                      label: (ctx) => formatCurrency(Number(ctx.raw), baseCurrency),
                    },
                  },
                },
                scales: {
                  x: {
                    offset: overviewVariant,
                    border: { display: false },
                    grid: { display: false },
                    ticks: {
                      color: '#a1a1aa',
                      padding: overviewVariant ? 12 : 3,
                      font: {
                        size: overviewVariant ? 11 : 10,
                        family: '"Inter Variable", ui-sans-serif, system-ui',
                      },
                      autoSkip: true,
                      maxTicksLimit: overviewVariant ? 6 : 7,
                      maxRotation: 0,
                    },
                  },
                  y: {
                    border: { display: false },
                    grid: { color: 'rgba(24, 24, 27, 0.06)' },
                    grace: overviewVariant ? '8%' : undefined,
                    ticks: {
                      color: '#a1a1aa',
                      padding: overviewVariant ? 10 : 3,
                      maxTicksLimit: overviewVariant ? 5 : undefined,
                      font: {
                        size: overviewVariant ? 9 : 10,
                        family: overviewVariant
                          ? '"Inter Variable", ui-sans-serif, system-ui'
                          : 'ui-monospace, "SF Mono", monospace',
                        weight: overviewVariant ? 400 : undefined,
                      },
                      callback: (value) =>
                        overviewVariant
                          ? formatCompactAxisValue(Number(value))
                          : formatCurrency(Number(value), baseCurrency),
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
