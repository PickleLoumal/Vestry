import {
  NetWorthTrendChart,
  compareMonthlySnapshots,
  type TrendPeriod,
} from '@/components/dashboard/NetWorthTrendChart'
import { resolveCategoryIcon } from '@/components/transactions/categoryResolve'
import { CATEGORY_ICON_DISPLAY, splitCategoryPath } from '@/components/transactions/categoryUi'
import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import type { IncomeKpiWindow } from '@/pages/quant/OverviewKpiRow'
import type { ExpenseOverviewDayCategory } from '@/shared/api/generated/model/expenseOverviewDayCategory'
import type { ExpenseOverviewOneMonth } from '@/shared/api/generated/model/expenseOverviewOneMonth'
import type { MonthlySnapshot } from '@/shared/api/generated/model/monthlySnapshot'
import type { CashFlowItem } from '@/shared/api/types'
import { useMemo, useState } from 'react'

type SpendOverviewCategory = {
  key: string
  categoryPath: string
  amount: number
  iconKey?: string | null
}

export interface OverviewWealthSpendPanelProps {
  cashFlow: CashFlowItem[] | null | undefined
  monthlySnapshots: MonthlySnapshot[] | null | undefined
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

function latestMonthlyNetWorthDelta(
  snapshots: MonthlySnapshot[] | null | undefined
): number | null {
  if (!snapshots || snapshots.length < 2) return null
  const sorted = [...snapshots].sort(compareMonthlySnapshots)
  const current = sorted[sorted.length - 1]?.net_worth
  const prior = sorted[sorted.length - 2]?.net_worth
  if (current == null || prior == null || Math.abs(prior) < 1e-9) return null
  return ((current - prior) / prior) * 100
}

function DonutChart({ categories }: { categories: SpendOverviewCategory[] }) {
  const total = categories.reduce((sum, row) => sum + row.amount, 0)
  if (total <= 0) {
    return (
      <div className="flex size-52 shrink-0 items-center justify-center rounded-full bg-zinc-100 text-[11px] text-muted-foreground">
        No data
      </div>
    )
  }

  const palette = ['#EAB308', '#9CBD8F', '#8BA382', '#CBD5E1', '#E4E4E7']
  let cursor = 0
  const gradient = categories
    .map((row, index) => {
      const start = cursor
      const span = (row.amount / total) * 100
      cursor += span
      const color = palette[index % palette.length]
      return `${color} ${start.toFixed(2)}% ${cursor.toFixed(2)}%`
    })
    .join(', ')

  return (
    <div
      className="relative size-52 shrink-0 rounded-full shadow-[0_18px_45px_rgba(15,23,42,0.06)]"
      style={{ background: `conic-gradient(${gradient})` }}
      aria-label="Top category share"
    >
      <div className="absolute inset-[40px] rounded-full bg-white shadow-[inset_0_0_0_1px_rgba(0,0,0,0.04)]" />
    </div>
  )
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
      className="inline-flex w-fit shrink-0 items-center gap-1 rounded-[12px] bg-[#F7F7F7] p-1 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]"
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
              'relative min-h-8 min-w-14 rounded-lg px-3 text-[12px] font-normal transition-[background-color,color,box-shadow,transform] duration-200 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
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
  return (
    <>
      <div className="mt-6 min-w-0 sm:col-start-1 sm:row-start-2">
        <p className="text-xs font-medium text-foreground">Top categories</p>
        <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">{period}</p>
      </div>
      <div className="mt-4 min-w-0 sm:col-start-1 sm:row-start-3">
        {categories.length > 0 ? (
          <ul className="flex max-w-[220px] flex-col gap-3.5">
            {categories.map((row) => {
              const label = iconLabelFromCategoryPath(row.categoryPath)
              const Icon = resolveCategoryIcon({ iconKey: row.iconKey ?? null, label })
              return (
                <li key={row.key} className="flex min-w-0 items-center gap-2.5">
                  <span className="flex shrink-0 text-muted-foreground" aria-hidden>
                    <Icon {...CATEGORY_ICON_DISPLAY} size={16} className="block" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-medium leading-tight text-foreground">
                      {label}
                    </p>
                    <p className="mt-0.5 text-xs tabular-nums text-muted-foreground">
                      {formatCurrency(row.amount, baseCurrency, MONEY_OPTIONS)}
                    </p>
                  </div>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">
            Category breakdown is available for the monthly cycle.
          </p>
        )}
      </div>
      <div className="mt-4 flex justify-start sm:col-start-2 sm:row-start-3 sm:-translate-x-10 sm:items-center sm:justify-center sm:self-center">
        <DonutChart categories={categories} />
      </div>
    </>
  )
}

function WealthTrendCard({
  monthlySnapshots,
  baseCurrency,
  trendPeriod,
  onTrendPeriodChange,
  netWorthDelta,
  isLoading,
}: {
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  baseCurrency: string
  trendPeriod: TrendPeriod
  onTrendPeriodChange: (value: TrendPeriod) => void
  netWorthDelta: number | null
  isLoading: boolean
}) {
  const netWorthDeltaIsUp = (netWorthDelta ?? 0) >= 0
  return (
    <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex h-[29px] w-full shrink-0 items-center px-1 pr-[30px]">
        <span className="text-xs font-normal text-muted-foreground">Net worth trend</span>
      </div>
      <Card className="min-w-0 overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
        <CardContent className="min-w-0 p-0">
          <section className="min-w-0 px-5 py-5 pr-[30px]">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
              <div>
                <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
                  {monthlySnapshots?.length
                    ? formatCurrency(
                        monthlySnapshots[monthlySnapshots.length - 1]?.net_worth ?? 0,
                        baseCurrency,
                        MONEY_OPTIONS
                      )
                    : '—'}
                </p>
                <p className="mt-2 text-sm tabular-nums">
                  {netWorthDelta != null ? (
                    <>
                      <span className={netWorthDeltaIsUp ? 'text-emerald-600' : 'text-rose-600'}>
                        {netWorthDeltaIsUp ? '↑ +' : '↓ '}
                        {Math.abs(netWorthDelta).toFixed(1)}%
                      </span>
                      <span className="ml-2 text-muted-foreground">vs prior month</span>
                    </>
                  ) : (
                    <span className="text-muted-foreground">— MoM</span>
                  )}
                </p>
              </div>
              <TrendRangeTabs value={trendPeriod} onChange={onTrendPeriodChange} />
            </div>
            <div className="mt-5 h-[320px] min-w-0">
              {isLoading && !monthlySnapshots?.length ? (
                <Skeleton className="h-full w-full rounded-lg bg-zinc-100" />
              ) : (
                <NetWorthTrendChart
                  data={monthlySnapshots}
                  period={trendPeriod}
                  onPeriodChange={onTrendPeriodChange}
                  showPeriodSelector={false}
                  baseCurrency={baseCurrency}
                  variant="overview"
                />
              )}
            </div>
          </section>
        </CardContent>
      </Card>
    </Card>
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
    <Card className="flex h-full flex-col rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex h-[29px] w-full shrink-0 items-center justify-between px-1 pr-[30px]">
        <span className="text-xs font-normal text-muted-foreground">Current cycle spending</span>
        <span className="text-[11px] tabular-nums text-muted-foreground/70">{currentPeriod}</span>
      </div>
      <Card className="flex min-w-0 flex-1 overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
        <CardContent className="grid min-h-0 flex-1 content-start items-start grid-cols-1 px-5 py-5 sm:grid-cols-[minmax(0,220px)_minmax(12rem,1fr)] sm:gap-x-10">
          <div className="w-fit sm:col-span-2">
            <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
              {isLoading ? '—' : formatCurrency(spend.total, baseCurrency, MONEY_OPTIONS)}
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
        </CardContent>
      </Card>
    </Card>
  )
}

export function OverviewWealthSpendPanel({
  cashFlow,
  monthlySnapshots,
  expenseOverview1m,
  kpiWindow,
  periodAnchorDate,
  isLoading,
  baseCurrency = 'HKD',
  className,
}: OverviewWealthSpendPanelProps) {
  const [trendPeriod, setTrendPeriod] = useState<TrendPeriod>('6m')
  const spend = useSpendOverview({ cashFlow, expenseOverview1m, kpiWindow, periodAnchorDate })
  const delta = pctDelta(spend.total, spend.prior)
  const deltaIsUp = (delta ?? 0) > 0
  const netWorthDelta = latestMonthlyNetWorthDelta(monthlySnapshots)
  const currentPeriod = periodLabel(kpiWindow)

  return (
    <div
      className={cn(
        'grid w-full grid-cols-1 gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(320px,1fr)]',
        className
      )}
    >
      <WealthTrendCard
        monthlySnapshots={monthlySnapshots}
        baseCurrency={baseCurrency}
        trendPeriod={trendPeriod}
        onTrendPeriodChange={setTrendPeriod}
        netWorthDelta={netWorthDelta}
        isLoading={isLoading}
      />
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
