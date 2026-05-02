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
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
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
import type { ExpenseOverviewDayCategory } from '@/shared/api/generated/model/expenseOverviewDayCategory'
import type { ExpenseOverviewOneMonth } from '@/shared/api/generated/model/expenseOverviewOneMonth'
import type { IncomeOverviewOneMonth } from '@/shared/api/generated/model/incomeOverviewOneMonth'
import type { CashFlowItem } from '@/shared/api/types'
import { longBusinessTagLabel } from '@/shared/businessTags'
import type { ChartData, ChartEvent, Chart as ChartJS, ChartOptions } from 'chart.js'
import { getRelativePosition } from 'chart.js/helpers'
import type { LucideIcon } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Bar, Line } from 'react-chartjs-2'

/** Months of cash-flow history for Overview deepscan (API max 60). */
export const OVERVIEW_CASHFLOW_MONTHS = 60

const TOP_CATEGORY_COUNT = 5

const CHART_EXPENSE = { stroke: '#EAB308', fillTop: 'rgba(234, 179, 8, 0.22)' }
const CHART_INCOME = { stroke: '#0891B2', fillTop: 'rgba(8, 145, 178, 0.22)' }

export type TrendPeriod = '1w' | '1m' | '3m' | '6m' | '1y' | 'all'

export type SpendFlowMode = 'expense' | 'income'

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

const SPENDING_PERIOD_TABS: TrendPeriod[] = ['1w', '1m', '3m', '6m', '1y', 'all']

