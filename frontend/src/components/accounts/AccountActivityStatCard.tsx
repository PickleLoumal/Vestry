import type { ChartOptions } from 'chart.js'
import { Chart as ChartJS, registerables } from 'chart.js'
import { format } from 'date-fns'
import { useMemo } from 'react'
import { Line } from 'react-chartjs-2'

import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn, formatCurrency } from '@/lib/utils'
import type { AccountActivitySeries } from '@/shared/api/types'

ChartJS.register(...registerables)

export type AccountActivityPeriod = '1m' | '3m' | '6m' | '1y'

/** Calendar-day window requested from Quant / `account_activity_days` (≥7 per API). */
export const ACCOUNT_ACTIVITY_API_DAYS: Record<AccountActivityPeriod, number> = {
  '1m': 30,
  '3m': 92,
  '6m': 183,
  '1y': 365,
}

const PERIOD_LABEL: Record<AccountActivityPeriod, string> = {
  '1m': 'Past month',
  '3m': 'Last 3 months',
  '6m': 'Last 6 months',
  '1y': 'Past year',
}

const PERIOD_TAB_COUNT: Record<Exclude<AccountActivityPeriod, '1m'>, number> = {
  '3m': 3,
  '6m': 6,
  '1y': 12,
}

type DayPoint = NonNullable<AccountActivitySeries['days']>[number]

function round2(n: number): number {
  return Math.round(n * 100) / 100
}

function trimLeadingInactiveDays(days: DayPoint[]): DayPoint[] {
  const i = days.findIndex((d) => d.gross_flow_base > 1e-9 || d.transaction_count > 0)
  if (i === -1) return []
  return days.slice(i)
}

function aggregateToMonths(days: DayPoint[]): { ym: string; gross: number; count: number }[] {
  const map = new Map<string, { gross: number; count: number }>()
  for (const d of days) {
    const ym = d.date.slice(0, 7)
    const cur = map.get(ym) ?? { gross: 0, count: 0 }
    cur.gross += d.gross_flow_base
    cur.count += d.transaction_count
    map.set(ym, cur)
  }
  return Array.from(map.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([ym, v]) => ({ ym, gross: round2(v.gross), count: v.count }))
}

function trimLeadingInactiveMonths(months: { ym: string; gross: number; count: number }[]) {
  const i = months.findIndex((m) => m.gross > 1e-9 || m.count > 0)
  if (i === -1) return []
  return months.slice(i)
}

function halfOverHalfTrendPct(values: number[]): number | null {
  if (values.length < 4) return null
  const mid = Math.floor(values.length / 2)
  const first = values.slice(0, mid).reduce((a, b) => a + b, 0)
  const second = values.slice(mid).reduce((a, b) => a + b, 0)
  if (first <= 1e-9 && second <= 1e-9) return null
  if (first <= 1e-9) return second > 0 ? 100 : null
  return ((second - first) / first) * 100
}

