import {
  BudgetCompositionStrip,
  createBudgetCompositionColorMap,
} from '@/components/budgeting/BudgetCompositionStrip'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import {
  NetWorthTrendChart,
  type TrendPeriod,
  compareMonthlySnapshots,
  filterSnapshotsByPeriod,
  percentile,
} from '@/components/dashboard/NetWorthTrendChart'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import { MetricCard } from '@/components/ui/MetricCard'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { IncomeKpiWindow } from '@/pages/quant/OverviewKpiRow'
import type { ExpenseOverviewDayCategory } from '@/shared/api/generated/model/expenseOverviewDayCategory'
import type { ExpenseOverviewOneMonth } from '@/shared/api/generated/model/expenseOverviewOneMonth'
import type { IncomeOverviewOneMonth } from '@/shared/api/generated/model/incomeOverviewOneMonth'
import type { MonthlySnapshot } from '@/shared/api/generated/model/monthlySnapshot'
import type { ResilienceFloor } from '@/shared/api/generated/model/resilienceFloor'
import type { CashFlowItem } from '@/shared/api/types'
import { type ReactNode, useMemo, useState } from 'react'

type SpendOverviewCategory = {
  key: string
  categoryPath: string
  amount: number
  iconKey?: string | null
}

export interface OverviewWealthSpendPanelProps {
  cashFlow: CashFlowItem[] | null | undefined
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  resilienceFloor?: ResilienceFloor | null
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  incomeOverview1m?: IncomeOverviewOneMonth | null
  kpiWindow: IncomeKpiWindow
  periodAnchorDate: Date
  isLoading: boolean
  baseCurrency?: string
  className?: string
}

export interface OverviewWealthTrendPanelProps {
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  resilienceFloor?: ResilienceFloor | null
  /** Daily expense series — enables the day-granularity 1M trend view. */
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  /** Daily income series — enables the day-granularity 1M trend view. */
  incomeOverview1m?: IncomeOverviewOneMonth | null
  /** Anchor for the 1M window; daily points after this date are dropped. */
  periodAnchorDate?: Date
  isLoading: boolean
  baseCurrency?: string
  className?: string
}

export interface OverviewSpendingPanelProps {
  cashFlow: CashFlowItem[] | null | undefined
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  kpiWindow: IncomeKpiWindow
  periodAnchorDate: Date
  isLoading: boolean
  baseCurrency?: string
  className?: string
}

const MONEY_OPTIONS = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
}

const PERIOD_TABS: Array<{ value: TrendPeriod; label: string }> = [
  { value: '1m', label: '1M' },
  { value: '3m', label: '3M' },
  { value: '6m', label: '6M' },
  { value: '1y', label: '1Y' },
  { value: 'all', label: 'All' },
]

const LEDGER_CATEGORY_PATH_SEP = ' / '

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

function addCategory(
  map: Map<string, SpendOverviewCategory>,
  category: ExpenseOverviewDayCategory
) {
  const fullPath = category.category_path?.trim() || 'Uncategorized'
  const parent = expenseTopLevelPathFromLedger(fullPath)
  const key = `rollup:${parent}`
  const prev = map.get(key)
  if (prev) {
    prev.amount += category.amount ?? 0
    if (!prev.iconKey && fullPath === parent) prev.iconKey = category.icon_key ?? null
    return
  }
  map.set(key, {
    key,
    categoryPath: parent,
    amount: category.amount ?? 0,
    iconKey: fullPath === parent ? (category.icon_key ?? null) : null,
  })
}

function periodLabel(window: IncomeKpiWindow): string {
  if (window === 'quarter') return 'This quarter'
  if (window === 'year') return 'This year'
  return 'This month'
}

function periodRange(anchor: Date, window: IncomeKpiWindow): Set<string> {
  const year = anchor.getFullYear()
  if (window === 'year') {
    return new Set(
      Array.from({ length: 12 }, (_, index) => `${year}-${String(index + 1).padStart(2, '0')}`)
    )
  }
  const month = anchor.getMonth() + 1
  if (window === 'quarter') {
    const start = Math.floor((month - 1) / 3) * 3 + 1
    return new Set(
      Array.from({ length: 3 }, (_, index) => `${year}-${String(start + index).padStart(2, '0')}`)
    )
  }
  return new Set([`${year}-${String(month).padStart(2, '0')}`])
}

