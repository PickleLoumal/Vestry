import '@/lib/chartjsLineRegister'
import { useTransactionCategoryBreakdown } from '@/components/transactions/api'
import { resolveCategoryIcon } from '@/components/transactions/categoryResolve'
import { CATEGORY_ICON_DISPLAY, splitCategoryPath } from '@/components/transactions/categoryUi'
import type { TransactionCategoryBreakdownItem } from '@/components/transactions/types'
import { Card, CardContent } from '@/components/ui/Card'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ledgerPeriodToUtcMs } from '@/lib/livelineTime'
import { setSpendingChartHoverIndex } from '@/lib/spendingCrosshairPlugin'
import { type FormatCurrencyOptions, cn, formatCurrency } from '@/lib/utils'

/** Expense summary card: always show cents for ledger-aligned readability. */
const SPEND_SUMMARY_CURRENCY: FormatCurrencyOptions = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
}
import { getLocalIsoDate } from '@/pages/quant/overviewBudgetPeriod'
import type { IncomeKpiWindow } from '@/pages/quant/OverviewKpiRow'
import type { ExpenseOverviewDayCategory } from '@/shared/api/generated/model/expenseOverviewDayCategory'
import type { ExpenseOverviewOneMonth } from '@/shared/api/generated/model/expenseOverviewOneMonth'
import type { IncomeOverviewOneMonth } from '@/shared/api/generated/model/incomeOverviewOneMonth'
import type { CashFlowItem } from '@/shared/api/types'
import { longBusinessTagLabel } from '@/shared/businessTags'
import type { ChartData, ChartEvent, Chart as ChartJS, ChartOptions } from 'chart.js'
import { getRelativePosition } from 'chart.js/helpers'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Line } from 'react-chartjs-2'

/** Months of cash-flow history for Overview deepscan (API max 60). */
export const OVERVIEW_CASHFLOW_MONTHS = 60

const TOP_CATEGORY_COUNT = 5

const CHART_EXPENSE = { stroke: '#EAB308', fillTop: 'rgba(234, 179, 8, 0.1)' }
/** Brighter low-saturation green than `#8BA382` for chart legibility. */
const CHART_INCOME = { stroke: '#9CBD8F', fillTop: 'rgba(156, 189, 143, 0.14)' }

function SpendChartHoverCard({
  label,
  amount,
  flowLabel,
  categories,
  x,
  y,
}: {
  label: string
  amount: number
  flowLabel: string
  categories: ExpenseOverviewDayCategory[]
  x: number
  y: number
}) {
  const visibleCategories = categories.slice(0, 4)
  return (
    <div
      className="pointer-events-none absolute z-20 min-w-[196px] rounded-[12px] border border-zinc-200/30 bg-white/95 px-3 py-2 text-left shadow-[0_1px_2px_rgba(0,0,0,0.025),0_6px_18px_rgba(0,0,0,0.04)] backdrop-blur transition-[transform,opacity] duration-150 ease-[cubic-bezier(0.2,0,0,1)]"
      style={{ transform: `translate3d(${x}px, ${y}px, 0)` }}
    >
      <p className="text-[11px] font-normal text-muted-foreground">{label}</p>
      <p className="mt-1 text-lg font-light tabular-nums tracking-tight text-foreground">
        {formatCurrency(amount, 'HKD', SPEND_SUMMARY_CURRENCY)}
      </p>
      {visibleCategories.length > 0 ? (
        <div className="mt-2 space-y-1">
          {visibleCategories.map((category, index) => {
            const labelText = iconLabelFromCategoryPath(category.category_path)
            return (
              <div
                key={`${category.category_path}-${index}`}
                className="flex min-w-0 items-baseline justify-between gap-3 text-[11px]"
              >
                <span className="min-w-0 truncate text-muted-foreground">{labelText}</span>
                <span className="shrink-0 tabular-nums text-foreground/80">
                  {formatCurrency(category.amount ?? 0, 'HKD', SPEND_SUMMARY_CURRENCY)}
                </span>
              </div>
            )
          })}
        </div>
      ) : (
        <p className="mt-2 text-[11px] text-muted-foreground">
          No {flowLabel.toLowerCase()} category breakdown
        </p>
      )}
    </div>
  )
}

export type TrendPeriod = '1w' | '1m' | '3m' | '6m' | '1y' | 'all'

export type SpendFlowMode = 'expense' | 'income'

type ChartHoverPoint = {
  index: number
  x: number
  y: number
}

type OverviewDayNorm = {
  date: string
  flow: number
  prior: number
  byCategory: ExpenseOverviewDayCategory[]
  priorByCategory: ExpenseOverviewDayCategory[]
}

type SpendSummaryTopCategory = {
  key: string
  categoryPath: string
  amount: number
  /** Set when sourced from `metrics.top_expenses` (pre-formatted fallback). */
  amountDisplay?: string
  iconKey?: string | null
}

function parseLedgerFormattedAmount(value: string): number | null {
  const head = value.replace(/,/g, '').trim().split(/\s+/)[0]
  const n = Number(head)
  return Number.isFinite(n) ? n : null
}

/** Ledger category paths use `" / "` between levels (`_category_path` in analytics). */
const LEDGER_CATEGORY_PATH_SEP = ' / '

function expenseTopLevelPathFromLedger(fullPath: string): string {
  const raw = fullPath.trim() || 'Uncategorized'
  const idx = raw.indexOf(LEDGER_CATEGORY_PATH_SEP)
  if (idx === -1) return raw
  return raw.slice(0, idx).trim() || 'Uncategorized'
}

