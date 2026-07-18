import {
  BudgetCompositionStrip,
  createBudgetCompositionColorMap,
} from '@/components/budgeting/BudgetCompositionStrip'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import {
  NET_WORTH_DOWN_COLOR,
  NET_WORTH_UP_COLOR,
  NetWorthTrendChart,
  compareMonthlySnapshots,
  parseSnapshotMonth,
  percentile,
} from '@/components/dashboard/NetWorthTrendChart'
import { formatPeriodRangeLabel } from '@/components/transactions/PeriodSelector'
import {
  useTransactionCategoryBreakdown,
  useTransactionSummary,
} from '@/components/transactions/api'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import {
  DAILY_TREND_MAX_DAYS,
  addCalendarDays,
  daySpanInclusive,
  formatLocalDate,
  getComparisonSummaryParams,
  parseLocalYmd,
} from '@/components/transactions/periodRange'
import type { TransactionCategoryBreakdownItem } from '@/components/transactions/types'
import { MetricCard } from '@/components/ui/MetricCard'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { CashFlowItem } from '@/shared/api/generated/model/cashFlowItem'
import type { ExpenseOverviewOneMonth } from '@/shared/api/generated/model/expenseOverviewOneMonth'
import type { IncomeOverviewOneMonth } from '@/shared/api/generated/model/incomeOverviewOneMonth'
import type { MonthlySnapshot } from '@/shared/api/generated/model/monthlySnapshot'
import type { ResilienceFloor } from '@/shared/api/generated/model/resilienceFloor'
import NumberFlow, { type Format } from '@number-flow/react'
import { type ReactNode, useMemo, useState } from 'react'

const TOP_CATEGORY_COUNT = 5

const SPEND_DELTA_LOCALES = 'en-HK'
const SPEND_DELTA_PERCENT_FORMAT: Format = {
  style: 'percent',
  maximumFractionDigits: 1,
  minimumFractionDigits: 0,
  signDisplay: 'never',
}

type SpendOverviewCategory = {
  key: string
  categoryPath: string
  amount: number
  iconKey?: string | null
}

export interface OverviewWealthSpendPanelProps {
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  resilienceFloor?: ResilienceFloor | null
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  incomeOverview1m?: IncomeOverviewOneMonth | null
  /** Monthly income/expense rollups — powers the Expenses / Income chart views. */
  cashFlow?: CashFlowItem[] | null
  /** Live ledger net worth — endpoint for daily NW walks ending today. */
  liveNetWorth?: number | null
  /** Resolved YYYY-MM-DD bounds from the Overview PeriodSelector. */
  startDate?: string
  endDate?: string
  isLoading: boolean
  baseCurrency?: string
  className?: string
}

export interface OverviewWealthTrendPanelProps {
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  resilienceFloor?: ResilienceFloor | null
  /** Daily expense series — enables day-granularity when the page range is short. */
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  /** Daily income series — enables day-granularity when the page range is short. */
  incomeOverview1m?: IncomeOverviewOneMonth | null
  /** Monthly income/expense rollups — powers the Expenses / Income chart views. */
  cashFlow?: CashFlowItem[] | null
  /** Live ledger net worth — endpoint for daily NW walks ending today. */
  liveNetWorth?: number | null
  /** Resolved YYYY-MM-DD bounds from the page PeriodSelector (drives the chart). */
  startDate?: string
  endDate?: string
  isLoading: boolean
  baseCurrency?: string
  className?: string
}

/** Which series the wealth trend chart plots. */
export type WealthTrendMetric = 'net_worth' | 'expense' | 'income'

const TREND_METRIC_LABELS: Record<WealthTrendMetric, string> = {
  // biome-ignore lint/style/useNamingConvention: keyed by WealthTrendMetric values.
  net_worth: 'Net worth',
  expense: 'Expenses',
  income: 'Income',
}

const ISO_DAY_PATTERN = /^\d{4}-\d{2}-\d{2}$/

export interface OverviewSpendingPanelProps {
  /** Resolved YYYY-MM-DD bounds from the Overview PeriodSelector. */
  startDate?: string
  endDate?: string
  isLoading: boolean
  baseCurrency?: string
  className?: string
}

const MONEY_OPTIONS = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
}

const LEDGER_CATEGORY_PATH_SEP = ' / '