function processActivityDisplay(
  activity: AccountActivitySeries | null | undefined,
  period: AccountActivityPeriod
): {
  labels: string[]
  gross: number[]
  txCounts: number[]
  dayKeys: string[]
  totalGross: number
  totalTxCount: number
  trendPct: number | null
  periodDelta: number
  deltaLabel: string
  footnoteSuffix: string
} | null {
  if (!activity?.days?.length) return null

  if (period === '1m') {
    const trimmed = trimLeadingInactiveDays(activity.days)
    if (trimmed.length === 0) {
      return {
        labels: [],
        gross: [],
        txCounts: [],
        dayKeys: [],
        totalGross: 0,
        totalTxCount: 0,
        trendPct: null,
        periodDelta: activity.today_vs_yesterday_delta,
        deltaLabel: 'vs yesterday',
        footnoteSuffix: 'Daily gross flow (inflows + outflows) through this account, from Quant.',
      }
    }
    const labels = trimmed.map((d) => {
      const [y, m, dd] = d.date.split('-').map(Number)
      return format(new Date(y, m - 1, dd), 'MMM d')
    })
    const gross = trimmed.map((d) => d.gross_flow_base)
    const txCounts = trimmed.map((d) => d.transaction_count)
    const dayKeys = trimmed.map((d) => d.date)
    const totalGross = round2(gross.reduce((a, b) => a + b, 0))
    const totalTxCount = txCounts.reduce((a, b) => a + b, 0)
    const trendRaw = halfOverHalfTrendPct(gross)
    const trendPct = trendRaw == null ? null : round2(trendRaw)
    return {
      labels,
      gross,
      txCounts,
      dayKeys,
      totalGross,
      totalTxCount,
      trendPct,
      periodDelta: activity.today_vs_yesterday_delta,
      deltaLabel: 'vs yesterday',
      footnoteSuffix:
        'Daily gross flow (inflows + outflows) through this account, from Quant. Chart starts at the first day with activity.',
    }
  }

  const k = PERIOD_TAB_COUNT[period]
  const months = aggregateToMonths(activity.days)
  const lastK = months.slice(-k)
  const trimmed = trimLeadingInactiveMonths(lastK)
  if (trimmed.length === 0) {
    return {
      labels: [],
      gross: [],
      txCounts: [],
      dayKeys: [],
      totalGross: 0,
      totalTxCount: 0,
      trendPct: null,
      periodDelta: 0,
      deltaLabel: 'vs prior month',
      footnoteSuffix:
        'Monthly gross activity (inflows + outflows) through this account, from Quant. Chart starts at the first month with activity.',
    }
  }
  const labels = trimmed.map((row) => {
    const [y, mo] = row.ym.split('-').map(Number)
    return format(new Date(y, mo - 1, 1), "MMM ''yy")
  })
  const gross = trimmed.map((row) => row.gross)
  const txCounts = trimmed.map((row) => row.count)
  const dayKeys = trimmed.map((row) => `${row.ym}-01`)
  const totalGross = round2(gross.reduce((a, b) => a + b, 0))
  const totalTxCount = txCounts.reduce((a, b) => a + b, 0)
  const trendRaw = halfOverHalfTrendPct(gross)
  const trendPct = trendRaw == null ? null : round2(trendRaw)
  let periodDelta = 0
  if (trimmed.length >= 2) {
    periodDelta = round2(trimmed[trimmed.length - 1].gross - trimmed[trimmed.length - 2].gross)
  }
  return {
    labels,
    gross,
    txCounts,
    dayKeys,
    totalGross,
    totalTxCount,
    trendPct,
    periodDelta,
    deltaLabel: 'vs prior month',
    footnoteSuffix:
      'Monthly gross activity (inflows + outflows) through this account, from Quant. Chart starts at the first month with activity.',
  }
}

function activityChartOptions(
  gross: number[],
  dayKeys: string[],
  txCounts: number[],
  currencyCode: string,
  granularity: 'daily' | 'monthly'
): ChartOptions<'line'> {
  const peak = gross.length === 0 ? 1 : Math.max(...gross, 1e-9)
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: 'rgba(255,255,255,0.96)',
        titleColor: '#71717a',
        bodyColor: '#18181b',
        borderColor: 'rgba(228, 228, 231, 1)',
        borderWidth: 1,
        padding: 10,
        cornerRadius: 4,
        displayColors: false,
        callbacks: {
          title(items) {
            const i = items[0]?.dataIndex ?? 0
            const src = dayKeys[i]
            if (!src) return ''
            if (granularity === 'monthly') {
              const [y, m] = src.slice(0, 7).split('-').map(Number)
              return format(new Date(y, m - 1, 1), 'MMM yyyy')
            }
            const [y, mo, d] = src.split('-').map(Number)
            return format(new Date(y, mo - 1, d), 'd MMM, yyyy')
          },
          label: (item) => {
            const idx = item.dataIndex
            const v = gross[idx] ?? 0
            const c = txCounts[idx] ?? 0
            const amt = formatCurrency(v, currencyCode, {
              minimumFractionDigits: 2,
              maximumFractionDigits: 2,
            })
            const unit = c === 1 ? 'transaction' : 'transactions'
            return `${amt} · ${c} ${unit}`
          },
        },
      },
    },
    scales: {
      x: {
        display: false,
        grid: { display: false },
      },
      y: {
        display: false,
        min: 0,
        suggestedMax: peak * 1.08,
      },
    },
  }
}

