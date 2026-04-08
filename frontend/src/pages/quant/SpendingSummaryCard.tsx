import '@/lib/chartjsLineRegister'
import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ledgerPeriodToUtcMs } from '@/lib/livelineTime'
import { setSpendingChartHoverIndex } from '@/lib/spendingCrosshairPlugin'
import { cn, formatCurrency } from '@/lib/utils'
import { useListTransactionsTransactionsListGet } from '@/shared/api/generated/endpoints/transactions/transactions'
import type { TransactionListResponse } from '@/shared/api/generated/model/transactionListResponse'
import type { CashFlowItem } from '@/shared/api/types'
import type { Chart as ChartJS, ChartOptions } from 'chart.js'
import { eachDayOfInterval, format, subDays } from 'date-fns'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Line } from 'react-chartjs-2'

const CASHFLOW_MONTHS = 60

export type TrendPeriod = '1m' | '3m' | '6m' | '1y' | 'all'

const PERIOD_LABELS: Record<TrendPeriod, string> = {
  '1m': '1M',
  '3m': '3M',
  '6m': '6M',
  '1y': '1Y',
  all: 'ALL',
}

function isTransactionListBody(x: unknown): x is TransactionListResponse {
  return (
    typeof x === 'object' &&
    x !== null &&
    'transactions' in x &&
    Array.isArray((x as { transactions: unknown }).transactions)
  )
}