const PERIOD_LABELS: Record<TrendPeriod, string> = {
  '1w': 'W',
  '1m': 'This month',
  '3m': '3M',
  '6m': '6M',
  '1y': '1Y',
  all: 'ALL',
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
        <div className="flex max-w-[calc(440px+5rem)] shrink-0 flex-row items-start gap-5 pl-4 text-right">
          <div className="flex min-w-0 max-w-[220px] flex-col items-end text-right">
            <span className="mb-1 text-xs font-normal text-muted-foreground">Mon, 1 Jan</span>
            <p className="text-xl font-light tabular-nums leading-none tracking-tight text-foreground">
              {formatCurrency(0, 'HKD', SPEND_SUMMARY_CURRENCY)}
            </p>
            <div className="mt-2 flex min-h-8 w-full max-w-[220px] flex-row flex-nowrap justify-end">
              <div className="size-6 shrink-0 rounded-full border border-zinc-200/80 bg-zinc-50 ring-1 ring-white" />
            </div>
          </div>
          <div className="flex min-w-0 max-w-[220px] flex-col items-end text-right">
            <span className="mb-1 text-xs font-normal text-muted-foreground">Mon, 1 Jan</span>
            <p className="text-xl font-light tabular-nums leading-none tracking-tight text-foreground">
              {formatCurrency(0, 'HKD', SPEND_SUMMARY_CURRENCY)}
            </p>
            <div className="mt-2 flex min-h-8 w-full max-w-[220px] flex-row flex-nowrap justify-end">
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

/** Same calendar day in the previous month (DOM clamped), matching overview daily `prior_*` semantics. */
function priorComparisonIso(currentYmd: string): string {
  const [yStr, mStr, dStr] = currentYmd.split('-')
  const y = Number(yStr)
  const m = Number(mStr)
  const dom = Number(dStr)
  const monthIndex = m - 1
  let py = y
  let pmi = monthIndex - 1
  if (pmi < 0) {
    pmi = 11
    py -= 1
  }
  const dim = new Date(Date.UTC(py, pmi + 1, 0)).getUTCDate()
  const day = Math.min(dom, dim)
  return `${py}-${String(pmi + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

function formatOverviewDayLabel(period: TrendPeriod, ymd: string): string {
  const d = new Date(`${ymd}T00:00:00Z`)
  if (period === '1w') {
    return d.toLocaleDateString('en-HK', {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
    })
  }
  if (period === '1m') {
    return d.toLocaleDateString('en-HK', { month: 'short', day: 'numeric' })
  }
  return d.toLocaleDateString('en-HK', { month: 'short', year: '2-digit' })
}

function pickHoverDatasetElement(
  chart: ChartJS,
  event: ChartEvent,
  items: { index: number; datasetIndex: number }[]
): { index: number; datasetIndex: number } | null {
  if (items.length === 0) return null
  if (items.length === 1) return items[0]!
  const pos = getRelativePosition(event, chart)
  const isBar = (chart.config as { type?: string }).type === 'bar'
  let best = items[0]!
  let bestDist = Number.POSITIVE_INFINITY
  for (const el of items) {
    const meta = chart.getDatasetMeta(el.datasetIndex)
    const element = meta.data[el.index]
    if (!element) continue
    if (isBar) {
      const { x, y, base } = element.getProps(['x', 'y', 'base'], true)
      const cy = (Number(y) + Number(base)) / 2
      const dx = pos.x - Number(x)
      const dy = pos.y - cy
      const dist = dx * dx + dy * dy
      if (dist < bestDist) {
        bestDist = dist
        best = el
      }
    } else {
      const { x, y } = element.getProps(['x', 'y'], true)
      const dx = pos.x - Number(x)
      const dy = pos.y - Number(y)
      const dist = dx * dx + dy * dy
      if (dist < bestDist) {
        bestDist = dist
        best = el
      }
    }
  }
  return best
}

/** Light zinc chips only — Radix Avatar fallback defaults (`bg-muted`) can win inside portals / dark OS. */
function SpendCategoryIconChip({
  isPrior,
  size,
  Icon,
  overlapPrev,
  stackIndex,
  stackSize,
  title,
}: {
  isPrior: boolean
  size: 'sm' | 'md'
  Icon: LucideIcon
  overlapPrev?: boolean
  stackIndex?: number
  stackSize?: number
  title?: string
}) {
  const box = size === 'sm' ? 'size-6' : 'size-7'
  const iconPx = size === 'sm' ? 12 : 14
  return (
    <div
      className={cn(
        'flex shrink-0 items-center justify-center rounded-full border ring-1 ring-white',
        box,
        isPrior ? 'border-zinc-200/80 bg-zinc-50' : 'border-zinc-200/90 bg-zinc-100',
        overlapPrev ? '-ml-1.5' : false
      )}
      style={
        stackIndex != null && stackSize != null ? { zIndex: stackSize - stackIndex } : undefined
      }
      title={title}
    >
      <Icon
        {...CATEGORY_ICON_DISPLAY}
        size={iconPx}
        aria-hidden
        className={cn('block', isPrior ? 'text-zinc-500' : 'text-zinc-600')}
      />
    </div>
  )
}

type SpendHoverColumnProps = {
  dateLabel: string
  amount: number
  categories: ExpenseOverviewDayCategory[]
  iconsAriaLabel?: string
  /** Prior / gray comparison vs current period (semantic foreground). */
  tone: 'current' | 'prior'
}

function SpendHoverColumn({
  dateLabel,
  amount,
  categories,
  iconsAriaLabel,
  tone,
}: SpendHoverColumnProps) {
  const isPrior = tone === 'prior'
  return (
    <div className="flex min-w-0 max-w-[220px] flex-col items-end text-right">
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
      <div
        className="mt-2 flex min-h-8 w-full max-w-[220px] flex-row flex-nowrap items-center justify-end"
        aria-label={iconsAriaLabel}
      >
        {categories.map((c, i) => {
          const label = iconLabelFromCategoryPath(c.category_path)
          const Icon = resolveCategoryIcon({
            iconKey: c.icon_key,
            label,
          })
          return (
            <SpendCategoryIconChip
              key={`${c.category_path}-${i}`}
              isPrior={isPrior}
              size="sm"
              Icon={Icon}
              overlapPrev={i > 0}
              stackIndex={i}
              stackSize={categories.length}
              title={`${label} · ${formatCurrency(c.amount ?? 0, 'HKD', SPEND_SUMMARY_CURRENCY)}`}
            />
          )
        })}
      </div>
    </div>
  )
}

function SpendBarDetailBody({
  dateLabel,
  seriesCaption,
  tone,
  amount,
  categories,
}: {
  dateLabel: string
  seriesCaption: string
  tone: 'current' | 'prior'
  amount: number
  categories: ExpenseOverviewDayCategory[]
}) {
  const isPrior = tone === 'prior'
  return (
    <div className="flex flex-col gap-3">
      <div>
        <p className="text-xs font-medium text-muted-foreground">{seriesCaption}</p>
        <p
          className={cn(
            'mt-0.5 text-sm font-normal tabular-nums',
            isPrior ? 'text-zinc-500' : 'text-foreground'
          )}
        >
          {dateLabel}
        </p>
      </div>
      <p
        className={cn(
          'text-2xl font-light tabular-nums tracking-tight',
          isPrior ? 'text-zinc-500 dark:text-zinc-400' : 'text-foreground'
        )}
      >
        {formatCurrency(amount, 'HKD', SPEND_SUMMARY_CURRENCY)}
      </p>
      {categories.length > 0 ? (
        <ul className="flex max-h-[40vh] flex-col gap-2 overflow-y-auto border-t border-border pt-3">
          {categories.map((c, i) => {
            const label = iconLabelFromCategoryPath(c.category_path)
            const Icon = resolveCategoryIcon({
              iconKey: c.icon_key,
              label,
            })
            return (
              <li key={`${c.category_path}-${i}`} className="flex items-center gap-2">
                <SpendCategoryIconChip isPrior={isPrior} size="md" Icon={Icon} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs text-foreground">{label}</p>
                  <p className="text-xs tabular-nums text-muted-foreground">
                    {formatCurrency(c.amount ?? 0, 'HKD', SPEND_SUMMARY_CURRENCY)}
                  </p>
                </div>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="text-xs text-muted-foreground">No category breakdown for this day.</p>
      )}
    </div>
  )
}

type DailyRowBundle = {
  rows: { period: string; flow: number; prior: number }[]
  currentTotal: number
  priorTotal: number
  compareLabel: 'vs prior month (MTD)' | 'vs prior week'
}

function buildDailyRowBundle(
  period: TrendPeriod,
  sortedOverviewDays: OverviewDayNorm[] | null,
  flowMode: SpendFlowMode,
  expenseOverview1m: ExpenseOverviewOneMonth | null | undefined,
  incomeOverview1m: IncomeOverviewOneMonth | null | undefined
): DailyRowBundle | null {
  if (period !== '1m' && period !== '1w') return null
  if (!sortedOverviewDays?.length) return null
  const rows = sortedOverviewDays.map((d) => ({
    period: d.date,
    flow: d.flow,
    prior: d.prior,
  }))
  if (period === '1m') {
    const currentTotal =
      flowMode === 'expense'
        ? (expenseOverview1m?.current_window_total_expense ?? 0)
        : (incomeOverview1m?.current_window_total_income ?? 0)
    const priorTotal =
      flowMode === 'expense'
        ? (expenseOverview1m?.prior_window_total_expense ?? 0)
        : (incomeOverview1m?.prior_window_total_income ?? 0)
    return {
      rows,
      currentTotal,
      priorTotal,
      compareLabel: 'vs prior month (MTD)',
    }
  }
  const slice = rows.slice(-7)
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
  spendTag,
  onSpendTagChange,
  spendTagOptions = [],
  className,
}: SpendingSummaryCardProps) {
  const [period, setPeriod] = useState<TrendPeriod>('1w')
  const [flowMode, setFlowMode] = useState<SpendFlowMode>('expense')
  const [focusIndex, setFocusIndex] = useState<number | null>(null)
  const [focusSeries, setFocusSeries] = useState<'current' | 'prior' | null>(null)
  const [barDetailOpen, setBarDetailOpen] = useState(false)
  const [barDetailIndex, setBarDetailIndex] = useState<number | null>(null)
  const barChartWrapRef = useRef<HTMLDivElement>(null)
  const todayIso = useMemo(() => getLocalIsoDate(), [])

  const chartTheme = flowMode === 'expense' ? CHART_EXPENSE : CHART_INCOME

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
        incomeOverview1m
      ),
    [period, sortedOverviewDays, flowMode, expenseOverview1m, incomeOverview1m]
  )

  const monthlyRows = useMemo(() => {
    if (period === '1m' || period === '1w') return []
    if (!cashFlow?.length) return []
    const sorted = [...cashFlow].sort((a, b) => a.period.localeCompare(b.period))
    let sliceLen = sorted.length
    if (period === '3m') sliceLen = 3
    else if (period === '6m') sliceLen = 6
    else if (period === '1y') sliceLen = 12

    return sorted.slice(-sliceLen).map((row) => ({
      period: row.period,
      flow: flowMode === 'expense' ? row.expense : row.income,
    }))
  }, [cashFlow, period, flowMode])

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
      const signal = pts.some((p) => p.v > 1e-9 || p.priorV > 1e-9)
      const delta = dailyRows.currentTotal - dailyRows.priorTotal
      const pct = dailyRows.priorTotal > 1e-9 ? (delta / dailyRows.priorTotal) * 100 : null
      const hl = {
        lastV: dailyRows.currentTotal,
        delta,
        pct,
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
  const priorChartValues = useMemo(() => chartPoints.map((p) => p.priorV), [chartPoints])

  const resolvedFocusIndex = useMemo(() => {
    const n = chartValues.length
    if (n === 0) return 0
    if (focusIndex != null && focusIndex >= 0 && focusIndex < n) return focusIndex
    return n - 1
  }, [chartValues.length, focusIndex])

  const focusValue = chartValues.length === 0 ? null : chartValues[resolvedFocusIndex]

  const focusPriorValue =
    chartValues.length === 0 || (period !== '1m' && period !== '1w')
      ? null
      : (priorChartValues[resolvedFocusIndex] ?? 0)

  const focusPriorDateLabel = useMemo(() => {
    if (period !== '1m' && period !== '1w') return ''
    const ymd = dailyRows?.rows[resolvedFocusIndex]?.period
    if (!ymd) return ''
    return formatOverviewDayLabel(period, priorComparisonIso(ymd))
  }, [period, dailyRows, resolvedFocusIndex])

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

  const focusPriorDayCategories = useMemo(() => {
    if (period !== '1m' && period !== '1w') return []
    if (!dailyRows?.rows.length || !sortedOverviewDays?.length) return []
    const idx =
      resolvedFocusIndex >= 0 && resolvedFocusIndex < dailyRows.rows.length
        ? resolvedFocusIndex
        : dailyRows.rows.length - 1
    const date = dailyRows.rows[idx]?.period
    const day = sortedOverviewDays.find((d) => d.date === date)
    return day?.priorByCategory ?? []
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

  const topCategoryCaption = useMemo(() => {
    if (period === '1w') return 'This week'
    if (period === '1m') return 'This month'
    return flowMode === 'expense' ? 'All recorded expenses' : 'All recorded income'
  }, [period, flowMode])

  const flowLabel = flowMode === 'expense' ? 'Expense' : 'Income'
  const summaryTitle = flowMode === 'expense' ? 'Expense summary' : 'Income summary'

  const applySpendChartHover = useCallback(
    (chart: ChartJS, evt: ChartEvent, elements: { index: number; datasetIndex: number }[]) => {
      const picked = pickHoverDatasetElement(chart, evt, elements)
      const idx = picked?.index ?? null
      setSpendingChartHoverIndex(chart, idx)
      if (picked != null) {
        setFocusIndex(picked.index)
        const dual = period === '1m' || period === '1w'
        setFocusSeries(dual && picked.datasetIndex === 1 ? 'prior' : 'current')
      } else {
        setFocusIndex(null)
        setFocusSeries(null)
      }
    },
    [period]
  )

  const clearSpendSummaryHover = useCallback(() => {
    setFocusIndex(null)
    setFocusSeries(null)
  }, [])

  const handleBarChartClick = useCallback((elements: { index: number }[]) => {
    if (elements.length === 0) {
      setBarDetailOpen(false)
      setBarDetailIndex(null)
      return
    }
    const dayIndex = elements[0]?.index
    if (dayIndex === undefined) return
    setBarDetailIndex(dayIndex)
    setBarDetailOpen(true)
  }, [])

  const barDetailDualPayload = useMemo(() => {
    if (barDetailIndex == null || barDetailIndex < 0 || barDetailIndex >= chartValues.length) {
      return null
    }
    const idx = barDetailIndex
    const ymd = dailyRows?.rows[idx]?.period
    const day = ymd ? sortedOverviewDays?.find((d) => d.date === ymd) : undefined
    const priorDateLabel = ymd ? formatOverviewDayLabel(period, priorComparisonIso(ymd)) : ''
    const currentDateLabel = chartLabels[idx] ?? ''
    return {
      prior: {
        dateLabel: priorDateLabel,
        seriesCaption: 'Prior period',
        tone: 'prior' as const,
        amount: priorChartValues[idx] ?? 0,
        categories: day?.priorByCategory ?? [],
      },
      current: {
        dateLabel: currentDateLabel,
        seriesCaption: flowLabel,
        tone: 'current' as const,
        amount: chartValues[idx] ?? 0,
        categories: day?.byCategory ?? [],
      },
    }
  }, [
    barDetailIndex,
    chartValues,
    priorChartValues,
    chartLabels,
    dailyRows,
    sortedOverviewDays,
    period,
    flowLabel,
  ])

  // biome-ignore lint/correctness/useExhaustiveDependencies: clear hover when chart data rebuilds
  useEffect(() => {
    setFocusIndex(null)
    setFocusSeries(null)
    setBarDetailOpen(false)
    setBarDetailIndex(null)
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
          maxTicksLimit: period === '1w' ? 7 : period === '1m' ? 6 : undefined,
        },
      },
      y: {
        border: { display: false },
        grid: { color: 'rgba(161, 161, 170, 0.2)', tickBorderDash: [4, 4] },
        ticks: {
          color: '#a1a1aa',
          font: { size: 10, family: '"Inter Variable", ui-sans-serif, system-ui' },
          callback: (value: string | number) =>
            formatCurrency(Number(value), 'HKD', SPEND_SUMMARY_CURRENCY),
        },
      },
    }),
    [period]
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

  const barChartOptions = useMemo((): ChartOptions<'bar'> => {
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'index', intersect: false },
      onHover: (evt, elements, chart) => {
        applySpendChartHover(chart as ChartJS, evt, elements)
        ;(chart as ChartJS).canvas.style.cursor = elements.length > 0 ? 'pointer' : 'default'
      },
      onClick: (_evt, elements) => {
        handleBarChartClick(elements)
      },
      plugins: {
        legend: { display: false },
        tooltip: { enabled: false },
        spendingCrosshair: { onLeave: clearSpendSummaryHover },
      } as unknown as ChartOptions<'bar'>['plugins'],
      datasets: {
        bar: {
          categoryPercentage: 0.72,
          barPercentage: 0.82,
        },
      },
      scales: sharedSpendScales,
    }
  }, [applySpendChartHover, clearSpendSummaryHover, handleBarChartClick, sharedSpendScales])

  const lineChartData = useMemo((): ChartData<'line'> => {
    const stroke = chartTheme.stroke
    const fillTop = chartTheme.fillTop
    const datasets: ChartData<'line'>['datasets'] = [
      {
        label: flowLabel,
        data: chartValues,
        order: 2,
        borderColor: stroke,
        borderWidth: 2,
        pointRadius: 0,
        pointHoverRadius: 0,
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
    if (period === '1m' || period === '1w') {
      datasets.push({
        label: 'Prior period',
        data: priorChartValues,
        order: 1,
        borderColor: 'rgba(161, 161, 170, 0.5)',
        borderWidth: 1.5,
        pointRadius: 0,
        pointHoverRadius: 0,
        fill: false,
        tension: 0.4,
      })
    }
    return {
      labels: chartLabels,
      datasets,
    }
  }, [chartLabels, chartValues, period, priorChartValues, chartTheme, flowLabel])

  const barChartData = useMemo((): ChartData<'bar'> => {
    const stroke = chartTheme.stroke
    return {
      labels: chartLabels,
      datasets: [
        {
          label: flowLabel,
          data: chartValues,
          order: 2,
          backgroundColor: stroke,
          borderColor: stroke,
          borderWidth: 0,
          borderRadius: 2,
          borderSkipped: false,
        },
        {
          label: 'Prior period',
          data: priorChartValues,
          order: 1,
          backgroundColor: 'rgba(161, 161, 170, 0.45)',
          borderColor: 'rgba(161, 161, 170, 0.55)',
          borderWidth: 0,
          borderRadius: 2,
          borderSkipped: false,
        },
      ],
    }
  }, [chartLabels, chartValues, priorChartValues, chartTheme, flowLabel])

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
        'rounded-[18px] border-zinc-200/50 bg-[#F3F4F3] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.03),0_8px_24px_rgba(0,0,0,0.04)]',
        className
      )}
    >
      <div className="flex min-w-0 flex-col">
        <div className="flex h-[29px] w-full shrink-0 items-center px-1 pr-[30px] pb-0 pt-0">
          <span className="text-xs font-normal text-muted-foreground">{summaryTitle}</span>
        </div>
        <Card className="min-w-0 overflow-hidden rounded-xl border-zinc-200/70 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.03]">
          <CardContent className="min-w-0 p-0">
            <Tabs
              value={period}
              onValueChange={(v) => setPeriod(v as TrendPeriod)}
              className="flex flex-col"
            >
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
                            className="flex shrink-0 flex-row items-start gap-5 pl-4 text-right"
                            aria-live="polite"
                          >
                            {(period === '1m' || period === '1w') &&
                            focusSeries === 'prior' &&
                            focusPriorValue != null ? (
                              <SpendHoverColumn
                                tone="prior"
                                dateLabel={focusPriorDateLabel}
                                amount={focusPriorValue}
                                categories={focusPriorDayCategories}
                                iconsAriaLabel={
                                  focusPriorDayCategories.length > 0
                                    ? 'Categories for the same calendar day in the prior month'
                                    : undefined
                                }
                              />
                            ) : null}
                            <SpendHoverColumn
                              tone="current"
                              dateLabel={
                                chartLabels.length > 0
                                  ? (chartLabels[resolvedFocusIndex] ?? '')
                                  : ''
                              }
                              amount={focusValue}
                              categories={focusDayCategories}
                              iconsAriaLabel={
                                focusDayCategories.length > 0
                                  ? 'Categories for this day'
                                  : undefined
                              }
                            />
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    <div className="flex min-w-0 flex-col gap-6 lg:flex-row lg:items-stretch">
                      <div className="flex min-w-0 flex-1 flex-col">
                        {period === '1m' || period === '1w' ? (
                          <>
                            <div
                              ref={barChartWrapRef}
                              className="relative h-[320px] w-full min-w-0"
                              aria-label={`${flowLabel} from quant cash flow`}
                            >
                              <Bar
                                key={`${period}-${flowMode}-bar`}
                                data={barChartData}
                                options={barChartOptions}
                              />
                            </div>
                            <Dialog
                              open={barDetailOpen}
                              onOpenChange={(open) => {
                                setBarDetailOpen(open)
                                if (!open) setBarDetailIndex(null)
                              }}
                            >
                              <DialogContent
                                showClose={false}
                                className="w-[min(42rem,calc(100vw-2rem))] max-w-[min(42rem,calc(100vw-2rem))] gap-0 p-6"
                              >
                                <DialogHeader className="sr-only">
                                  <DialogTitle>Day comparison detail</DialogTitle>
                                </DialogHeader>
                                {barDetailDualPayload != null ? (
                                  <div className="flex flex-col items-stretch gap-6 sm:flex-row sm:gap-8">
                                    <div className="min-w-0 flex-1">
                                      <SpendBarDetailBody
                                        dateLabel={barDetailDualPayload.prior.dateLabel}
                                        seriesCaption={barDetailDualPayload.prior.seriesCaption}
                                        tone={barDetailDualPayload.prior.tone}
                                        amount={barDetailDualPayload.prior.amount}
                                        categories={barDetailDualPayload.prior.categories}
                                      />
                                    </div>
                                    <div className="min-w-0 flex-1">
                                      <SpendBarDetailBody
                                        dateLabel={barDetailDualPayload.current.dateLabel}
                                        seriesCaption={barDetailDualPayload.current.seriesCaption}
                                        tone={barDetailDualPayload.current.tone}
                                        amount={barDetailDualPayload.current.amount}
                                        categories={barDetailDualPayload.current.categories}
                                      />
                                    </div>
                                  </div>
                                ) : null}
                              </DialogContent>
                            </Dialog>
                          </>
                        ) : (
                          <div
                            className="relative h-[320px] w-full min-w-0"
                            aria-label={`${flowLabel} from quant cash flow`}
                          >
                            <Line
                              key={`${period}-${flowMode}`}
                              data={lineChartData}
                              options={lineChartOptions}
                            />
                          </div>
                        )}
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
              <div className="mt-2 flex flex-col gap-3 border-t border-border px-5 pb-4 pt-3 pr-[30px] sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
                <div className="flex justify-center sm:justify-start">
                  <TabsList className="h-auto flex-wrap justify-start gap-0">
                    {SPENDING_PERIOD_TABS.map((p) => (
                      <TabsTrigger key={p} value={p} className="min-h-10 text-xs">
                        {PERIOD_LABELS[p]}
                      </TabsTrigger>
                    ))}
                  </TabsList>
                </div>
                <div className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center sm:justify-end sm:gap-2">
                  <Tabs
                    value={flowMode}
                    onValueChange={(v) => {
                      if (v === 'expense' || v === 'income') setFlowMode(v)
                    }}
                    className="flex w-full justify-center sm:w-auto sm:justify-end"
                    aria-label="Expense or income"
                  >
                    <TabsList className="h-auto gap-0 p-1">
                      <TabsTrigger value="expense" className="min-h-10 text-xs">
                        Expense
                      </TabsTrigger>
                      <TabsTrigger value="income" className="min-h-10 text-xs">
                        Income
                      </TabsTrigger>
                    </TabsList>
                  </Tabs>
                  {tagFilterControl}
                </div>
              </div>
            </Tabs>
          </CardContent>
        </Card>
      </div>
    </Card>
  )
}