function activityChartData(labels: string[], gross: number[], densePoints: boolean) {
  return {
    labels,
    datasets: [
      {
        label: 'Activity',
        data: gross,
        borderColor: '#27272a',
        backgroundColor: (context: { chart: ChartJS }) => {
          const { ctx, chartArea } = context.chart
          if (!chartArea) return 'rgba(24, 24, 27, 0.04)'
          const g = ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom)
          g.addColorStop(0, 'rgba(24, 24, 27, 0.07)')
          g.addColorStop(1, 'rgba(24, 24, 27, 0)')
          return g
        },
        borderWidth: 1.5,
        fill: true,
        tension: 0.32,
        pointRadius: densePoints ? 0 : gross.length > 24 ? 0 : 2.5,
        pointHoverRadius: 5,
        pointBackgroundColor: '#ffffff',
        pointBorderColor: '#3f3f46',
        pointBorderWidth: 1.5,
      },
    ],
  }
}

/** Half-range trend: muted label + unicode arrow (no icon components, no colored pills). */
function TrendReadout({ trendPct }: { trendPct: number | null }) {
  if (trendPct == null) {
    return (
      <div className="flex flex-col items-end gap-0.5 text-right sm:items-start sm:text-left">
        <span className="text-[11px] font-medium text-zinc-500">Half-range trend</span>
        <span className="tabular-nums text-sm text-zinc-400">—</span>
      </div>
    )
  }
  const up = trendPct >= 0
  return (
    <output
      className="m-0 flex flex-col items-end gap-0.5 border-0 bg-transparent p-0 text-right sm:items-start sm:text-left"
      aria-label={`Half-range trend ${up ? 'up' : 'down'} ${Math.abs(trendPct).toFixed(1)} percent`}
    >
      <span className="text-[11px] font-medium text-zinc-500">Half-range trend</span>
      <span
        className={cn(
          'text-sm font-medium tabular-nums tracking-tight',
          up ? 'text-emerald-600' : 'text-red-600'
        )}
      >
        {up ? '↑' : '↓'} {up ? '+' : ''}
        {trendPct.toFixed(1)}%
      </span>
    </output>
  )
}

function ActivityAreaChart({
  labels,
  gross,
  dayKeys,
  currencyCode,
  txCounts,
  granularity,
}: {
  labels: string[]
  gross: number[]
  dayKeys: string[]
  currencyCode: string
  txCounts: number[]
  granularity: 'daily' | 'monthly'
}) {
  const densePoints = granularity === 'daily' && gross.length > 24
  const data = useMemo(
    () => activityChartData(labels, gross, densePoints),
    [labels, gross, densePoints]
  )
  const options = useMemo(
    () => activityChartOptions(gross, dayKeys, txCounts, currencyCode, granularity),
    [gross, dayKeys, txCounts, currencyCode, granularity]
  )
  return (
    <div
      className="relative min-h-[140px] flex-1 lg:min-h-[168px]"
      role="img"
      aria-label="Account activity time series chart. Use tooltips on hover for exact values."
    >
      <Line data={data} options={options} />
    </div>
  )
}

function ActivitySummarySrOnly({
  isLoading,
  activity,
  totalGross,
  baseCurrency,
  rangeLabel,
  totalTxCount,
  trendPct,
  trendPositive,
}: {
  isLoading: boolean
  activity: AccountActivitySeries | null | undefined
  totalGross: number
  baseCurrency: string
  rangeLabel: string
  totalTxCount: number
  trendPct: number | null
  trendPositive: boolean
}) {
  if (isLoading || !activity) return null
  const parts = [
    `Total activity ${formatCurrency(totalGross, baseCurrency, { maximumFractionDigits: 2 })} over ${rangeLabel.toLowerCase()}.`,
    `${totalTxCount} transactions.`,
    trendPct != null
      ? `Trend vs prior half of range: ${trendPositive ? '+' : ''}${trendPct.toFixed(1)}%.`
      : '',
  ].filter(Boolean)
  if (parts.length === 0) return null
  return <p className="sr-only">{parts.join(' ')}</p>
}

function ActivityErrorLine({ error }: { error: unknown }) {
  if (!error) return null
  const errMsg = error instanceof Error ? error.message : String(error)
  return (
    <p className="mt-4 text-sm text-red-600" role="alert">
      Could not load activity.{errMsg ? ` ${errMsg}` : ''}
    </p>
  )
}