/** Filter monthly/daily snapshots to the page PeriodSelector range. */
function filterSnapshotsByDateRange(
  data: MonthlySnapshot[] | null | undefined,
  startDate?: string,
  endDate?: string
): MonthlySnapshot[] {
  const sorted = [...(data ?? [])].sort(compareMonthlySnapshots)
  if (!startDate || !endDate) return sorted
  const startYm = startDate.slice(0, 7)
  const endYm = endDate.slice(0, 7)
  return sorted.filter((row) => {
    if (ISO_DAY_PATTERN.test(row.month)) {
      return row.month >= startDate && row.month <= endDate
    }
    const parsed = parseSnapshotMonth(row.month)
    if (!parsed) return false
    const ym = `${parsed.getUTCFullYear()}-${String(parsed.getUTCMonth() + 1).padStart(2, '0')}`
    return ym >= startYm && ym <= endYm
  })
}

function expenseTopLevelPathFromLedger(fullPath: string): string {
  const raw = fullPath.trim() || 'Uncategorized'
  const idx = raw.indexOf(LEDGER_CATEGORY_PATH_SEP)
  if (idx === -1) return raw
  return raw.slice(0, idx).trim() || 'Uncategorized'
}

function iconLabelFromCategoryPath(path: string): string {
  const sp = splitCategoryPath(path)
  if (!sp) return path.trim() || 'Category'
  return sp.child ?? sp.parent
}