function addCategoryToMap(
  map: Map<string, SpendSummaryTopCategory>,
  c: ExpenseOverviewDayCategory
) {
  const fullPath = c.category_path?.trim() || 'Uncategorized'
  const parent = expenseTopLevelPathFromLedger(fullPath)
  const key = `rollup:${parent}`
  const add = c.amount ?? 0
  const iconKeyForRow = fullPath === parent ? (c.icon_key ?? null) : null
  const prev = map.get(key)
  if (prev) {
    prev.amount += add
    if (!prev.iconKey && iconKeyForRow) prev.iconKey = iconKeyForRow
    return
  }
  map.set(key, {
    key,
    categoryPath: parent,
    amount: add,
    iconKey: iconKeyForRow,
  })
}

function normalizeOverviewDays(
  mode: SpendFlowMode,
  expense1m: ExpenseOverviewOneMonth | null | undefined,
  income1m: IncomeOverviewOneMonth | null | undefined
): OverviewDayNorm[] | null {
  if (mode === 'expense') {
    const days = expense1m?.days
    if (!days?.length) return null
    return days.map((d) => ({
      date: d.date,
      flow: d.expense ?? 0,
      prior: d.prior_period_expense ?? 0,
      byCategory: d.by_category ?? [],
      priorByCategory: d.prior_by_category ?? [],
    }))
  }
  const days = income1m?.days
  if (!days?.length) return null
  return days.map((d) => ({
    date: d.date,
    flow: d.income ?? 0,
    prior: d.prior_period_income ?? 0,
    byCategory: d.by_category ?? [],
    priorByCategory: d.prior_by_category ?? [],
  }))
}

function aggregateCategoriesFromDayRange(
  days: OverviewDayNorm[],
  datesInRange: Set<string>
): SpendSummaryTopCategory[] {
  const map = new Map<string, SpendSummaryTopCategory>()
  for (const day of days) {
    if (!day.date || !datesInRange.has(day.date)) continue
    for (const c of day.byCategory ?? []) addCategoryToMap(map, c)
  }
  return [...map.values()]
    .filter((row) => row.amount > 1e-9)
    .sort((a, b) => b.amount - a.amount)
    .slice(0, TOP_CATEGORY_COUNT)
}

function topCategoriesFromQuantTuples(
  tuples: [string, string][] | null | undefined
): SpendSummaryTopCategory[] {
  if (!tuples?.length) return []
  const map = new Map<string, SpendSummaryTopCategory>()
  for (const [name, formatted] of tuples) {
    const parent = expenseTopLevelPathFromLedger(name?.trim() || 'Uncategorized')
    const key = `rollup:${parent}`
    const parsed = parseLedgerFormattedAmount(formatted) ?? 0
    const prev = map.get(key)
    if (prev) {
      prev.amount += parsed
      prev.amountDisplay = undefined
      continue
    }
    map.set(key, {
      key,
      categoryPath: parent,
      amount: parsed,
      amountDisplay: formatted,
    })
  }
  return [...map.values()]
    .filter((row) => row.amount > 1e-9)
    .sort((a, b) => b.amount - a.amount)
    .slice(0, TOP_CATEGORY_COUNT)
}

function topCategoriesFromBreakdownItems(
  items: TransactionCategoryBreakdownItem[] | null | undefined
): SpendSummaryTopCategory[] {
  if (!items?.length) return []
  const map = new Map<string, SpendSummaryTopCategory>()
  for (const item of items) {
    const fullPath =
      item.category_path?.trim() ||
      item.category_name?.trim() ||
      item.category?.trim() ||
      'Uncategorized'
    const parent = expenseTopLevelPathFromLedger(fullPath)
    const key = `breakdown:${parent}`
    const add = item.amount ?? 0
    const iconKeyForRow = item.category_icon_key ?? null
    const prev = map.get(key)
    if (prev) {
      prev.amount += add
      if (!prev.iconKey && iconKeyForRow) prev.iconKey = iconKeyForRow
      continue
    }
    map.set(key, {
      key,
      categoryPath: parent,
      amount: add,
      iconKey: iconKeyForRow,
    })
  }
  return [...map.values()]
    .filter((row) => row.amount > 1e-9)
    .sort((a, b) => b.amount - a.amount)
    .slice(0, TOP_CATEGORY_COUNT)
}

type SpendWindowRange = {
  startDate: string
  endDate: string
}

function monthPeriodEndIso(period: string, todayIso: string): string {
  if (period === todayIso.slice(0, 7)) return todayIso
  const [yearStr, monthStr] = period.split('-')
  const year = Number(yearStr)
  const month = Number(monthStr)
  const dim = new Date(Date.UTC(year, month, 0)).getUTCDate()
  return `${yearStr}-${monthStr}-${String(dim).padStart(2, '0')}`
}

function buildCurrentWindowRange(
  period: TrendPeriod,
  dailyRows: DailyRowBundle | null,
  monthlyRows: { period: string; flow: number }[],
  todayIso: string
): SpendWindowRange | null {
  if (period === '1w' || period === '1m') {
    const rows = dailyRows?.rows ?? []
    if (rows.length === 0) return null
    return {
      startDate: rows[0]!.period,
      endDate: rows[rows.length - 1]!.period,
    }
  }
  if (monthlyRows.length === 0) return null
  const first = monthlyRows[0]!.period
  const last = monthlyRows[monthlyRows.length - 1]!.period
  return {
    startDate: `${first}-01`,
    endDate: monthPeriodEndIso(last, todayIso),
  }
}

const chartPeriodFromKpiWindow = (window: IncomeKpiWindow): TrendPeriod => {
  if (window === 'quarter') return '3m'
  if (window === 'year') return '1y'
  return '1m'
}

/**
 * Invisible copy of the KPI + dual hover column band so loading/empty states match
 * the vertical space of {@link SpendingSummaryCard} when the chart has data.
 */