function ActivityAmountBlock({
  baseCurrency,
  totalGross,
  periodDelta,
  deltaLabel,
  granularity,
}: {
  baseCurrency: string
  totalGross: number
  periodDelta: number
  deltaLabel: string
  granularity: 'daily' | 'monthly'
}) {
  const todayPositive = periodDelta >= 0
  const showDelta = granularity === 'daily' || Math.abs(periodDelta) > 1e-9
  return (
    <>
      <div className="mt-4 text-3xl font-semibold tabular-nums tracking-tight text-zinc-900 sm:text-4xl">
        {formatCurrency(totalGross, baseCurrency, {
          minimumFractionDigits: 0,
          maximumFractionDigits: 0,
        })}
      </div>
      {showDelta ? (
        <div
          className={cn(
            'mt-1.5 text-sm font-medium tabular-nums',
            todayPositive ? 'text-emerald-600' : 'text-red-600'
          )}
        >
          {todayPositive ? '+' : ''}
          {formatCurrency(periodDelta, baseCurrency, {
            minimumFractionDigits: 0,
            maximumFractionDigits: 0,
          })}{' '}
          <span className="font-normal text-zinc-500">{deltaLabel}</span>
        </div>
      ) : null}
    </>
  )
}

function ActivityLeftColumn({
  accountCurrencyCode,
  baseCurrency,
  activity,
  isLoading,
  error,
  period,
  onPeriodChange,
  processed,
}: {
  accountCurrencyCode: string
  baseCurrency: string
  activity: AccountActivitySeries | null | undefined
  isLoading: boolean
  error: unknown
  period: AccountActivityPeriod
  onPeriodChange: (v: AccountActivityPeriod) => void
  processed: ReturnType<typeof processActivityDisplay>
}) {
  const rangeLabel = PERIOD_LABEL[period]
  const trendPct = processed?.trendPct ?? null
  const trendPositive = trendPct == null || trendPct >= 0
  const granularity = period === '1m' ? 'daily' : 'monthly'

  const baseNote =
    activity && activity.base_currency !== accountCurrencyCode
      ? `Amounts in ledger base (${activity.base_currency}).`
      : null

  const totalGross = processed?.totalGross ?? 0
  const totalTxCount = processed?.totalTxCount ?? 0
  const periodDelta = processed?.periodDelta ?? 0
  const deltaLabel = processed?.deltaLabel ?? 'vs yesterday'
  const footnote = processed?.footnoteSuffix ?? 'From Quant.'

  return (
    <div className="min-w-0 flex-1 lg:max-w-[52%]">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between sm:gap-6">
        <div className="min-w-0 space-y-1">
          <h3 className="text-[15px] font-semibold tracking-tight text-zinc-900">Activity</h3>
          <p className="text-[11px] font-medium text-zinc-500">Gross through account</p>
        </div>
        <div className="flex w-full flex-col gap-3 sm:w-auto sm:min-w-0 sm:items-end">
          <Tabs
            value={period}
            onValueChange={(v) => onPeriodChange(v as AccountActivityPeriod)}
            className="w-full sm:w-auto"
            aria-label="Activity period"
          >
            <TabsList className="grid h-auto w-full grid-cols-4 gap-1 bg-zinc-100/90 p-1 sm:flex sm:h-9 sm:w-auto">
              <TabsTrigger
                value="1m"
                className="min-h-11 rounded-md px-2 text-xs font-medium touch-manipulation sm:min-h-8 sm:flex-none sm:px-3"
              >
                1M
              </TabsTrigger>
              <TabsTrigger
                value="3m"
                className="min-h-11 rounded-md px-2 text-xs font-medium touch-manipulation sm:min-h-8 sm:flex-none sm:px-3"
              >
                3M
              </TabsTrigger>
              <TabsTrigger
                value="6m"
                className="min-h-11 rounded-md px-2 text-xs font-medium touch-manipulation sm:min-h-8 sm:flex-none sm:px-3"
              >
                6M
              </TabsTrigger>
              <TabsTrigger
                value="1y"
                className="min-h-11 rounded-md px-2 text-xs font-medium touch-manipulation sm:min-h-8 sm:flex-none sm:px-3"
              >
                1Y
              </TabsTrigger>
            </TabsList>
          </Tabs>
          <TrendReadout trendPct={trendPct} />
        </div>
      </div>

      <ActivityErrorLine error={error} />

      {isLoading ? (
        <div className="mt-4 space-y-3 animate-pulse">
          <div className="h-10 w-48 rounded-md bg-zinc-100" />
          <div className="h-5 w-32 rounded-md bg-zinc-100" />
        </div>
      ) : (
        <ActivityAmountBlock
          baseCurrency={baseCurrency}
          totalGross={totalGross}
          periodDelta={periodDelta}
          deltaLabel={deltaLabel}
          granularity={granularity}
        />
      )}

      <p className="mt-3 max-w-prose text-[11px] leading-relaxed text-zinc-500">
        {footnote}
        {baseNote ? ` ${baseNote}` : ''}
      </p>
      <ActivitySummarySrOnly
        isLoading={isLoading}
        activity={activity}
        totalGross={totalGross}
        baseCurrency={baseCurrency}
        rangeLabel={rangeLabel}
        totalTxCount={totalTxCount}
        trendPct={trendPct}
        trendPositive={trendPositive}
      />
    </div>
  )
}