export interface SpendingSummaryCardProps {
  cashFlow: CashFlowItem[] | null | undefined
  isLoading: boolean
  className?: string
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: overview card composes KPI + chart + tabs
export function SpendingSummaryCard({ cashFlow, isLoading, className }: SpendingSummaryCardProps) {
  const [period, setPeriod] = useState<TrendPeriod>('1m')
  /** `null` = show latest point; else hovered index */
  const [focusIndex, setFocusIndex] = useState<number | null>(null)

  const today = useMemo(() => new Date(), [])
  const days60Ago = useMemo(() => format(subDays(today, 60), 'yyyy-MM-dd'), [today])
  const days30Ago = useMemo(() => format(subDays(today, 30), 'yyyy-MM-dd'), [today])
  const todayStr = useMemo(() => format(today, 'yyyy-MM-dd'), [today])

  const { data: txData, isLoading: txLoading } = useListTransactionsTransactionsListGet(
    {
      // biome-ignore lint/style/useNamingConvention: OpenAPI query uses snake_case
      start_date: days60Ago,
      // biome-ignore lint/style/useNamingConvention: OpenAPI query uses snake_case
      end_date: todayStr,
      limit: 500,
    },
    { query: { enabled: period === '1m' } }
  )

  // biome-ignore lint/complexity/noExcessiveCognitiveComplexity: 30d / prior-30d split from tx list
  const dailyRows = useMemo(() => {
    if (period !== '1m' || txData == null || !isTransactionListBody(txData)) return null
    const txs = txData.transactions
    const byDay = new Map<string, number>()
    let current30Total = 0
    let prev30Total = 0

    for (const t of txs) {
      if (t.type === 'expense' && !t.exclude_from_ei) {
        const d = t.date.slice(0, 10)
        if (d >= days30Ago) {
          byDay.set(d, (byDay.get(d) ?? 0) + t.amount_base)
          current30Total += t.amount_base
        } else if (d >= days60Ago) {
          prev30Total += t.amount_base
        }
      }
    }

    const start = subDays(today, 29)
    const days = eachDayOfInterval({ start, end: today })
    const rows = days.map((d) => {
      const ds = format(d, 'yyyy-MM-dd')
      return { period: ds, expense: byDay.get(ds) ?? 0 }
    })

    return { rows, current30Total, prev30Total }
  }, [period, txData, days30Ago, days60Ago, today])

  const monthlyRows = useMemo(() => {
    if (!cashFlow?.length) return []
    const sorted = [...cashFlow].sort((a, b) => a.period.localeCompare(b.period))
    let sliceLen = sorted.length
    if (period === '3m') sliceLen = 3
    else if (period === '6m') sliceLen = 6
    else if (period === '1y') sliceLen = 12

    return sorted.slice(-sliceLen).map((row) => ({ period: row.period, expense: row.expense }))
  }, [cashFlow, period])

  // biome-ignore lint/complexity/noExcessiveCognitiveComplexity: 1M daily vs monthly cash-flow branches
  const { chartPoints, headline, hasExpenseSignal } = useMemo(() => {
    if (period === '1m') {
      if (!dailyRows) return { chartPoints: [], headline: null, hasExpenseSignal: false }
      const pts = dailyRows.rows.map((r) => ({
        t: new Date(`${r.period}T00:00:00Z`).getTime() / 1000,
        v: r.expense,
      }))
      const signal = pts.some((p) => p.v > 1e-9)
      const delta = dailyRows.current30Total - dailyRows.prev30Total
      const pct = dailyRows.prev30Total > 1e-9 ? (delta / dailyRows.prev30Total) * 100 : null
      const hl = {
        lastV: dailyRows.current30Total,
        delta,
        pct,
        label: 'vs prior 30 days',
      }
      return { chartPoints: pts, headline: hl, hasExpenseSignal: signal }
    }
    if (monthlyRows.length === 0)
      return { chartPoints: [], headline: null, hasExpenseSignal: false }
    const pts = monthlyRows.map((r) => ({
      t: ledgerPeriodToUtcMs(`${r.period}-01`) / 1000,
      v: r.expense,
    }))
    const signal = pts.some((p) => p.v > 1e-9)

    const lastV = monthlyRows[monthlyRows.length - 1]?.expense ?? 0
    let delta: number | null = null
    let pct: number | null = null
    if (monthlyRows.length >= 2) {
      const prevV = monthlyRows[monthlyRows.length - 2]?.expense ?? 0
      delta = lastV - prevV
      pct = prevV > 1e-9 ? (delta / prevV) * 100 : null
    }
    const hl = {
      lastV,
      delta,
      pct,
      label: 'vs prior month',
    }
    return { chartPoints: pts, headline: hl, hasExpenseSignal: signal }
  }, [period, dailyRows, monthlyRows])

  const chartLabels = useMemo(
    () =>
      chartPoints.map((p) => {
        const d = new Date(p.t * 1000)
        return period === '1m'
          ? d.toLocaleDateString('en-HK', { month: 'short', day: 'numeric' })
          : d.toLocaleDateString('en-HK', { month: 'short', year: '2-digit' })
      }),
    [chartPoints, period]
  )

  const chartValues = useMemo(() => chartPoints.map((p) => p.v), [chartPoints])

  const focusValue =
    chartValues.length === 0
      ? null
      : focusIndex != null && focusIndex >= 0 && focusIndex < chartValues.length
        ? chartValues[focusIndex]
        : chartValues[chartValues.length - 1]

  const handleChartHover = useCallback((_evt: unknown, elements: { index: number }[]) => {
    if (elements.length > 0) setFocusIndex(elements[0].index)
    else setFocusIndex(null)
  }, [])

  const clearSpendSummaryHover = useCallback(() => setFocusIndex(null), [])

  // biome-ignore lint/correctness/useExhaustiveDependencies: clear hover when chart data rebuilds
  useEffect(() => {
    setFocusIndex(null)
  }, [chartPoints, period])

  const lineChartOptions = useMemo((): ChartOptions<'line'> => {
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'index', intersect: false },
      onHover: (evt, elements, chart) => {
        setSpendingChartHoverIndex(chart as ChartJS, elements.length > 0 ? elements[0].index : null)
        handleChartHover(evt, elements)
      },
      plugins: {
        legend: { display: false },
        tooltip: { enabled: false },
        spendingCrosshair: { onLeave: clearSpendSummaryHover },
      } as unknown as ChartOptions<'line'>['plugins'],
      scales: {
        x: {
          border: { display: false },
          grid: { display: false },
          ticks: {
            color: '#a1a1aa',
            font: { size: 10, family: '"Inter Variable", ui-sans-serif, system-ui' },
            maxRotation: 0,
            maxTicksLimit: period === '1m' ? 6 : undefined,
          },
        },
        y: {
          border: { display: false },
          grid: { color: 'rgba(161, 161, 170, 0.2)', tickBorderDash: [4, 4] },
          ticks: {
            color: '#a1a1aa',
            font: { size: 10, family: 'ui-monospace, "SF Mono", monospace' },
            callback: (value) => formatCurrency(Number(value)),
          },
        },
      },
    }
  }, [clearSpendSummaryHover, handleChartHover, period])

  const lineChartData = useMemo(
    () => ({
      labels: chartLabels,
      datasets: [
        {
          label: 'Expense',
          data: chartValues,
          borderColor: '#EAB308',
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 0,
          fill: true,
          backgroundColor: (ctx: { chart: ChartJS }) => {
            const c = ctx.chart
            const { chartArea } = c
            if (!chartArea) return 'transparent'
            const g = c.ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom)
            g.addColorStop(0, 'rgba(234, 179, 8, 0.22)')
            g.addColorStop(1, 'rgba(234, 179, 8, 0)')
            return g
          },
          tension: 0.4,
        },
      ],
    }),
    [chartLabels, chartValues]
  )

  const isDataLoading = isLoading || (period === '1m' && txLoading)

  return (
    <Card
      className={cn(
        'border-zinc-200/50 bg-[#F3F4F3] px-1.5 pb-1.5 pt-0 text-left shadow-none',
        className
      )}
    >
      <div className="flex min-w-0 flex-col">
        <div className="flex h-[29px] w-full shrink-0 items-center px-1 pr-[30px] pb-0 pt-0">
          <span className="text-xs font-normal text-muted-foreground">Expense summary</span>
        </div>
        <Card className="min-w-0 overflow-hidden rounded-xl border-zinc-200/80 bg-white shadow-sm ring-1 ring-black/[0.03]">
          <CardContent className="min-w-0 p-0">
            <Tabs
              value={period}
              onValueChange={(v) => setPeriod(v as TrendPeriod)}
              className="flex flex-col"
            >
              <div className="min-w-0 flex flex-col gap-4 px-5 pr-[30px] pt-5">
                {isDataLoading ? (
                  <Skeleton className="h-[320px] w-full rounded-lg bg-zinc-100" />
                ) : chartPoints.length === 0 ? (
                  <div className="flex h-[320px] items-center justify-center rounded-lg border border-dashed border-zinc-200 text-sm text-muted-foreground">
                    No cash-flow data yet. Add transactions and run analysis.
                  </div>
                ) : !hasExpenseSignal ? (
                  <div className="flex h-[320px] items-center justify-center rounded-lg border border-dashed border-zinc-200 text-sm text-muted-foreground">
                    No recorded expenses in this range.
                  </div>
                ) : (
                  <>
                    {headline ? (
                      <div className="flex flex-row flex-wrap items-start justify-between gap-3">
                        <div>
                          <p className="text-3xl font-light tabular-nums tracking-tight text-foreground">
                            {formatCurrency(headline.lastV)}
                          </p>
                          {headline.delta !== null ? (
                            <p className="mt-1.5 flex flex-wrap items-baseline gap-x-2 text-sm tabular-nums">
                              <span
                                className={
                                  headline.delta <= 0 ? 'text-emerald-600' : 'text-rose-600'
                                }
                              >
                                {headline.delta >= 0 ? '+' : ''}
                                {formatCurrency(headline.delta)}
                                {headline.pct != null ? (
                                  <span className="ml-1">
                                    ({headline.pct >= 0 ? '+' : ''}
                                    {headline.pct.toFixed(1)}%)
                                  </span>
                                ) : null}
                              </span>
                              <span className="text-muted-foreground">{headline.label}</span>
                            </p>
                          ) : null}
                        </div>
                        {focusValue != null ? (
                          <div
                            className="flex flex-col items-end pl-4 text-right"
                            aria-live="polite"
                          >
                            <span className="mb-1 text-xs font-normal text-muted-foreground">
                              {chartLabels.length > 0
                                ? chartLabels[
                                    focusIndex != null &&
                                    focusIndex >= 0 &&
                                    focusIndex < chartLabels.length
                                      ? focusIndex
                                      : chartLabels.length - 1
                                  ]
                                : ''}
                            </span>
                            <p className="text-xl font-light tabular-nums leading-none tracking-tight text-foreground">
                              {formatCurrency(focusValue)}
                            </p>
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    <div
                      className="relative h-[320px] w-full min-w-0"
                      aria-label="Expense from quant cash flow"
                    >
                      <Line key={period} data={lineChartData} options={lineChartOptions} />
                    </div>
                  </>
                )}
              </div>
              <div className="mt-2 flex justify-center border-t border-zinc-100 px-5 pb-4 pt-3 pr-[30px]">
                <TabsList className="h-auto gap-1 rounded-lg bg-zinc-100 p-1 ring-1 ring-zinc-200/50">
                  {(Object.keys(PERIOD_LABELS) as TrendPeriod[]).map((p) => (
                    <TabsTrigger
                      key={p}
                      value={p}
                      className="rounded-md px-3 py-1.5 text-xs font-medium text-zinc-500 shadow-none data-[state=active]:bg-orange-500 data-[state=active]:text-white data-[state=active]:shadow-none uppercase"
                    >
                      {PERIOD_LABELS[p]}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </div>
            </Tabs>
          </CardContent>
        </Card>
      </div>
    </Card>
  )
}

export { CASHFLOW_MONTHS as OVERVIEW_CASHFLOW_MONTHS }