function SpendSummaryChartHeadlineReserve() {
  return (
    <div className="pointer-events-none shrink-0 select-none" aria-hidden>
      <div className="invisible flex flex-row flex-wrap items-start justify-between gap-3 sm:flex-nowrap">
        <div className="min-w-0 shrink">
          <p className="text-3xl font-light tabular-nums tracking-tight text-foreground">
            {formatCurrency(0, 'HKD', SPEND_SUMMARY_CURRENCY)}
          </p>
          <p className="mt-1.5 flex flex-wrap items-baseline gap-x-2 text-sm leading-5 tabular-nums">
            <span className="text-emerald-600">
              +{formatCurrency(0, 'HKD', SPEND_SUMMARY_CURRENCY)}
            </span>
            <span className="text-muted-foreground">(0.0%) vs prior period</span>
          </p>
        </div>
        <div className="flex max-w-[calc(440px+5rem)] shrink-0 flex-row items-start gap-5 pl-4 text-left">
          <div className="flex min-w-0 max-w-[220px] flex-col items-start text-left">
            <span className="mb-1 text-xs font-normal text-muted-foreground">Mon, 1 Jan</span>
            <p className="text-xl font-light tabular-nums leading-none tracking-tight text-foreground">
              {formatCurrency(0, 'HKD', SPEND_SUMMARY_CURRENCY)}
            </p>
            <div className="mt-2 flex min-h-8 w-full max-w-[220px] flex-row flex-nowrap justify-start">
              <div className="size-6 shrink-0 rounded-full border border-zinc-200/80 bg-zinc-50 ring-1 ring-white" />
            </div>
          </div>
          <div className="flex min-w-0 max-w-[220px] flex-col items-start text-left">
            <span className="mb-1 text-xs font-normal text-muted-foreground">Mon, 1 Jan</span>
            <p className="text-xl font-light tabular-nums leading-none tracking-tight text-foreground">
              {formatCurrency(0, 'HKD', SPEND_SUMMARY_CURRENCY)}
            </p>
            <div className="mt-2 flex min-h-8 w-full max-w-[220px] flex-row flex-nowrap justify-start">
              <div className="size-6 shrink-0 rounded-full border border-zinc-200/90 bg-zinc-100 ring-1 ring-white" />
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function SpendChartEmptyLayout({
  message,
  topCategoryCaption,
  flowLabel,
}: {
  message: string
  topCategoryCaption: string
  flowLabel: string
}) {
  return (
    <>
      <SpendSummaryChartHeadlineReserve />
      <div className="flex min-w-0 flex-col gap-6 lg:flex-row lg:items-stretch">
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex h-[320px] items-center justify-center rounded-lg border border-dashed border-zinc-200 text-sm text-muted-foreground [text-wrap:pretty]">
            {message}
          </div>
        </div>
        <Separator orientation="vertical" className="hidden lg:block lg:shrink-0" decorative />
        <aside
          className="flex w-full shrink-0 flex-col border-t border-zinc-100 pt-5 lg:w-[min(100%,260px)] lg:min-h-[320px] lg:border-t-0 lg:pt-0 lg:pl-6"
          aria-label={
            flowLabel === 'Expense'
              ? 'Top expense categories for the selected period'
              : 'Top income categories for the selected period'
          }
        >
          <p className="text-xs font-medium text-foreground">Top categories</p>
          <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">
            {topCategoryCaption}
          </p>
          <p className="mt-4 text-xs text-muted-foreground">No category breakdown for this view.</p>
        </aside>
      </div>
    </>
  )
}

function iconLabelFromCategoryPath(path: string): string {
  const sp = splitCategoryPath(path)
  if (!sp) return path.trim() || 'Category'
  return sp.child ?? sp.parent
}

function monthDayIsoRange(todayIso: string): string[] {
  const [yearStr, monthStr] = todayIso.split('-')
  const year = Number(yearStr)
  const month = Number(monthStr)
  if (!Number.isFinite(year) || !Number.isFinite(month)) return []
  const days = new Date(Date.UTC(year, month, 0)).getUTCDate()
  return Array.from({ length: days }, (_, index) => {
    const day = String(index + 1).padStart(2, '0')
    return `${yearStr}-${monthStr}-${day}`
  })
}

function pickHoverDatasetElement(
  chart: ChartJS,
  event: ChartEvent,
  items: { index: number; datasetIndex: number }[]
): { index: number; datasetIndex: number } | null {
  if (items.length === 0) return null
  if (items.length === 1) return items[0]!
  const pos = getRelativePosition(event, chart)
  let best = items[0]!
  let bestDist = Number.POSITIVE_INFINITY
  for (const el of items) {
    const meta = chart.getDatasetMeta(el.datasetIndex)
    const element = meta.data[el.index]
    if (!element) continue
    const { x, y } = element.getProps(['x', 'y'], true)
    const dx = pos.x - Number(x)
    const dy = pos.y - Number(y)
    const dist = dx * dx + dy * dy
    if (dist < bestDist) {
      bestDist = dist
      best = el
    }
  }
  return best
}

type SpendHoverColumnProps = {
  dateLabel: string
  amount: number
  /** Prior / gray comparison vs current period (semantic foreground). */
  tone: 'current' | 'prior'
}

function SpendHoverColumn({
  dateLabel,
  amount,
  tone,
}: SpendHoverColumnProps) {
  const isPrior = tone === 'prior'
  return (
    <div className="flex min-w-0 max-w-[220px] flex-col items-start text-left">
      <span
        className={cn(
          'mb-1 text-xs font-normal',
          isPrior ? 'text-zinc-400 dark:text-zinc-500' : 'text-muted-foreground'
        )}
      >
        {dateLabel}
      </span>
      <p
        className={cn(
          'text-xl font-light tabular-nums leading-none tracking-tight',
          /** Same token as headline KPI — never apply parent opacity here (opacity × zinc-900 ≈ gray). */
          isPrior ? 'text-zinc-500 dark:text-zinc-400' : 'text-foreground'
        )}
      >
        {formatCurrency(amount, 'HKD', SPEND_SUMMARY_CURRENCY)}
      </p>
    </div>
  )
}

type DailyRowBundle = {
  rows: { period: string; flow: number; prior: number }[]
  currentTotal: number
  priorTotal: number
  compareLabel: 'vs prior month' | 'vs prior week'
}

function buildDailyRowBundle(
  period: TrendPeriod,
  sortedOverviewDays: OverviewDayNorm[] | null,
  flowMode: SpendFlowMode,
  expenseOverview1m: ExpenseOverviewOneMonth | null | undefined,
  incomeOverview1m: IncomeOverviewOneMonth | null | undefined,
  todayIso: string
): DailyRowBundle | null {
  if (period !== '1m' && period !== '1w') return null
  if (!sortedOverviewDays?.length) return null
  const rowByDate = new Map((sortedOverviewDays ?? []).map((day) => [day.date, day]))
  if (period === '1m') {
    const monthDates = monthDayIsoRange(todayIso)
    const rows = monthDates.map((date) => {
      const day = rowByDate.get(date)
      return {
        period: date,
        flow: day?.flow ?? 0,
        prior: day?.prior ?? 0,
      }
    })
    const currentTotal = rows.reduce((sum, row) => sum + row.flow, 0)
    const priorTotal =
      flowMode === 'expense'
        ? (expenseOverview1m?.prior_window_total_expense ?? 0)
        : (incomeOverview1m?.prior_window_total_income ?? 0)
    return {
      rows,
      currentTotal,
      priorTotal,
      compareLabel: 'vs prior month',
    }
  }
  if (!sortedOverviewDays?.length) return null
  const slice = sortedOverviewDays
    .map((d) => ({
      period: d.date,
      flow: d.flow,
      prior: d.prior,
    }))
    .slice(-7)
  if (!slice.length) return null
  return {
    rows: slice,
    currentTotal: slice.reduce((s, r) => s + r.flow, 0),
    priorTotal: slice.reduce((s, r) => s + r.prior, 0),
    compareLabel: 'vs prior week',
  }
}

export interface SpendingSummaryCardProps {
  cashFlow: CashFlowItem[] | null | undefined
  isLoading: boolean
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  incomeOverview1m?: IncomeOverviewOneMonth | null
  /** Quant `metrics.top_expenses` — used for 3M+ expense tabs. */
  topExpenses?: [string, string][] | null
  incomeSummary?: [string, string][] | null
  kpiWindow: IncomeKpiWindow
  periodAnchorDate: Date
  spendTag?: string | undefined
  onSpendTagChange?: (tag: string | undefined) => void
  spendTagOptions?: string[]
  className?: string
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: overview card composes KPI + chart + tabs
export function SpendingSummaryCard({
  cashFlow,
  isLoading,
  expenseOverview1m,
  incomeOverview1m,
  topExpenses,
  incomeSummary,
  kpiWindow,
  periodAnchorDate,
  spendTag,
  onSpendTagChange,
  spendTagOptions = [],
  className,
}: SpendingSummaryCardProps) {
  const [flowMode, setFlowMode] = useState<SpendFlowMode>('expense')
  const [chartHoverPoint, setChartHoverPoint] = useState<ChartHoverPoint | null>(null)
  const chartHoverActiveRef = useRef(false)
  const suppressChartHoverRef = useRef(false)
  const flowModeIndex = flowMode === 'expense' ? 0 : 1
  const todayIso = useMemo(() => getLocalIsoDate(periodAnchorDate), [periodAnchorDate])
  const period = chartPeriodFromKpiWindow(kpiWindow)

  const chartTheme = flowMode === 'expense' ? CHART_EXPENSE : CHART_INCOME
  const selectedMonthPeriod = todayIso.slice(0, 7)

  const sortedOverviewDays = useMemo(() => {
    const norm = normalizeOverviewDays(flowMode, expenseOverview1m, incomeOverview1m)
    if (!norm?.length) return null
    return [...norm].sort((a, b) => a.date.localeCompare(b.date))
  }, [flowMode, expenseOverview1m, incomeOverview1m])

  const dailyRows = useMemo(
    () =>
      buildDailyRowBundle(
        period,
        sortedOverviewDays,
        flowMode,
        expenseOverview1m,
        incomeOverview1m,
        todayIso
      ),
    [period, sortedOverviewDays, flowMode, expenseOverview1m, incomeOverview1m, todayIso]
  )

  const monthlyRows = useMemo(() => {
    if (period === '1m' || period === '1w') return []
    if (!cashFlow?.length) return []
    const sorted = [...cashFlow].sort((a, b) => a.period.localeCompare(b.period))
    const anchorYear = periodAnchorDate.getFullYear()
    const anchorMonth = periodAnchorDate.getMonth() + 1
    const wantedPeriods =
      period === '3m'
        ? Array.from({ length: 3 }, (_, index) => {
            const month = Math.floor((anchorMonth - 1) / 3) * 3 + index + 1
            return `${anchorYear}-${String(month).padStart(2, '0')}`
          })
        : period === '1y'
          ? Array.from({ length: 12 }, (_, index) => {
              const month = String(index + 1).padStart(2, '0')
              return `${anchorYear}-${month}`
            })
          : sorted.map((row) => row.period)
    const wanted = new Set(wantedPeriods)

    return sorted
      .filter((row) => wanted.has(row.period))
      .map((row) => ({
        period: row.period,
        flow: flowMode === 'expense' ? row.expense : row.income,
      }))
  }, [cashFlow, period, flowMode, periodAnchorDate])

  const currentWindowRange = useMemo(
    () => buildCurrentWindowRange(period, dailyRows, monthlyRows, todayIso),
    [period, dailyRows, monthlyRows, todayIso]
  )

  const { data: currentWindowCategoryBreakdown } = useTransactionCategoryBreakdown({
    startDate: currentWindowRange?.startDate,
    endDate: currentWindowRange?.endDate,
    tag: spendTag,
    enabled: flowMode === 'expense' && currentWindowRange != null,
  })

  // biome-ignore lint/complexity/noExcessiveCognitiveComplexity: daily vs monthly branches
  const { chartPoints, headline, hasFlowSignal } = useMemo(() => {
    if (period === '1m' || period === '1w') {
      if (!dailyRows) return { chartPoints: [], headline: null, hasFlowSignal: false }
      const pts = dailyRows.rows.map((r) => ({
        t: new Date(`${r.period}T00:00:00Z`).getTime() / 1000,
        v: r.flow,
        priorV: r.prior,
      }))
      const signal = pts.some((p) => p.v > 1e-9)
      const delta = dailyRows.currentTotal - dailyRows.priorTotal
      const hl = {
        lastV: dailyRows.currentTotal,
        delta,
        pct: dailyRows.priorTotal > 1e-9 ? (delta / dailyRows.priorTotal) * 100 : null,
        label: dailyRows.compareLabel,
      }
      return { chartPoints: pts, headline: hl, hasFlowSignal: signal }
    }
    if (monthlyRows.length === 0) return { chartPoints: [], headline: null, hasFlowSignal: false }
    const pts = monthlyRows.map((r) => ({
      t: ledgerPeriodToUtcMs(`${r.period}-01`) / 1000,
      v: r.flow,
      priorV: 0,
    }))
    const signal = pts.some((p) => p.v > 1e-9)

    /** Sum of flows in the chart window (matches bar/line heights). */
    const windowTotal = monthlyRows.reduce((sum, r) => sum + r.flow, 0)
    const n = monthlyRows.length

    let delta: number | null = null
    let pct: number | null = null
    let label: string

    if (period === 'all') {
      label = 'All recorded months'
    } else if (cashFlow?.length) {
      const sortedCf = [...cashFlow].sort((a, b) => a.period.localeCompare(b.period))
      /** Months immediately before the chart window (may be shorter than n if history is thin). */
      const priorSlice = sortedCf.length > n ? sortedCf.slice(-2 * n, -n) : []
      const priorWindowTotal =
        priorSlice.length > 0
          ? priorSlice.reduce((sum, r) => sum + (flowMode === 'expense' ? r.expense : r.income), 0)
          : null

      if (priorWindowTotal != null) {
        delta = windowTotal - priorWindowTotal
        pct = priorWindowTotal > 1e-9 ? (delta / priorWindowTotal) * 100 : null
      }

      const priorMonths = priorSlice.length
      if (priorMonths > 0 && priorMonths !== n) {
        label = priorMonths === 1 ? 'vs prior month' : `vs prior ${priorMonths} months`
      } else {
        label =
          n === 12
            ? 'vs prior 12 months'
            : n === 6
              ? 'vs prior 6 months'
              : n === 3
                ? 'vs prior 3 months'
                : `vs prior ${n} months`
      }
    } else {
      label =
        n === 12
          ? 'vs prior 12 months'
          : n === 6
            ? 'vs prior 6 months'
            : n === 3
              ? 'vs prior 3 months'
              : `vs prior ${n} months`
    }

    const hl = { lastV: windowTotal, delta, pct, label }
    return { chartPoints: pts, headline: hl, hasFlowSignal: signal }
  }, [period, dailyRows, monthlyRows, cashFlow, flowMode])

  const chartLabels = useMemo(
    () =>
      chartPoints.map((p) => {
        const d = new Date(p.t * 1000)
        if (period === '1w') {
          return d.toLocaleDateString('en-HK', { weekday: 'short', month: 'short', day: 'numeric' })
        }
        if (period === '1m') {
          return d.toLocaleDateString('en-HK', { month: 'short', day: 'numeric' })
        }
        return d.toLocaleDateString('en-HK', { month: 'short', year: '2-digit' })
      }),
    [chartPoints, period]
  )

  const chartValues = useMemo(() => chartPoints.map((p) => p.v), [chartPoints])
  const chartKey = `${period}-${flowMode}-${selectedMonthPeriod}-${periodAnchorDate.getFullYear()}-${periodAnchorDate.getMonth()}`
  const resolvedFocusIndex = useMemo(() => {
    const n = chartValues.length
    if (n === 0) return 0
    if (chartHoverPoint != null && chartHoverPoint.index >= 0 && chartHoverPoint.index < n) {
      return chartHoverPoint.index
    }
    return n - 1
  }, [chartValues.length, chartHoverPoint])

  const focusValue = chartValues.length === 0 ? null : chartValues[resolvedFocusIndex]
  const hoverLabel = chartHoverPoint == null ? null : (chartLabels[resolvedFocusIndex] ?? null)

  const focusDayCategories = useMemo(() => {
    if (period !== '1m' && period !== '1w') return []
    if (!dailyRows?.rows.length || !sortedOverviewDays?.length) return []
    const idx =
      resolvedFocusIndex >= 0 && resolvedFocusIndex < dailyRows.rows.length
        ? resolvedFocusIndex
        : dailyRows.rows.length - 1
    const date = dailyRows.rows[idx]?.period
    const day = sortedOverviewDays.find((d) => d.date === date)
    return day?.byCategory ?? []
  }, [period, dailyRows, sortedOverviewDays, resolvedFocusIndex])
  const topCategoryList = useMemo((): SpendSummaryTopCategory[] => {
    if (flowMode === 'expense') {
      const breakdownRows = topCategoriesFromBreakdownItems(currentWindowCategoryBreakdown?.items)
      if (breakdownRows.length > 0) return breakdownRows
      if (period === '1w' || period === '1m') {
        if (!dailyRows?.rows.length || !sortedOverviewDays?.length) return []
        const dates = new Set(dailyRows.rows.map((r) => r.period))
        return aggregateCategoriesFromDayRange(sortedOverviewDays, dates)
      }
      return topCategoriesFromQuantTuples(topExpenses)
    }
    return topCategoriesFromQuantTuples(incomeSummary)
  }, [
    flowMode,
    currentWindowCategoryBreakdown,
    period,
    dailyRows,
    sortedOverviewDays,
    topExpenses,
    incomeSummary,
  ])
  const hoverCategories =
    period === '1m' || period === '1w'
      ? focusDayCategories
      : topCategoryList.map((category) => ({
          category_path: category.categoryPath,
          amount: category.amount,
          icon_key: category.iconKey ?? null,
        }))

  const topCategoryCaption = useMemo(() => {
    if (period === '1w') return 'This week'
    if (period === '1m') return 'This month'
    return flowMode === 'expense' ? 'All recorded expenses' : 'All recorded income'
  }, [period, flowMode])

  const flowLabel = flowMode === 'expense' ? 'Expense' : 'Income'
  const summaryTitle = flowMode === 'expense' ? 'Expense summary' : 'Income summary'

  const applySpendChartHover = useCallback(
    (chart: ChartJS, evt: ChartEvent, elements: { index: number; datasetIndex: number }[]) => {
      const nativeEvent = evt.native as MouseEvent | PointerEvent | undefined
      const eventX = nativeEvent?.offsetX
      const eventY = nativeEvent?.offsetY
      const area = chart.chartArea
      if (suppressChartHoverRef.current) {
        setSpendingChartHoverIndex(chart, null)
        setChartHoverPoint(null)
        return
      }
      if (
        typeof eventX === 'number' &&
        typeof eventY === 'number' &&
        (eventX < area.left || eventX > area.right || eventY < area.top || eventY > area.bottom)
      ) {
        chartHoverActiveRef.current = false
        setSpendingChartHoverIndex(chart, null)
        setChartHoverPoint(null)
        return
      }
      chartHoverActiveRef.current = true
      const picked = pickHoverDatasetElement(chart, evt, elements)
      const idx = picked?.index ?? null
      setSpendingChartHoverIndex(chart, idx)
      if (picked == null) {
        setChartHoverPoint(null)
        return
      }
      const element = chart.getDatasetMeta(picked.datasetIndex).data[picked.index]
      if (!element) {
        setChartHoverPoint(null)
        return
      }
      const { x, y } = element.getProps(['x', 'y'], true)
      const chartArea = chart.chartArea
      const cardWidth = 184
      const cardHeight = 88
      const gap = 12
      const rawX = Number(x) + gap
      const xMax = Math.max(gap, chartArea.right - cardWidth - gap)
      const nextX = Math.min(Math.max(rawX, chartArea.left + gap), xMax)
      const rawY = Number(y) - cardHeight - gap
      const nextY =
        rawY < chartArea.top ? Number(y) + gap : Math.min(rawY, chartArea.bottom - cardHeight)
      if (!chartHoverActiveRef.current) return
      setChartHoverPoint({ index: picked.index, x: nextX, y: nextY })
    },
    []
  )

  const clearSpendSummaryHover = useCallback(() => {
    chartHoverActiveRef.current = false
    suppressChartHoverRef.current = true
    setChartHoverPoint(null)
  }, [])

  const resumeSpendSummaryHover = useCallback(() => {
    suppressChartHoverRef.current = false
  }, [])

  // biome-ignore lint/correctness/useExhaustiveDependencies: clear hover when chart data rebuilds
  useEffect(() => {
    setChartHoverPoint(null)
  }, [chartPoints, period, flowMode])

  const sharedSpendScales = useMemo(
    () => ({
      x: {
        border: { display: false },
        grid: { display: false },
        ticks: {
          color: '#a1a1aa',
          font: { size: 10, family: '"Inter Variable", ui-sans-serif, system-ui' },
          maxRotation: 0,
          maxTicksLimit: period === '1w' ? 7 : period === '1m' ? 8 : undefined,
        },
      },
      y: {
        border: { display: false },
        grid: {
          color:
            flowMode === 'income'
              ? 'rgba(156, 189, 143, 0.2)'
              : 'rgba(161, 161, 170, 0.2)',
          tickBorderDash: [4, 4],
        },
        ticks: {
          color: '#a1a1aa',
          font: { size: 10, family: '"Inter Variable", ui-sans-serif, system-ui' },
          callback: (value: string | number) =>
            formatCurrency(Number(value), 'HKD', SPEND_SUMMARY_CURRENCY),
        },
      },
    }),
    [period, flowMode]
  )

  const lineChartOptions = useMemo((): ChartOptions<'line'> => {
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'index', intersect: false },
      onHover: (evt, elements, chart) => {
        applySpendChartHover(chart as ChartJS, evt, elements)
      },
      plugins: {
        legend: { display: false },
        tooltip: { enabled: false },
        spendingCrosshair: { onLeave: clearSpendSummaryHover },
      } as unknown as ChartOptions<'line'>['plugins'],
      scales: sharedSpendScales,
    }
  }, [applySpendChartHover, clearSpendSummaryHover, sharedSpendScales])

  const lineChartData = useMemo((): ChartData<'line'> => {
    const stroke = chartTheme.stroke
    const fillTop = chartTheme.fillTop
    const datasets: ChartData<'line'>['datasets'] = [
      {
        label: flowLabel,
        data: chartValues,
        order: 2,
        borderColor: stroke,
        borderCapStyle: 'round',
        borderJoinStyle: 'round',
        borderWidth: 2.25,
        pointRadius: 0,
        pointHoverRadius: 3,
        pointHoverBorderWidth: 2,
        pointHoverBackgroundColor: '#fff',
        pointHoverBorderColor: stroke,
        fill: true,
        backgroundColor: (ctx: { chart: ChartJS }) => {
          const c = ctx.chart
          const { chartArea } = c
          if (!chartArea) return 'transparent'
          const g = c.ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom)
          g.addColorStop(0, fillTop)
          g.addColorStop(1, 'rgba(0,0,0,0)')
          return g
        },
        tension: 0.4,
      },
    ]
    return {
      labels: chartLabels,
      datasets,
    }
  }, [chartLabels, chartValues, chartTheme, flowLabel])

  const emptyRangeCopy =
    flowMode === 'expense'
      ? 'No recorded expenses in this range.'
      : 'No recorded income in this range.'

  const deltaToneClass = (delta: number) => {
    if (flowMode === 'expense') {
      return delta <= 0 ? 'text-emerald-600' : 'text-rose-600'
    }
    return delta >= 0 ? 'text-emerald-600' : 'text-rose-600'
  }

  const tagFilterControl =
    onSpendTagChange != null ? (
      <Select
        value={spendTag ?? '__all__'}
        onValueChange={(v) =>
          onSpendTagChange(v === '__all__' ? undefined : longBusinessTagLabel(v))
        }
      >
        <SelectTrigger
          className="h-10 w-full min-w-[9.5rem] max-w-[14rem] text-xs sm:w-[min(14rem,100%)]"
          aria-label="Filter by budget tag"
        >
          <SelectValue placeholder="Tag" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="__all__">All</SelectItem>
          {spendTagOptions.map((t) => (
            <SelectItem key={t} value={t}>
              {longBusinessTagLabel(t)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    ) : null

  const showHeadlineDeltaBand =
    headline != null && (headline.delta !== null || headline.pct != null)
  const showHeadlineMultiMonthLabelOnly =
    headline != null &&
    !showHeadlineDeltaBand &&
    (period === '3m' || period === '6m' || period === '1y')

  return (
    <Card
      className={cn(
        'rounded-[18px] border border-zinc-200/20 bg-[#F3F4F3] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]',
        className
      )}
    >
      <div className="flex min-w-0 flex-col">
        <div className="flex h-[29px] w-full shrink-0 items-center px-1 pr-[30px] pb-0 pt-0">
          <span className="text-xs font-normal text-muted-foreground">{summaryTitle}</span>
        </div>
        <Card className="min-w-0 overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
          <CardContent className="min-w-0 p-0">
            <div className="flex flex-col">
              <div className="min-w-0 flex flex-col gap-4 px-5 pr-[30px] pt-5">
                {isLoading ? (
                  <>
                    <SpendSummaryChartHeadlineReserve />
                    <div className="flex min-w-0 flex-col gap-6 lg:flex-row lg:items-stretch">
                      <div className="flex min-w-0 flex-1 flex-col">
                        <Skeleton className="h-[320px] w-full rounded-lg bg-zinc-100" />
                      </div>
                      <Separator
                        orientation="vertical"
                        className="hidden lg:block lg:shrink-0"
                        decorative
                      />
                      <aside
                        className="flex w-full shrink-0 flex-col border-t border-zinc-100 pt-5 lg:w-[min(100%,260px)] lg:min-h-[320px] lg:border-t-0 lg:pt-0 lg:pl-6"
                        aria-hidden
                      >
                        <Skeleton className="h-3 w-24 rounded-sm" />
                        <Skeleton className="mt-2 h-2.5 w-32 rounded-sm" />
                        <Skeleton className="mt-4 h-20 w-full rounded-sm" />
                      </aside>
                    </div>
                  </>
                ) : chartPoints.length === 0 ? (
                  <SpendChartEmptyLayout
                    message="No cash-flow data yet. Add transactions and run analysis."
                    topCategoryCaption={topCategoryCaption}
                    flowLabel={flowLabel}
                  />
                ) : !hasFlowSignal ? (
                  <SpendChartEmptyLayout
                    message={emptyRangeCopy}
                    topCategoryCaption={topCategoryCaption}
                    flowLabel={flowLabel}
                  />
                ) : (
                  <>
                    {headline ? (
                      <div className="flex flex-row flex-wrap items-start justify-between gap-3 sm:flex-nowrap">
                        <div className="min-w-0 shrink">
                          <p className="text-3xl font-light tabular-nums tracking-tight text-foreground">
                            {formatCurrency(headline.lastV, 'HKD', SPEND_SUMMARY_CURRENCY)}
                          </p>
                          <p
                            className="mt-1.5 flex flex-wrap items-baseline gap-x-2 text-sm leading-5 tabular-nums"
                            aria-hidden={
                              !showHeadlineDeltaBand && !showHeadlineMultiMonthLabelOnly
                                ? true
                                : undefined
                            }
                          >
                            {showHeadlineDeltaBand ? (
                              <>
                                <span
                                  className={deltaToneClass(headline.delta ?? headline.pct ?? 0)}
                                >
                                  {headline.delta != null ? (
                                    <>
                                      {headline.delta >= 0 ? '+' : ''}
                                      {formatCurrency(
                                        headline.delta,
                                        'HKD',
                                        SPEND_SUMMARY_CURRENCY
                                      )}
                                    </>
                                  ) : null}
                                  {headline.pct != null ? (
                                    <span className={headline.delta != null ? 'ml-1' : ''}>
                                      ({headline.pct >= 0 ? '+' : ''}
                                      {headline.pct.toFixed(1)}%)
                                    </span>
                                  ) : null}
                                </span>
                                <span className="text-muted-foreground">{headline.label}</span>
                              </>
                            ) : showHeadlineMultiMonthLabelOnly ? (
                              <span className="text-muted-foreground">{headline.label}</span>
                            ) : (
                              <span className="invisible inline-flex items-baseline gap-x-2">
                                +{formatCurrency(0, 'HKD', SPEND_SUMMARY_CURRENCY)}
                                <span className="text-muted-foreground">
                                  (0.0%) {headline.label}
                                </span>
                              </span>
                            )}
                          </p>
                        </div>
                        {focusValue != null ? (
                          <div
                            className="flex w-full shrink-0 flex-row items-start gap-5 border-t border-zinc-100 pt-3 text-left lg:w-[min(100%,260px)] lg:border-t-0 lg:pt-0 lg:pl-6"
                            aria-live="polite"
                          >
                            <SpendHoverColumn
                              tone="current"
                              dateLabel={
                                chartLabels.length > 0
                                  ? (chartLabels[resolvedFocusIndex] ?? '')
                                  : ''
                              }
                              amount={focusValue}
                            />
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    <div className="flex min-w-0 flex-col gap-6 lg:flex-row lg:items-stretch">
                      <div className="flex min-w-0 flex-1 flex-col">
                        <div
                          className="relative h-[320px] w-full min-w-0"
                          aria-label={`${flowLabel} from quant cash flow`}
                          onMouseEnter={resumeSpendSummaryHover}
                          onMouseLeave={clearSpendSummaryHover}
                          onPointerEnter={resumeSpendSummaryHover}
                          onPointerLeave={clearSpendSummaryHover}
                        >
                          {chartHoverPoint != null && focusValue != null && hoverLabel ? (
                            <SpendChartHoverCard
                              label={hoverLabel}
                              amount={focusValue}
                              flowLabel={flowLabel}
                              categories={hoverCategories}
                              x={chartHoverPoint.x}
                              y={chartHoverPoint.y}
                            />
                          ) : null}
                          <Line key={chartKey} data={lineChartData} options={lineChartOptions} />
                        </div>
                      </div>
                      <Separator
                        orientation="vertical"
                        className="hidden lg:block lg:shrink-0"
                        decorative
                      />
                      <aside
                        className="flex w-full shrink-0 flex-col border-t border-zinc-100 pt-5 lg:w-[min(100%,260px)] lg:border-t-0 lg:pt-0 lg:pl-6"
                        aria-label={
                          flowMode === 'expense'
                            ? 'Top expense categories for the selected period'
                            : 'Top income categories for the selected period'
                        }
                      >
                        <p className="text-xs font-medium text-foreground">Top categories</p>
                        <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">
                          {topCategoryCaption}
                        </p>
                        {topCategoryList.length === 0 ? (
                          <p className="mt-4 text-xs text-muted-foreground">
                            No category breakdown for this view.
                          </p>
                        ) : (
                          <ul className="mt-4 flex flex-col gap-3.5">
                            {topCategoryList.map((row) => {
                              const label = iconLabelFromCategoryPath(row.categoryPath)
                              const Icon = resolveCategoryIcon({
                                iconKey: row.iconKey ?? null,
                                label,
                              })
                              const money =
                                row.amountDisplay != null
                                  ? row.amountDisplay
                                  : formatCurrency(row.amount, 'HKD', SPEND_SUMMARY_CURRENCY)
                              return (
                                <li key={row.key}>
                                  <div className="flex items-center gap-2.5">
                                    <span
                                      className="flex shrink-0 text-muted-foreground"
                                      aria-hidden
                                    >
                                      <Icon
                                        {...CATEGORY_ICON_DISPLAY}
                                        size={16}
                                        className="block"
                                      />
                                    </span>
                                    <div className="min-w-0 flex-1">
                                      <p className="truncate text-xs font-medium leading-tight text-foreground">
                                        {label}
                                      </p>
                                      <p className="mt-0.5 text-xs tabular-nums text-muted-foreground">
                                        {money}
                                      </p>
                                    </div>
                                  </div>
                                </li>
                              )
                            })}
                          </ul>
                        )}
                      </aside>
                    </div>
                  </>
                )}
              </div>
              <div className="mt-2 flex flex-col gap-3 border-t border-border px-5 pb-4 pt-3 pr-[30px] sm:flex-row sm:flex-wrap sm:items-center sm:justify-start">
                <div className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center sm:justify-start sm:gap-2">
                  <Tabs
                    value={flowMode}
                    onValueChange={(v) => {
                      if (v === 'expense' || v === 'income') setFlowMode(v)
                    }}
                    className="flex w-full justify-center sm:w-auto sm:justify-start"
                    aria-label="Expense or income"
                  >
                    <TabsList className="relative flex h-10 overflow-hidden rounded-[12px] border-0 bg-[#F3F4F3] p-1 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]">
                      <span
                        aria-hidden
                        className="pointer-events-none absolute inset-y-1 left-1 w-20 rounded-lg bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)] transition-transform duration-200 ease-[cubic-bezier(0.2,0,0,1)]"
                        style={{ transform: `translateX(${flowModeIndex * 5}rem)` }}
                      />
                      <TabsTrigger
                        value="expense"
                        className="relative z-10 min-h-8 min-w-20 rounded-lg px-3 text-[12px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
                      >
                        Expense
                      </TabsTrigger>
                      <TabsTrigger
                        value="income"
                        className="relative z-10 min-h-8 min-w-20 rounded-lg px-3 text-[12px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
                      >
                        Income
                      </TabsTrigger>
                    </TabsList>
                  </Tabs>
                  {tagFilterControl}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </Card>
  )
}