function categoriesFromBreakdownItems(
  items: TransactionCategoryBreakdownItem[] | null | undefined
): SpendOverviewCategory[] {
  if (!items?.length) return []
  const map = new Map<string, SpendOverviewCategory>()
  for (const item of items) {
    const fullPath =
      item.category_path?.trim() ||
      item.category_name?.trim() ||
      item.category?.trim() ||
      'Uncategorized'
    const parent = expenseTopLevelPathFromLedger(fullPath)
    const key = `rollup:${parent}`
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

/**
 * Period-scoped spend model driven by the shared PeriodSelector range:
 * total + prior via `/transactions/summary`, top categories via
 * `/transactions/category-breakdown` (journal SSOT, same as the KPI row).
 */
function useSpendOverview({
  startDate,
  endDate,
}: {
  startDate?: string
  endDate?: string
}) {
  const hasRange = Boolean(startDate && endDate)
  const { data: summaryData } = useTransactionSummary({
    startDate,
    endDate,
    enabled: hasRange,
  })
  const comparisonParams = useMemo(
    () => getComparisonSummaryParams(startDate, endDate),
    [startDate, endDate]
  )
  const { data: priorSummaryData } = useTransactionSummary({
    ...(comparisonParams ?? {}),
    enabled: comparisonParams !== null,
  })
  const { data: categoryBreakdown } = useTransactionCategoryBreakdown({
    startDate,
    endDate,
    enabled: hasRange,
  })

  return useMemo(
    () => ({
      total: summaryData?.expense ?? 0,
      prior: priorSummaryData?.expense ?? null,
      categories: categoriesFromBreakdownItems(categoryBreakdown?.items),
    }),
    [summaryData?.expense, priorSummaryData?.expense, categoryBreakdown?.items]
  )
}

function pctDelta(current: number, prior: number | null): number | null {
  if (prior == null || Math.abs(prior) < 1e-9) return null
  return ((current - prior) / prior) * 100
}

interface NetWorthPeriodStats {
  current: number
  currentMonth: string
  start: number
  startMonth: string
  change: number
  changePct: number | null
  high: number
  low: number
  p70: number
  p75: number
  p90: number
  allTimeHigh: number
  allTimeLow: number
}

function computeNetWorthPeriodStats(
  visible: MonthlySnapshot[],
  allSnapshots: MonthlySnapshot[] | null | undefined
): NetWorthPeriodStats | null {
  if (visible.length === 0) return null

  const all = [...(allSnapshots ?? [])].sort(compareMonthlySnapshots)
  const first = visible[0]
  const last = visible[visible.length - 1]
  const visibleValues = visible.map((row) => row.net_worth)
  // All-time extremes cover history plus the visible slice (daily points can
  // exceed month-end snapshots).
  const allValues = [...all.map((row) => row.net_worth), ...visibleValues]
  const change = last.net_worth - first.net_worth

  return {
    current: last.net_worth,
    currentMonth: last.month,
    start: first.net_worth,
    startMonth: first.month,
    change,
    changePct: Math.abs(first.net_worth) < 1e-9 ? null : (change / Math.abs(first.net_worth)) * 100,
    high: Math.max(...visibleValues),
    low: Math.min(...visibleValues),
    p70: percentile(visibleValues, 0.7),
    p75: percentile(visibleValues, 0.75),
    p90: percentile(visibleValues, 0.9),
    allTimeHigh: Math.max(...allValues),
    allTimeLow: Math.min(...allValues),
  }
}

/**
 * Flow (income/expense) header stats: hero is the period sum, not the last
 * bucket. Endpoint-to-endpoint change is omitted (misleading for flows).
 */
function computeFlowPeriodStats(
  visible: MonthlySnapshot[],
  allSnapshots: MonthlySnapshot[] | null | undefined
): NetWorthPeriodStats | null {
  if (visible.length === 0) return null

  const all = [...(allSnapshots ?? [])].sort(compareMonthlySnapshots)
  const first = visible[0]
  const last = visible[visible.length - 1]
  const visibleValues = visible.map((row) => row.net_worth)
  const allValues = [...all.map((row) => row.net_worth), ...visibleValues]
  const total = visibleValues.reduce((sum, value) => sum + value, 0)

  return {
    current: total,
    currentMonth: last.month,
    start: first.net_worth,
    startMonth: first.month,
    change: 0,
    changePct: null,
    high: Math.max(...visibleValues),
    low: Math.min(...visibleValues),
    p70: percentile(visibleValues, 0.7),
    p75: percentile(visibleValues, 0.75),
    p90: percentile(visibleValues, 0.9),
    allTimeHigh: Math.max(...allValues),
    allTimeLow: Math.min(...allValues),
  }
}

/** Inclusive ISO day list for a page PeriodSelector range (local calendar). */
export function eachIsoDayInclusive(startDate: string, endDate: string): string[] {
  const start = parseLocalYmd(startDate)
  const end = parseLocalYmd(endDate)
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || start > end) {
    return []
  }
  const days: string[] = []
  let cursor = start
  while (cursor <= end) {
    days.push(formatLocalDate(cursor))
    cursor = addCalendarDays(cursor, 1)
  }
  return days
}

/**
 * Reconstructs a daily net worth series by walking backwards from the endpoint
 * using daily income − expense. When `startDate`/`endDate` are set, the series
 * is forced onto that full day axis (30d / MTD / Last month) so the chart stays
 * on a day line instead of falling back to monthly buckets.
 */
export function deriveDailyNetWorthSnapshots({
  currentNetWorth,
  expenseOverview1m,
  incomeOverview1m,
  anchorIsoDate,
  startDate,
  endDate,
}: {
  currentNetWorth: number | null | undefined
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  incomeOverview1m?: IncomeOverviewOneMonth | null
  /** Days after this ISO date are dropped — no future flatline. */
  anchorIsoDate?: string
  /** Page range — when set, emit one point per day in the range. */
  startDate?: string
  endDate?: string
}): MonthlySnapshot[] {
  if (currentNetWorth == null) return []

  const expenseByDay = new Map<string, number>()
  for (const day of expenseOverview1m?.days ?? []) {
    expenseByDay.set(day.date, day.expense ?? 0)
  }
  const incomeByDay = new Map<string, number>()
  for (const day of incomeOverview1m?.days ?? []) {
    incomeByDay.set(day.date, day.income ?? 0)
  }

  const rangedEnd = endDate ?? anchorIsoDate
  const dates =
    startDate && rangedEnd
      ? eachIsoDayInclusive(startDate, rangedEnd)
      : [...new Set([...expenseByDay.keys(), ...incomeByDay.keys()])]
          .filter((date) => (anchorIsoDate ? date <= anchorIsoDate : true))
          .sort()
  if (dates.length === 0) return []

  // Newest day equals the current net worth; each prior day removes that
  // day's net flow.
  let running = currentNetWorth
  const snapshots: MonthlySnapshot[] = []
  for (let index = dates.length - 1; index >= 0; index -= 1) {
    const date = dates[index]
    // biome-ignore lint/style/useNamingConvention: mirrors the generated MonthlySnapshot API field.
    snapshots.unshift({ month: date, net_worth: running })
    running -= (incomeByDay.get(date) ?? 0) - (expenseByDay.get(date) ?? 0)
  }
  return snapshots
}

/**
 * Month-end (or day) net worth at/before `asOfIsoDate`. Used so Last-month
 * daily walks start from that month's close, not today's net worth.
 */
export function netWorthAsOfDate(
  snapshots: MonthlySnapshot[] | null | undefined,
  asOfIsoDate: string | undefined
): number | null {
  const sorted = [...(snapshots ?? [])].sort(compareMonthlySnapshots)
  if (sorted.length === 0) return null
  if (!asOfIsoDate) return sorted[sorted.length - 1]?.net_worth ?? null

  const asOfYm = asOfIsoDate.slice(0, 7)
  let best: number | null = null
  for (const row of sorted) {
    if (ISO_DAY_PATTERN.test(row.month)) {
      if (row.month <= asOfIsoDate) best = row.net_worth
      continue
    }
    const parsed = parseSnapshotMonth(row.month)
    if (!parsed) continue
    const ym = `${parsed.getUTCFullYear()}-${String(parsed.getUTCMonth() + 1).padStart(2, '0')}`
    if (ym <= asOfYm) best = row.net_worth
  }
  return best
}

/**
 * Endpoint for the backward daily NW walk. Ranges ending today must use the
 * live ledger net worth — monthly snapshots are month-end (or missing for MTD).
 */
export function resolveDailyNetWorthEndpoint({
  monthlySnapshots,
  endDate,
  liveNetWorth,
  today = formatLocalDate(new Date()),
}: {
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  endDate?: string
  liveNetWorth?: number | null
  today?: string
}): number | null {
  if (endDate && endDate === today && liveNetWorth != null && Number.isFinite(liveNetWorth)) {
    return liveNetWorth
  }
  return netWorthAsOfDate(monthlySnapshots, endDate)
}

/** True when filtered daily points span the full page range. */
export function dailySeriesCoversRange(
  daily: MonthlySnapshot[],
  startDate?: string,
  endDate?: string
): boolean {
  if (!daily.length || !startDate || !endDate) return false
  const first = daily[0]?.month
  const last = daily[daily.length - 1]?.month
  if (!first || !last || !ISO_DAY_PATTERN.test(first) || !ISO_DAY_PATTERN.test(last)) {
    return false
  }
  return first <= startDate && last >= endDate
}

/** Monthly expense or income series in snapshot shape (`net_worth` carries the amount). */
function deriveMonthlyFlowSnapshots(
  cashFlow: CashFlowItem[] | null | undefined,
  metric: Exclude<WealthTrendMetric, 'net_worth'>
): MonthlySnapshot[] {
  return (cashFlow ?? []).map((item) => ({
    month: item.period,
    // biome-ignore lint/style/useNamingConvention: reuses the generated MonthlySnapshot shape.
    net_worth: metric === 'expense' ? item.expense : item.income,
  }))
}

/**
 * Daily expense/income series. When `startDate`/`endDate` are set, emit one
 * point per day in the page range (missing overview days → 0) so 30d stays on
 * a day line instead of collapsing to monthly cash_flow buckets.
 */
function deriveDailyFlowSnapshots(
  metric: Exclude<WealthTrendMetric, 'net_worth'>,
  expenseOverview1m?: ExpenseOverviewOneMonth | null,
  incomeOverview1m?: IncomeOverviewOneMonth | null,
  startDate?: string,
  endDate?: string
): MonthlySnapshot[] {
  const amountByDay = new Map<string, number>()
  if (metric === 'expense') {
    for (const day of expenseOverview1m?.days ?? []) {
      amountByDay.set(day.date, day.expense ?? 0)
    }
  } else {
    for (const day of incomeOverview1m?.days ?? []) {
      amountByDay.set(day.date, day.income ?? 0)
    }
  }

  if (startDate && endDate) {
    return eachIsoDayInclusive(startDate, endDate).map((date) => ({
      month: date,
      // biome-ignore lint/style/useNamingConvention: reuses the generated MonthlySnapshot shape.
      net_worth: amountByDay.get(date) ?? 0,
    }))
  }

  return [...amountByDay.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, amount]) => ({
      month: date,
      // biome-ignore lint/style/useNamingConvention: reuses the generated MonthlySnapshot shape.
      net_worth: amount,
    }))
}