function ActivityRightColumn({
  isLoading,
  error,
  activity,
  processed,
  baseCurrency,
  granularity,
}: {
  isLoading: boolean
  error: unknown
  activity: AccountActivitySeries | null | undefined
  processed: ReturnType<typeof processActivityDisplay>
  baseCurrency: string
  granularity: 'daily' | 'monthly'
}) {
  if (isLoading) {
    return (
      <div className="relative min-h-[140px] flex-1 animate-pulse rounded-lg bg-zinc-50 lg:min-h-[168px]" />
    )
  }
  const dayKeys = processed?.dayKeys ?? []
  if (activity && dayKeys.length > 0 && processed) {
    return (
      <ActivityAreaChart
        labels={processed.labels}
        gross={processed.gross}
        dayKeys={processed.dayKeys}
        currencyCode={baseCurrency}
        txCounts={processed.txCounts}
        granularity={granularity}
      />
    )
  }
  if (!error) {
    return (
      <div className="flex min-h-[140px] flex-1 items-center justify-center px-4 text-center text-sm text-zinc-500 lg:min-h-[168px]">
        No activity in this range.
      </div>
    )
  }
  return null
}

export interface AccountActivityStatCardProps {
  /** Account row currency (for UX copy when base differs). */
  accountCurrencyCode: string
  activity: AccountActivitySeries | null | undefined
  isLoading: boolean
  error?: unknown
  period: AccountActivityPeriod
  onPeriodChange: (v: AccountActivityPeriod) => void
}

export function AccountActivityStatCard({
  accountCurrencyCode,
  activity,
  isLoading,
  error,
  period,
  onPeriodChange,
}: AccountActivityStatCardProps) {
  const baseCurrency = activity?.base_currency ?? accountCurrencyCode
  const granularity = period === '1m' ? 'daily' : 'monthly'

  const processed = useMemo(() => processActivityDisplay(activity, period), [activity, period])

  return (
    <section
      className="relative overflow-hidden rounded-2xl border border-zinc-200 bg-white p-5 sm:p-6 shadow-none"
      aria-label="Account activity"
    >
      <div
        className="pointer-events-none absolute inset-0 opacity-[0.28]"
        style={{
          backgroundImage:
            'radial-gradient(circle at 1px 1px, rgba(24,24,27,0.1) 1px, transparent 0)',
          backgroundSize: '12px 12px',
        }}
        aria-hidden
      />

      <div className="relative flex flex-col gap-5 lg:flex-row lg:items-stretch lg:gap-8">
        <ActivityLeftColumn
          accountCurrencyCode={accountCurrencyCode}
          baseCurrency={baseCurrency}
          activity={activity}
          isLoading={isLoading}
          error={error}
          period={period}
          onPeriodChange={onPeriodChange}
          processed={processed}
        />
        <ActivityRightColumn
          isLoading={isLoading}
          error={error}
          activity={activity}
          processed={processed}
          baseCurrency={baseCurrency}
          granularity={granularity}
        />
      </div>
    </section>
  )
}