function useSpendOverview({
  cashFlow,
  expenseOverview1m,
  kpiWindow,
  periodAnchorDate,
}: {
  cashFlow: CashFlowItem[] | null | undefined
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  kpiWindow: IncomeKpiWindow
  periodAnchorDate: Date
}) {
  return useMemo(() => {
    if (kpiWindow === 'month') {
      const days = expenseOverview1m?.days ?? []
      const categoryMap = new Map<string, SpendOverviewCategory>()
      for (const day of days) {
        for (const category of day.by_category ?? []) addCategory(categoryMap, category)
      }
      const current = expenseOverview1m?.current_window_total_expense ?? 0
      const prior = expenseOverview1m?.prior_window_total_expense ?? 0
      return {
        total: current,
        prior,
        categories: [...categoryMap.values()]
          .filter((row) => row.amount > 1e-9)
          .sort((a, b) => b.amount - a.amount)
          .slice(0, 5),
      }
    }

    const wanted = periodRange(periodAnchorDate, kpiWindow)
    const rows = (cashFlow ?? []).filter((row) => wanted.has(row.period))
    return {
      total: rows.reduce((sum, row) => sum + (row.expense ?? 0), 0),
      prior: null,
      categories: [] as SpendOverviewCategory[],
    }
  }, [cashFlow, expenseOverview1m, kpiWindow, periodAnchorDate])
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
 * Reconstructs a daily net worth series for the current 1M window by walking
 * backwards from the latest net worth using daily income − expense — the same
 * technique the backend uses for `monthly_snapshots`, at day granularity.
 * Snapshot `month` fields carry ISO dates (`YYYY-MM-DD`).
 */
export function deriveDailyNetWorthSnapshots({
  currentNetWorth,
  expenseOverview1m,
  incomeOverview1m,
  anchorIsoDate,
}: {
  currentNetWorth: number | null | undefined
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  incomeOverview1m?: IncomeOverviewOneMonth | null
  /** Days after this ISO date (exclusive) are dropped — no future flatline. */
  anchorIsoDate?: string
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

  const dates = [...new Set([...expenseByDay.keys(), ...incomeByDay.keys()])]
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

function getLocalIsoDate(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const ISO_DAY_PATTERN = /^\d{4}-\d{2}-\d{2}$/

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

function TrendRangeTabs({
  value,
  onChange,
}: {
  value: TrendPeriod
  onChange: (value: TrendPeriod) => void
}) {
  return (
    <div
      role="tablist"
      aria-label="Net worth trend range"
      className="inline-flex w-fit shrink-0 items-center gap-0.5 rounded-[10px] bg-[#F7F7F7] p-0.5 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]"
    >
      {PERIOD_TABS.map((option) => {
        const active = value === option.value
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(option.value)}
            className={cn(
              'relative min-h-7 min-w-11 rounded-[8px] px-2 text-[11px] font-normal transition-[background-color,color,box-shadow,transform] duration-200 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
              active
                ? 'bg-white text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)]'
                : 'text-zinc-500 hover:text-zinc-900'
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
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
                      />
                    </p>
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      ) : (
        <p className="mt-3 text-xs text-muted-foreground">
          Category breakdown is available for the monthly cycle.
        </p>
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

/** Header meta above the trend chart: current value, period change, timestamp. */
function WealthTrendHeader({
  stats,
  baseCurrency,
}: {
  stats: NetWorthPeriodStats | null
  baseCurrency: string
}) {
  const changeIsUp = (stats?.change ?? 0) >= 0
  const hasChange = stats != null && Math.abs(stats.change) > 1e-9

  return (
    <div>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
        <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
          {stats ? (
            <MoneyParts amount={stats.current} currency={baseCurrency} options={MONEY_OPTIONS} />
          ) : (
            '—'
          )}
        </p>
        {stats && hasChange ? (
          <span
            className={cn(
              'text-sm tabular-nums',
              changeIsUp ? 'text-emerald-600' : 'text-rose-600'
            )}
          >
            <MoneyParts
              amount={stats.change}
              currency={baseCurrency}
              options={MONEY_OPTIONS}
              sign={changeIsUp ? '+' : '-'}
            />{' '}
            {changeIsUp ? '↗' : '↘'}
            {stats.changePct != null ? ` ${Math.abs(stats.changePct).toFixed(1)}%` : ''}
          </span>
        ) : (
          <span className="text-sm text-muted-foreground">No change in this range</span>
        )}
      </div>
      {stats ? (
        <p className="mt-2 text-[12px] text-muted-foreground">{snapshotRangeLabel(stats)}</p>
      ) : null}
    </div>
  )
}

function WealthTrendCard({
  monthlySnapshots,
  resilienceFloor,
  baseCurrency,
  trendPeriod,
  onTrendPeriodChange,
  expenseOverview1m,
  incomeOverview1m,
  periodAnchorDate,
  isLoading,
}: {
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  resilienceFloor?: ResilienceFloor | null
  baseCurrency: string
  trendPeriod: TrendPeriod
  onTrendPeriodChange: (value: TrendPeriod) => void
  expenseOverview1m?: ExpenseOverviewOneMonth | null
  incomeOverview1m?: IncomeOverviewOneMonth | null
  periodAnchorDate?: Date
  isLoading: boolean
}) {
  const isDaily = trendPeriod === '1m'

  const dailySnapshots = useMemo(() => {
    if (!isDaily) return []
    const sortedMonthly = [...(monthlySnapshots ?? [])].sort(compareMonthlySnapshots)
    return deriveDailyNetWorthSnapshots({
      currentNetWorth: sortedMonthly[sortedMonthly.length - 1]?.net_worth,
      expenseOverview1m,
      incomeOverview1m,
      anchorIsoDate: periodAnchorDate ? getLocalIsoDate(periodAnchorDate) : undefined,
    })
  }, [isDaily, monthlySnapshots, expenseOverview1m, incomeOverview1m, periodAnchorDate])

  const chartSnapshots = isDaily ? dailySnapshots : monthlySnapshots
  const visibleSnapshots = isDaily
    ? dailySnapshots
    : filterSnapshotsByPeriod(monthlySnapshots, trendPeriod)
  const stats = computeNetWorthPeriodStats(visibleSnapshots, monthlySnapshots)
  const safetyFloorValue =
    typeof resilienceFloor?.value === 'number' && Number.isFinite(resilienceFloor.value)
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
    <MetricCard label="Net worth trend" headerClassName="px-5 pr-[30px]" contentClassName="p-0">
      <section className="min-w-0 px-5 pb-5 pt-2 pr-[30px]">
        <WealthTrendHeader stats={stats} baseCurrency={baseCurrency} />

        {/* Toolbar: range tabs sit directly above the chart. */}
        <div className="mt-4 flex items-center justify-between gap-3">
          <TrendRangeTabs value={trendPeriod} onChange={onTrendPeriodChange} />
        </div>

        <div className="mt-3 h-[320px] min-w-0">
          {isLoading && !monthlySnapshots?.length ? (
            <Skeleton className="h-full w-full rounded-lg bg-zinc-100" />
          ) : (
            <NetWorthTrendChart
              data={chartSnapshots}
              period={trendPeriod}
              onPeriodChange={onTrendPeriodChange}
              showPeriodSelector={false}
              baseCurrency={baseCurrency}
              variant="overview"
              baselineValue={safetyFloorValue}
              baselineLabel={safetyFloorLabel}
              baselineTooltipLabel={safetyFloorValue != null ? 'Vs Safety Floor' : undefined}
              granularity={isDaily ? 'day' : 'month'}
            />
          )}
        </div>

        {stats ? (
          <NetWorthStatsTable
            stats={stats}
            baseCurrency={baseCurrency}
            resilienceFloor={resilienceFloor}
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
      meta={currentPeriod}
      className="flex h-full flex-col"
      headerClassName="px-5 pr-[30px]"
      contentClassName="flex min-h-0 flex-1 flex-col px-5 pb-5 pt-2"
    >
      <div className="w-fit">
        <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
          {isLoading ? (
            '—'
          ) : (
            <MoneyParts amount={spend.total} currency={baseCurrency} options={MONEY_OPTIONS} />
          )}
        </p>
        <p className="mt-2 text-sm tabular-nums">
          {delta != null ? (
            <>
              <span className={deltaIsUp ? 'text-rose-600' : 'text-emerald-600'}>
                {deltaIsUp ? '↑ +' : '↓ '}
                {Math.abs(delta).toFixed(1)}%
              </span>
              <span className="ml-2 text-muted-foreground">vs prior month</span>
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
  periodAnchorDate,
  isLoading,
  baseCurrency = 'HKD',
  className,
}: OverviewWealthTrendPanelProps) {
  const [trendPeriod, setTrendPeriod] = useState<TrendPeriod>('6m')

  return (
    <div className={cn('min-w-0', className)}>
      <WealthTrendCard
        monthlySnapshots={monthlySnapshots}
        resilienceFloor={resilienceFloor}
        expenseOverview1m={expenseOverview1m}
        incomeOverview1m={incomeOverview1m}
        periodAnchorDate={periodAnchorDate}
        baseCurrency={baseCurrency}
        trendPeriod={trendPeriod}
        onTrendPeriodChange={setTrendPeriod}
        isLoading={isLoading}
      />
    </div>
  )
}

export function OverviewSpendingPanel({
  cashFlow,
  expenseOverview1m,
  kpiWindow,
  periodAnchorDate,
  isLoading,
  baseCurrency = 'HKD',
  className,
}: OverviewSpendingPanelProps) {
  const spend = useSpendOverview({ cashFlow, expenseOverview1m, kpiWindow, periodAnchorDate })
  const delta = pctDelta(spend.total, spend.prior)
  const deltaIsUp = (delta ?? 0) > 0
  const currentPeriod = periodLabel(kpiWindow)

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
  cashFlow,
  monthlySnapshots,
  resilienceFloor,
  expenseOverview1m,
  incomeOverview1m,
  kpiWindow,
  periodAnchorDate,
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
        periodAnchorDate={periodAnchorDate}
        isLoading={isLoading}
        baseCurrency={baseCurrency}
      />
      <OverviewSpendingPanel
        cashFlow={cashFlow}
        expenseOverview1m={expenseOverview1m}
        kpiWindow={kpiWindow}
        periodAnchorDate={periodAnchorDate}
        isLoading={isLoading}
        baseCurrency={baseCurrency}
      />
    </div>
  )
}