/** Human label for a snapshot key: ISO days become "Jul 3 '26"; month labels pass through. */
function snapshotDisplayLabel(month: string): string {
  if (!ISO_DAY_PATTERN.test(month)) return month
  const date = new Date(`${month}T00:00:00Z`)
  if (Number.isNaN(date.getTime())) return month
  const monthName = date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })
  const yy = String(date.getUTCFullYear() % 100).padStart(2, '0')
  return `${monthName} ${date.getUTCDate()} '${yy}`
}

function snapshotRangeLabel(stats: NetWorthPeriodStats): string {
  return `${snapshotDisplayLabel(stats.startMonth)} - ${snapshotDisplayLabel(stats.currentMonth)}`
}

function CategoryBreakdown({
  categories,
  baseCurrency,
  period,
}: {
  categories: SpendOverviewCategory[]
  baseCurrency: string
  period: string
}) {
  const [highlightedKey, setHighlightedKey] = useState<string | null>(null)
  const segments = categories.map((row) => ({
    key: row.key,
    label: iconLabelFromCategoryPath(row.categoryPath),
    amount: row.amount,
  }))
  const colors = createBudgetCompositionColorMap(segments)

  return (
    <div className="mt-5 min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-medium text-foreground">Top categories</span>
        <span className="text-[11px] leading-snug text-muted-foreground">{period}</span>
      </div>

      {segments.length > 0 ? (
        <>
          <BudgetCompositionStrip
            segments={segments}
            colors={colors}
            highlightedKey={highlightedKey}
            onHighlightedKeyChange={setHighlightedKey}
            ariaLabel="Top category spending composition"
            className="mt-3"
          />

          <ul className="mt-4 flex min-w-0 flex-col gap-2.5">
            {categories.map((row) => {
              const label = iconLabelFromCategoryPath(row.categoryPath)
              const active = highlightedKey === row.key
              const muted = highlightedKey !== null && !active
              return (
                <li
                  key={row.key}
                  className={cn(
                    'flex min-w-0 items-center gap-2 transition-opacity duration-150',
                    muted ? 'opacity-45' : 'opacity-100'
                  )}
                  onMouseEnter={() => setHighlightedKey(row.key)}
                  onMouseLeave={() => setHighlightedKey(null)}
                >
                  <span
                    className="size-2.5 shrink-0 rounded-[3px]"
                    style={{ backgroundColor: colors.get(row.key) }}
                    aria-hidden
                  />
                  <div className="flex min-w-0 flex-1 items-baseline justify-between gap-3">
                    <p className="min-w-0 truncate text-[11px] font-medium leading-tight text-foreground">
                      {label}
                    </p>
                    <p className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
                      <MoneyParts
                        amount={row.amount}
                        currency={baseCurrency}
                        options={MONEY_OPTIONS}
                        animated
                      />
                    </p>
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      ) : (
        <p className="mt-3 text-xs text-muted-foreground">No category breakdown for this period.</p>
      )}
    </div>
  )
}

const STAT_MONEY_OPTIONS = {
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
}

function NetWorthStatsTable({
  stats,
  baseCurrency,
  resilienceFloor,
}: {
  stats: NetWorthPeriodStats
  baseCurrency: string
  resilienceFloor?: ResilienceFloor | null
}) {
  const floorCurrency = resilienceFloor?.currency ?? baseCurrency
  const resilienceCells: Array<{ label: string; value: ReactNode; valueClassName?: string }> =
    resilienceFloor
      ? [
          {
            label: 'Safety floor',
            value: (
              <MoneyParts
                amount={resilienceFloor.value}
                currency={floorCurrency}
                options={STAT_MONEY_OPTIONS}
              />
            ),
          },
          {
            label: 'Necessary avg',
            value: (
              <MoneyParts
                amount={resilienceFloor.necessary_monthly_expense}
                currency={floorCurrency}
                options={STAT_MONEY_OPTIONS}
              />
            ),
          },
          {
            label: '30d payments',
            value: (
              <MoneyParts
                amount={resilienceFloor.upcoming_deterministic_payments_30d}
                currency={floorCurrency}
                options={STAT_MONEY_OPTIONS}
              />
            ),
          },
          {
            label: 'Min debt',
            value: (
              <MoneyParts
                amount={resilienceFloor.minimum_debt_service_30d}
                currency={floorCurrency}
                options={STAT_MONEY_OPTIONS}
              />
            ),
          },
        ]
      : []
  const cells: Array<{ label: string; value: ReactNode; valueClassName?: string }> = [
    {
      label: 'Start',
      value: (
        <MoneyParts amount={stats.start} currency={baseCurrency} options={STAT_MONEY_OPTIONS} />
      ),
    },
    {
      label: 'High',
      value: (
        <MoneyParts amount={stats.high} currency={baseCurrency} options={STAT_MONEY_OPTIONS} />
      ),
    },
    {
      label: 'All-time high',
      value: (
        <MoneyParts
          amount={stats.allTimeHigh}
          currency={baseCurrency}
          options={STAT_MONEY_OPTIONS}
        />
      ),
    },
    ...resilienceCells,
    {
      label: 'Low',
      value: <MoneyParts amount={stats.low} currency={baseCurrency} options={STAT_MONEY_OPTIONS} />,
    },
    {
      label: 'All-time low',
      value: (
        <MoneyParts
          amount={stats.allTimeLow}
          currency={baseCurrency}
          options={STAT_MONEY_OPTIONS}
        />
      ),
    },
    {
      label: 'P70',
      value: <MoneyParts amount={stats.p70} currency={baseCurrency} options={STAT_MONEY_OPTIONS} />,
    },
    {
      label: 'P75',
      value: <MoneyParts amount={stats.p75} currency={baseCurrency} options={STAT_MONEY_OPTIONS} />,
    },
    {
      label: 'P90',
      value: <MoneyParts amount={stats.p90} currency={baseCurrency} options={STAT_MONEY_OPTIONS} />,
    },
  ]

  return (
    <dl className="mt-5 grid grid-cols-1 border-t border-zinc-100 sm:grid-cols-3">
      {cells.map((cell, index) => (
        <div
          key={cell.label}
          className={cn(
            'flex min-w-0 items-baseline justify-between gap-4 border-b border-zinc-100 py-2.5',
            index % 3 !== 0 && 'sm:border-l sm:border-zinc-100 sm:pl-4',
            index % 3 !== 2 && 'sm:pr-4'
          )}
        >
          <dt className="shrink-0 text-[12px] text-muted-foreground">{cell.label}</dt>
          <dd
            className={cn(
              'truncate text-[13px] font-medium tabular-nums text-foreground',
              cell.valueClassName
            )}
          >
            {cell.value}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** Header meta above the trend chart: current value, period change, page range. */
function WealthTrendHeader({
  stats,
  baseCurrency,
  metric = 'net_worth',
  startDate,
  endDate,
  showPeriodChange = true,
}: {
  stats: NetWorthPeriodStats | null
  baseCurrency: string
  metric?: WealthTrendMetric
  /** Page PeriodSelector bounds — label must match the chrome, not data extent. */
  startDate?: string
  endDate?: string
  /** Stock metrics show start→end delta; flow metrics hide it (hero is a sum). */
  showPeriodChange?: boolean
}) {
  const changeIsUp = (stats?.change ?? 0) >= 0
  // Rising expenses read as negative; rising net worth / income as positive.
  const changeIsGood = metric === 'expense' ? !changeIsUp : changeIsUp
  const hasChange = showPeriodChange && stats != null && Math.abs(stats.change) > 1e-9
  const rangeLabel =
    startDate && endDate
      ? formatPeriodRangeLabel(startDate, endDate)
      : stats
        ? snapshotRangeLabel(stats)
        : null

  return (
    <div>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
        <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
          {stats ? (
            <MoneyParts
              amount={stats.current}
              currency={baseCurrency}
              options={MONEY_OPTIONS}
              animated
            />
          ) : (
            '—'
          )}
        </p>
        {showPeriodChange ? (
          hasChange ? (
            <span
              className={cn(
                'inline-flex items-baseline gap-x-1 text-sm tabular-nums',
                changeIsGood ? 'text-emerald-600' : 'text-rose-600'
              )}
            >
              <MoneyParts
                amount={stats!.change}
                currency={baseCurrency}
                options={MONEY_OPTIONS}
                sign={changeIsUp ? '+' : '-'}
                animated
              />
              <span aria-hidden>{changeIsUp ? '↗' : '↘'}</span>
              {stats?.changePct != null ? (
                <NumberFlow
                  value={Math.abs(stats.changePct) / 100}
                  locales={SPEND_DELTA_LOCALES}
                  format={SPEND_DELTA_PERCENT_FORMAT}
                  className="tabular-nums"
                />
              ) : null}
            </span>
          ) : (
            <span className="text-sm text-muted-foreground">No change in this range</span>
          )
        ) : null}
      </div>
      {rangeLabel ? <p className="mt-2 text-[12px] text-muted-foreground">{rangeLabel}</p> : null}
    </div>
  )
}

function WealthTrendMetricToggle({
  metric,
  onChange,
}: {
  metric: WealthTrendMetric
  onChange: (metric: WealthTrendMetric) => void
}) {
  return (
    <div className="flex items-center gap-1" role="tablist" aria-label="Trend metric">
      {(Object.keys(TREND_METRIC_LABELS) as WealthTrendMetric[]).map((key) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={metric === key}
          onClick={() => onChange(key)}
          className={cn(
            'h-6 rounded-md px-2 text-[11px] font-medium transition-colors',
            metric === key
              ? 'bg-zinc-100 text-zinc-950'
              : 'text-zinc-500 hover:bg-zinc-50 hover:text-zinc-800'
          )}
        >
          {TREND_METRIC_LABELS[key]}
        </button>
      ))}
    </div>
  )
}

function WealthTrendCard({
  monthlySnapshots,
  resilienceFloor,
  baseCurrency,
  expenseOverview1m,
  incomeOverview1m,
  cashFlow,
  liveNetWorth,
  startDate,
  endDate,
  isLoading,
}: {
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  resilienceFloor?: ResilienceFloor | null
  baseCurrency: string
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  incomeOverview1m?: IncomeOverviewOneMonth | null
  cashFlow?: CashFlowItem[] | null
  liveNetWorth?: number | null
  startDate?: string
  endDate?: string
  isLoading: boolean
}) {
  const [metric, setMetric] = useState<WealthTrendMetric>('net_worth')
  const hasRange = Boolean(startDate && endDate)
  const daySpan = hasRange ? daySpanInclusive(startDate!, endDate!) : null
  const useDaily = daySpan != null && daySpan <= DAILY_TREND_MAX_DAYS
  const isNetWorth = metric === 'net_worth'

  // Full-history series for the active metric — feeds all-time extremes too.
  const fullSeries = useMemo(() => {
    if (metric === 'net_worth') {
      return [...(monthlySnapshots ?? [])].sort(compareMonthlySnapshots)
    }
    return deriveMonthlyFlowSnapshots(cashFlow, metric).sort(compareMonthlySnapshots)
  }, [metric, monthlySnapshots, cashFlow])

  const dailySnapshots = useMemo(() => {
    if (!useDaily || !startDate || !endDate) return []
    if (metric === 'net_worth') {
      return deriveDailyNetWorthSnapshots({
        currentNetWorth: resolveDailyNetWorthEndpoint({
          monthlySnapshots,
          endDate,
          liveNetWorth,
        }),
        expenseOverview1m,
        incomeOverview1m,
        anchorIsoDate: endDate,
        startDate,
        endDate,
      })
    }
    return deriveDailyFlowSnapshots(
      metric,
      expenseOverview1m,
      incomeOverview1m,
      startDate,
      endDate
    )
  }, [
    useDaily,
    metric,
    monthlySnapshots,
    expenseOverview1m,
    incomeOverview1m,
    startDate,
    endDate,
    liveNetWorth,
  ])

  const visibleSnapshots = useMemo(() => {
    // Short page ranges (30d / MTD / Last month) always prefer the day axis when
    // we could build it — never collapse to monthly cash_flow / month-end snaps.
    if (useDaily && dailySnapshots.length > 0) return dailySnapshots
    return filterSnapshotsByDateRange(fullSeries, startDate, endDate)
  }, [useDaily, dailySnapshots, fullSeries, startDate, endDate])

  const chartIsDaily =
    visibleSnapshots.length > 0 && ISO_DAY_PATTERN.test(visibleSnapshots[0]?.month ?? '')

  const stats = isNetWorth
    ? computeNetWorthPeriodStats(visibleSnapshots, fullSeries)
    : computeFlowPeriodStats(visibleSnapshots, fullSeries)
  const safetyFloorValue =
    isNetWorth &&
    typeof resilienceFloor?.value === 'number' &&
    Number.isFinite(resilienceFloor.value)
      ? resilienceFloor.value
      : null
  const safetyFloorLabel =
    safetyFloorValue != null
      ? `Safety Floor ${moneyDisplayString(
          safetyFloorValue,
          resilienceFloor?.currency ?? baseCurrency,
          {
            minimumFractionDigits: 0,
            maximumFractionDigits: 0,
          }
        )}`
      : undefined

  return (
    <MetricCard
      label={`${TREND_METRIC_LABELS[metric]} trend`}
      headerEnd={<WealthTrendMetricToggle metric={metric} onChange={setMetric} />}
      headerClassName="px-5 pr-[30px]"
      contentClassName="p-0"
    >
      <section className="min-w-0 px-5 pb-5 pt-2 pr-[30px]">
        <WealthTrendHeader
          stats={stats}
          baseCurrency={baseCurrency}
          metric={metric}
          startDate={startDate}
          endDate={endDate}
          showPeriodChange={isNetWorth}
        />

        <div className="mt-4 h-[320px] min-w-0">
          {isLoading && !fullSeries.length ? (
            <Skeleton className="h-full w-full rounded-lg bg-zinc-100" />
          ) : (
            <NetWorthTrendChart
              data={visibleSnapshots}
              period="all"
              showPeriodSelector={false}
              baseCurrency={baseCurrency}
              variant="overview"
              baselineValue={safetyFloorValue}
              baselineLabel={safetyFloorLabel}
              baselineTooltipLabel={safetyFloorValue != null ? 'Vs Safety Floor' : undefined}
              granularity={chartIsDaily ? 'day' : 'month'}
              tooltipValueLabel={TREND_METRIC_LABELS[metric]}
              // Above-baseline spending reads as risk; income keeps the default polarity.
              upColor={metric === 'expense' ? NET_WORTH_DOWN_COLOR : NET_WORTH_UP_COLOR}
              downColor={metric === 'expense' ? NET_WORTH_UP_COLOR : NET_WORTH_DOWN_COLOR}
            />
          )}
        </div>

        {stats ? (
          <NetWorthStatsTable
            stats={stats}
            baseCurrency={baseCurrency}
            resilienceFloor={isNetWorth ? resilienceFloor : null}
          />
        ) : null}
      </section>
    </MetricCard>
  )
}

function SpendingOverviewCard({
  spend,
  delta,
  deltaIsUp,
  isLoading,
  baseCurrency,
  currentPeriod,
}: {
  spend: { total: number; prior: number | null; categories: SpendOverviewCategory[] }
  delta: number | null
  deltaIsUp: boolean
  isLoading: boolean
  baseCurrency: string
  currentPeriod: string
}) {
  return (
    <MetricCard
      label="Current cycle spending"
      className="flex h-full flex-col"
      headerClassName="px-5 pr-[30px]"
      contentClassName="flex min-h-0 flex-1 flex-col px-5 pb-5 pt-2"
    >
      <div className="w-fit">
        <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
          {isLoading ? (
            '—'
          ) : (
            <MoneyParts
              amount={spend.total}
              currency={baseCurrency}
              options={MONEY_OPTIONS}
              animated
            />
          )}
        </p>
        <p className="mt-2 flex items-center gap-x-1 text-sm tabular-nums">
          {delta != null ? (
            <>
              <span
                className={cn(
                  'inline-flex items-center gap-x-0.5',
                  deltaIsUp ? 'text-rose-600' : 'text-emerald-600'
                )}
              >
                <span aria-hidden>{deltaIsUp ? '↑ +' : '↓ '}</span>
                <NumberFlow
                  value={Math.abs(delta) / 100}
                  locales={SPEND_DELTA_LOCALES}
                  format={SPEND_DELTA_PERCENT_FORMAT}
                  className="tabular-nums"
                />
              </span>
              <span className="text-muted-foreground">vs prior period</span>
            </>
          ) : (
            <span className="text-muted-foreground">{currentPeriod}</span>
          )}
        </p>
      </div>

      <CategoryBreakdown
        categories={spend.categories}
        baseCurrency={baseCurrency}
        period={currentPeriod}
      />
    </MetricCard>
  )
}

export function OverviewWealthTrendPanel({
  monthlySnapshots,
  resilienceFloor,
  expenseOverview1m,
  incomeOverview1m,
  cashFlow,
  liveNetWorth,
  startDate,
  endDate,
  isLoading,
  baseCurrency = 'HKD',
  className,
}: OverviewWealthTrendPanelProps) {
  return (
    <div className={cn('min-w-0', className)}>
      <WealthTrendCard
        monthlySnapshots={monthlySnapshots}
        resilienceFloor={resilienceFloor}
        expenseOverview1m={expenseOverview1m}
        incomeOverview1m={incomeOverview1m}
        cashFlow={cashFlow}
        liveNetWorth={liveNetWorth}
        startDate={startDate}
        endDate={endDate}
        baseCurrency={baseCurrency}
        isLoading={isLoading}
      />
    </div>
  )
}

export function OverviewSpendingPanel({
  startDate,
  endDate,
  isLoading,
  baseCurrency = 'HKD',
  className,
}: OverviewSpendingPanelProps) {
  const spend = useSpendOverview({ startDate, endDate })
  const delta = pctDelta(spend.total, spend.prior)
  const deltaIsUp = (delta ?? 0) > 0
  const currentPeriod = formatPeriodRangeLabel(startDate, endDate)

  return (
    <div className={cn('min-w-0', className)}>
      <SpendingOverviewCard
        spend={spend}
        delta={delta}
        deltaIsUp={deltaIsUp}
        isLoading={isLoading}
        baseCurrency={baseCurrency}
        currentPeriod={currentPeriod}
      />
    </div>
  )
}

export function OverviewWealthSpendPanel({
  monthlySnapshots,
  resilienceFloor,
  expenseOverview1m,
  incomeOverview1m,
  cashFlow,
  liveNetWorth,
  startDate,
  endDate,
  isLoading,
  baseCurrency = 'HKD',
  className,
}: OverviewWealthSpendPanelProps) {
  return (
    <div
      className={cn(
        'grid w-full grid-cols-1 gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(320px,1fr)]',
        className
      )}
    >
      <OverviewWealthTrendPanel
        monthlySnapshots={monthlySnapshots}
        resilienceFloor={resilienceFloor}
        expenseOverview1m={expenseOverview1m}
        incomeOverview1m={incomeOverview1m}
        cashFlow={cashFlow}
        liveNetWorth={liveNetWorth}
        startDate={startDate}
        endDate={endDate}
        isLoading={isLoading}
        baseCurrency={baseCurrency}
      />
      <OverviewSpendingPanel
        startDate={startDate}
        endDate={endDate}
        isLoading={isLoading}
        baseCurrency={baseCurrency}
      />
    </div>
  )
}
